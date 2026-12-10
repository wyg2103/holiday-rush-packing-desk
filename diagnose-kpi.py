"""Verification-branch diagnostics around the unchanged load driver, in a disposable SCO."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
import base64
import http.client
import importlib.util
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
from threading import Barrier, Event, Lock, Thread
from time import monotonic, time
from unittest.mock import patch
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
KPI = "/api/SC/scbi/v1/kpi/"
CODES = ["PackingOTDSUP000" + str(i) for i in range(1, 5)]


def emit(tag, **fields):
    print(tag, json.dumps(fields, separators=(",", ":")), flush=True)


def session(commands):
    run = subprocess.run(["docker", "compose", "exec", "-T", "sco", "iris", "session", "IRIS", "-U", "SC"],
                         input=commands + "\nhalt\n", capture_output=True, text=True, timeout=45, check=True)
    return run.stdout.splitlines()


def install_sampler():
    name = "Packing.KpiWaitSample.cls"
    subprocess.run(["docker", "compose", "cp", str(HERE / name), "sco:/tmp/" + name], check=True)
    lines = session('set sc=$system.OBJ.Load("/tmp/Packing.KpiWaitSample.cls","ck")\n'
                    'write !,$select(sc=1:"SAMPLE_READY",1:$system.Status.GetErrorText(sc)),!')
    if "SAMPLE_READY" not in lines:
        raise RuntimeError("Could not compile IRIS wait sampler: " + " ".join(lines[-8:]))


def summarize(ms):
    if not ms:
        return {"count": 0}
    ordered = sorted(ms)
    return dict(count=len(ms), p50=round(ordered[math.ceil(.50*len(ms))-1], 1),
                p99=round(ordered[math.ceil(.99*len(ms))-1], 1), maximum=round(ordered[-1], 1),
                ge500=sum(v >= 500 for v in ms), ge1000=sum(v >= 1000 for v in ms),
                ge2000=sum(v >= 2000 for v in ms))


@dataclass
class Span:
    case: str
    begin_utc: float
    end_utc: float | None = None


class Watch:
    def __init__(self):
        self.lock = Lock()
        self.active = {}
        self.samples = []
        self.next_id = 0
        self.errors = []

    @contextmanager
    def timed(self, case):
        with self.lock:
            self.next_id += 1
            ticket = self.next_id
            start = monotonic()
            peers = len(self.active)
            span = Span(case, time())
            self.active[ticket] = (span, start)
        try:
            yield
        finally:
            end = monotonic()
            with self.lock:
                span.end_utc = time()
                del self.active[ticket]
                self.samples.append((case, peers, 1000*(end-start)))

    def observe(self, stop, limit):
        captures = 0
        while captures < limit and not stop.wait(.075):
            with self.lock:
                pending = [(key, span) for key, (span, start) in self.active.items()
                           if monotonic()-start > .3]
            if not pending:
                continue
            before = time()
            lines = session("do ##class(Packing.KpiWaitSample).Capture()")
            after = time()
            if "KPI_SAMPLE_END" not in lines:
                raise RuntimeError("IRIS wait sampler did not complete")
            # A process snapshot is evidence about the server during an interval.
            # More than one request can be active; never assign a PID to a client by guesswork.
            states = [line for line in lines if re.fullmatch(
                r"KPI_STATE\|[0-9]+\|[A-Za-z ,/+-]*\|[%A-Za-z0-9.]*\|[0-9]+,[0-9.]+", line)]
            frames = [line for line in lines if re.fullmatch(
                r"KPI_FRAME\|[0-9]+\|[0-9]+\|[%A-Za-z0-9+]*\^[%A-Za-z0-9.]+\|(?:other|HANG|H|LOCK|L|READ|R)", line)]
            with self.lock:
                requests = [dict(id=key, case=s.case, begin_utc=s.begin_utc, end_utc=s.end_utc)
                            for key, s in pending]
            emit("KPI_WAIT", requests=requests, begin_utc=before, end_utc=after, states=states, frames=frames)
            captures += 1
            stop.wait(.7)

    @contextmanager
    def monitoring(self, limit):
        stop = Event()
        def run():
            try:
                self.observe(stop, limit)
            except Exception as exc:
                self.errors.append(exc)
        thread = Thread(target=run)
        thread.start()
        try:
            yield
        finally:
            stop.set()
            thread.join()
        if self.errors:
            raise self.errors[0]

    def report(self):
        for case in sorted({c for c, _, _ in self.samples}):
            rows = [(p, ms) for c, p, ms in self.samples if c == case]
            emit("KPI_TAIL", case=case, all=summarize([ms for _, ms in rows]),
                 without_peer_at_start=summarize([ms for p, ms in rows if not p]),
                 with_peer_at_start=summarize([ms for p, ms in rows if p]))
        self.samples.clear()


def controls(base, auth, expected):
    host = urlsplit(base)
    watch = Watch()
    def fetch(case, code, barrier):
        path = KPI + ("definitions/" if case == "definition" else "values/") + code
        conn = http.client.HTTPConnection(host.hostname, host.port, timeout=20)
        try:
            barrier.wait(timeout=15)
            with watch.timed(case):
                started = monotonic()
                conn.connect()
                connected = monotonic()
                conn.request("GET", path, headers={"Authorization": auth})
                response = conn.getresponse()
                headers = monotonic()
                data = json.loads(response.read())
                done = monotonic()
                if response.status != 200:
                    raise RuntimeError(f"{case} returned {response.status}")
                if case == "definition":
                    assert data["name"] == code
                else:
                    assert abs(float(data["values"][0]["value"])-expected[code]) < .11
            return [(b-a)*1000 for a,b in [(started,connected),(connected,headers),(headers,done)]]
        finally:
            conn.close()

    # Rotate the order to avoid attributing warm-up or time drift to one group.
    cases = ["serial", "same_supplier", "different_suppliers", "definition"]
    timings = {case: [] for case in cases}
    with ThreadPoolExecutor(max_workers=4) as pool, watch.monitoring(5):
        for batch in range(80):
            for case in cases[batch%4:] + cases[:batch%4]:
                count = 1 if case == "serial" else 4
                barrier = Barrier(count)
                futures = [pool.submit(fetch, case, CODES[i] if case == "different_suppliers" else CODES[0], barrier)
                           for i in range(count)]
                timings[case].extend(f.result() for f in futures)
    watch.report()
    for case, rows in timings.items():
        emit("KPI_HTTP", case=case, connect_ms=summarize([r[0] for r in rows]),
             wait_headers_ms=summarize([r[1] for r in rows]), read_body_ms=summarize([r[2] for r in rows]))


def main():
    if (os.environ.get("GITHUB_ACTIONS") != "true" or os.environ.get("PACKING_CI_FIXTURES") != "1"
            or os.environ.get("GITHUB_REF") != "refs/heads/verify-packing-regressions"):
        raise SystemExit("Requires the disposable verification-branch database")
    sys.path.insert(0, str(Path.cwd()))
    spec = importlib.util.spec_from_file_location("packing_load", Path.cwd() / "verify-load.py")
    load = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(load)
    emit("KPI_VERSION", app=subprocess.check_output(["git","rev-parse","HEAD"],text=True).strip(),
         harness=subprocess.check_output(["git","-C",str(HERE),"rev-parse","HEAD"],text=True).strip())
    install_sampler()
    watch = Watch()
    request, run_phase = load.request, load.run_phase
    def traced_request(path, auth, body=None):
        if path != KPI + "values/" + CODES[0]:
            return request(path, auth, body)
        with watch.timed("mixed_" + phase):
            return request(path, auth, body)
    def traced_phase(name, *args):
        nonlocal phase
        phase = name
        result = run_phase(name, *args)
        watch.report()
        return result
    phase = ""
    with patch.object(load,"request",traced_request), patch.object(load,"run_phase",traced_phase), watch.monitoring(6):
        load.main()
    auth = "Basic " + base64.b64encode(("SuperUser:" + os.environ["PACKING_PASSWORD"]).encode()).decode()
    brief = request("/packing/brief", auth)
    expected = {"PackingOTD"+s["code"].replace("-",""): 100*s["onTime"]/s["due"] for s in brief["suppliers"]}
    controls(load.BASE, auth, expected)


if __name__ == "__main__":
    main()

"""Drive the running warehouse dashboard in the runner's installed Chrome."""
import base64
import json
import os
import socket
import subprocess
import time
import urllib.request
from contextlib import closing
from tempfile import TemporaryDirectory

from client import BASE


def run():
    with closing(socket.socket()) as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    endpoint = f"http://127.0.0.1:{port}"
    def command(path, payload=None):
        req = urllib.request.Request(endpoint + path, data=None if payload is None else json.dumps(payload).encode(),
                                     headers={"Content-Type":"application/json"})
        with urllib.request.urlopen(req, timeout=30) as stream:
            return json.load(stream)["value"]

    with TemporaryDirectory(prefix="packing-chrome-") as profile, subprocess.Popen(
        ["chromedriver", f"--port={port}"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    ) as driver:
        try:
            for attempt in range(100):
                try:
                    if command("/status")["ready"]:
                        break
                except OSError:
                    pass
                time.sleep(.1)
            chrome_options = {"args": ["--headless=new", "--disable-dev-shm-usage",
                                      "--disable-background-networking", f"--user-data-dir={profile}"]}
            session = command("/session", {"capabilities":{"alwaysMatch":{
                "browserName":"chrome","goog:chromeOptions":chrome_options}}})["sessionId"]
            base = "/session/" + session
            def script(js):
                return command(base + "/execute/sync", {"script":js, "args":[]})
            def wait_for(js):
                for _ in range(100):
                    if script(js):
                        return
                    time.sleep(.15)
                raise AssertionError("Dashboard state was not reached: " + js)
            auth = base64.b64encode(("SuperUser:"+os.environ["PACKING_PASSWORD"]).encode()).decode()
            command(base + "/goog/cdp/execute", {"cmd":"Network.enable","params":{}})
            command(base + "/goog/cdp/execute", {"cmd":"Network.setExtraHTTPHeaders",
                    "params":{"headers":{"Authorization":"Basic "+auth}}})
            command(base + "/url", {"url":BASE + "/packing/"})
            wait_for("return document.querySelectorAll('#suppliers tr').length === 6")
            wait_for("return document.getElementById('lot').textContent.includes('ff7cdb7c-2da2-42eb-978b-c5a4f0ccee74')")
            wait_for("return document.querySelector('#issues').textContent.includes('PACK-RH-DEMO-202612111200')")
            script("const d=document.querySelector('#day');d.value='2035-01-01';d.dispatchEvent(new Event('change'))")
            wait_for("return document.querySelector('#lot').textContent.includes('No available lot')")
            script("const d=document.querySelector('#day');d.value='2026-12-11';document.querySelector('#pick button').click()")
            wait_for("return document.querySelector('#lot').textContent.includes('250')")
            print("Chrome rendered six suppliers, native issue status, and the no-lot and restored pick states.")
        finally:
            if 'base' in locals():
                close = urllib.request.Request(endpoint+base,method="DELETE")
                try:
                    urllib.request.urlopen(close, timeout=10).close()
                except OSError:
                    pass
            driver.terminate()


if __name__ == "__main__":
    run()

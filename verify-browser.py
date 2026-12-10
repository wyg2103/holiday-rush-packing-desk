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
            def wait_for(js, inspect=None):
                for _ in range(100):
                    if script(js):
                        return
                    time.sleep(.15)
                observed = json.dumps(script(inspect), ensure_ascii=True) if inspect else ""
                raise AssertionError("Dashboard state was not reached: " + js + " " + observed)
            auth = base64.b64encode(("SuperUser:"+os.environ["PACKING_PASSWORD"]).encode()).decode()
            command(base + "/goog/cdp/execute", {"cmd":"Network.enable","params":{}})
            command(base + "/goog/cdp/execute", {"cmd":"Network.setExtraHTTPHeaders",
                    "params":{"headers":{"Authorization":"Basic "+auth}}})
            command(base + "/url", {"url":BASE + "/packing/"})
            wait_for("return document.querySelectorAll('#suppliers tr').length === 6")
            wait_for("return document.getElementById('lot').textContent.includes('ff7cdb7c-2da2-42eb-978b-c5a4f0ccee74')")
            wait_for("return !!document.querySelector('#issues .issue')")
            script("const s=[...document.querySelectorAll('#holds summary')].find(s => s.textContent === 'Shortbread Tin'); s.click()")
            wait_for("const d=document.querySelector('#holds details[open]'); return d && d.querySelectorAll('li').length === 3 && "
                     "d.textContent.includes('372c1c4a-8e8c-4073-8847-c591e4355023') && d.textContent.includes('780 Each')")
            if os.environ.get("PACKING_CI_FIXTURES") == "1":
                wait_for("return document.querySelectorAll('#issues .issue').length === 10 && document.querySelector('#issues').textContent.includes('PACK-RH-LIVE-20261208')")
                wait_for("return document.querySelector('#weather').textContent.includes('65% outdoor RH · Open-Meteo') && document.querySelector('#weather').textContent.includes('Peak across live observations 76%') && document.querySelector('#replay').textContent.includes('83%')",
                         "return ['weather','replay','status'].map(id => document.getElementById(id).textContent)")
            script("const d=document.querySelector('#day');d.value='2026-12-10';d.dispatchEvent(new Event('change'))")
            wait_for("return document.querySelector('#day').validity.rangeUnderflow && document.querySelector('#lot').textContent.includes('on or after 2026-12-11')")
            script("const d=document.querySelector('#day');d.value='2026-12-20';d.dispatchEvent(new Event('change'))")
            wait_for("return document.querySelector('#lot').textContent.includes('670') && document.querySelector('#lot').textContent.includes('37cc8de1-a77f-4486-a07b-b07cfdb335d2')")
            script("const d=document.querySelector('#day');d.value='2035-01-01';d.dispatchEvent(new Event('change'))")
            wait_for("return document.querySelector('#lot').textContent.includes('No available lot')")
            script("const d=document.querySelector('#day');d.value='2026-12-11';document.querySelector('#pick button').click()")
            wait_for("return document.querySelector('#lot').textContent.includes('250')")
            wait_for("return document.querySelectorAll('#suppliers meter').length === 6")
            for pattern, available in [("*PackingOTDSUP0001", 5), ("*PackingOTD*", 0)]:
                command(base + "/goog/cdp/execute", {"cmd":"Network.setBlockedURLs","params":{"urls":[pattern]}})
                command(base + "/refresh", {})
                wait_for("return document.querySelectorAll('#suppliers tr').length === 6 && "
                         f"document.querySelectorAll('#suppliers meter').length === {available} && "
                         f"[...document.querySelectorAll('#suppliers tr')].filter(r => r.cells[2].textContent === 'KPI unavailable').length === {6 - available} && "
                         "document.querySelector('#call').textContent.includes('ranking incomplete')")
                wait_for("return document.querySelector('#lot').textContent.includes('250')")
                if os.environ.get("PACKING_CI_FIXTURES") == "1":
                    wait_for("return document.querySelector('#weather').textContent.includes('Peak across live observations 76%')")
            if os.environ.get("PACKING_CI_FIXTURES") == "1":
                command(base + "/goog/cdp/execute", {"cmd":"Network.setBlockedURLs", "params":{"urls":[]}})
                command(base + "/url", {"url":BASE + "/csp/sc/_DeepSee.UserPortal.DashboardViewer.zen?DASHBOARD=Packing%20Warehouse.dashboard"})
                wait_for("""
                    function visibleText(win) {
                        let text = win.document.body?.innerText || '';
                        for (const frame of win.document.querySelectorAll('iframe,frame')) {
                            if (frame.contentDocument) text += ' ' + visibleText(frame.contentWindow);
                        }
                        return text;
                    }
                    const text = visibleText(window);
                    return ['SUP-0001', 'SUP-0006', 'Open-Meteo', 'Demo replay'].every(s => text.includes(s));
                """, "return document.title")
                print("Native dashboard viewer rendered supplier rows and both humidity sources.")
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

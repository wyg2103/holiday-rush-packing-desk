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
                    "params":{"headers":{"Authorization":"Basic "+auth, "Accept-Language":"en-US,en;q=0.9"}}})
            def cdp(cmd, **params):
                return command(base + "/goog/cdp/execute", {"cmd":cmd, "params":params})

            def size(width, height):
                cdp("Emulation.setDeviceMetricsOverride", width=width, height=height, deviceScaleFactor=1, mobile=False)

            def check(condition):
                wait_for("return " + condition,
                         "return [document.title,el('status').textContent,el('call').textContent,el('weather').textContent,"
                         "document.querySelectorAll('meter').length,el('issues').childElementCount,"
                         "performance.getEntriesByType('resource').filter(e=>e.responseStatus>=400)"
                         ".map(e=>[e.name,e.responseStatus]),document.body.innerText.slice(0,700)]")

            def click(selector):
                script(f"document.querySelector({json.dumps(selector)}).click()")

            def view(name):
                click(f'nav a[href="#{name}"]')
                check(f"!document.querySelector('[data-view={name}]').hidden && "
                      f"document.querySelector('nav a[aria-current]').hash === '#{name}'")
                check("document.documentElement.scrollWidth <= innerWidth")

            def change_day(*dates):
                script("const input = document.querySelector('#day'); for (const value of " + json.dumps(dates) +
                       ") {input.value = value; input.dispatchEvent(new Event('change'))}")

            def shot(name):
                folder = os.environ.get("PACKING_SCREENSHOTS")
                if folder:
                    with open(os.path.join(folder, name + ".png"), "xb") as out:
                        out.write(base64.b64decode(command(base + "/screenshot")))

            fixtures = os.environ.get("PACKING_CI_FIXTURES") == "1"
            cdp("Emulation.setLocaleOverride", locale="en-US")
            size(1440, 960)
            command(base + "/url", {"url":BASE + "/packing/"})
            stock = ("el('day').value === '2026-12-14' && el('ready').textContent === '117' && "
                     "el('total').textContent === '140' && el('holdUnits').textContent === '73,117' && "
                     "el('decision').textContent.includes('Need 50 more') && el('mode').textContent === 'Stock only'")
            check(stock)
            check("new Set([...document.querySelectorAll('[id]')].map(n=>n.id)).size === document.querySelectorAll('[id]').length")
            check("el('priorityTitle').textContent.includes('Cocoa Ridge') && el('waiting').textContent === '23 orders waiting'")
            check("el('lot').textContent.includes('ff7cdb7c-2da2-42eb-978b-c5a4f0ccee74')")
            check("document.querySelectorAll('#supplierRows meter').length === 6 && !!document.querySelector('#issues .issue')")
            check("el('rhNote').textContent !== 'Checking feed' && !el('status').textContent")
            check("el('trackRecord').innerText.includes('SUP-0003 · 85.2%') && "
                  "el('trackRecord').innerText.includes('8 POs still short') && el('earlier').innerText.includes('127 due before')")
            check("el('waitingValue').textContent === '$1,974.58' && el('balanceNote').textContent.includes('$9,233.14') && "
                  "el('simPart').textContent.includes('440 of 870') && el('line').options.length === 6 && "
                  "document.querySelector('img.mark').naturalWidth > 0")
            shot('dispatch')
            click('#evidence summary')
            check("el('inbound').innerText.includes('SUP-0003') && el('inbound').innerText.includes('2f68421d') && "
                  "el('inbound').innerText.includes('d9882c88')")
            click('#evidence summary')
            click('#orders summary')
            check("document.querySelector('#orders details[open]').innerText.includes('consumes no stock')")
            click('#next')
            check("el('pageNote').textContent === '9–16 of 23'")
            click('#prev')
            click('[data-filter=ready]')
            click('#orders summary')
            check("document.querySelector('#orders details[open]').innerText.includes(' · Lot ')")
            script("el('search').value=document.querySelector('#orders strong').textContent.slice(0,8); "
                   "el('search').dispatchEvent(new Event('input'))")
            check("el('pageNote').textContent === '1–1 of 1' && el('next').disabled && el('prev').disabled")
            click('[data-case=partial]')
            check("el('ready').textContent === '139' && el('impact').textContent.includes('391 held') && "
                  "el('waiting').textContent === '1 order waiting'")
            check("el('orders').innerText.includes('071ff5a0') && el('orders').innerText.includes('CUST007')")
            check("el('waitingValue').textContent === '$129.97' && el('orders').innerText.includes('$129.97')")
            click('[data-case=bridge]')
            check("el('ready').textContent === '140' && el('impact').textContent.includes('+23 orders') && "
                  "el('readyNote').textContent.includes('SIMULATION') && el('orders').innerText.includes('Ready in preview')")
            check("el('trackRecord').hidden")
            shot('preview')
            script("el('search').value='071ff5a0'; el('search').dispatchEvent(new Event('input'))")
            click('#orders summary')
            check("el('orders').innerText.includes('94ea57b8') && el('orders').innerText.includes('CUST007')")
            click('#inspections summary')
            click('[data-case=short]')
            check("el('impact').textContent.includes('1 short dated') && el('ready').textContent === '139' && "
                  "el('inspectionRows').innerText.includes('2027-01-04')")
            click('[data-case=pending]')
            check("el('impact').textContent.includes('440 held') && el('ready').textContent === '117'")
            script("for (const key of ['full','partial','bridge']) document.querySelector('[data-case='+key+']').click()")
            check("el('impact').textContent.includes('390 held') && el('ready').textContent === '140'")
            script("el('line').selectedIndex = 1; el('line').dispatchEvent(new Event('change'))")
            check(stock + " && el('simPart').textContent.includes('cbe56f78') && el('units').max === '210'")
            script("el('units').value = 211")
            check("!el('units').validity.valid")
            script("el('units').value = 50")
            click('#release button')
            check("el('ready').textContent === '140' && el('impact').textContent.includes('160 held') && "
                  "el('inspectionRows').textContent.includes('2027-01-05')")
            change_day('2026-12-23')
            check("el('ready').textContent === '150' && el('line').value.startsWith('d9882c88')")
            click('[data-case=full]')
            check("el('ready').textContent === '189' && el('net').textContent.includes('+$4,209.20') && "
                  "el('changeFilters').innerText.includes('Newly ready 55') && el('changeFilters').innerText.includes('Back to waiting 16')")
            click('[data-filter=backToWaiting]')
            check("el('pageNote').innerText === '1–8 of 16' && el('orders').innerText.includes('Back to waiting')")
            click('#orders summary')
            check("['33735183', '$114.98', '3 × Gingerbread Cookies', 'earlier orders now consume stock']"
                  ".every(s => document.querySelector('#orders details[open]').innerText.includes(s))")
            size(1440, 1250)
            shot('trade-offs')
            size(1440, 960)
            click('[data-filter=newlyReady]')
            check("el('pageNote').innerText === '1–8 of 55'")
            click('[data-filter=unchanged]')
            check("el('pageNote').innerText === '1–8 of 170'")
            check("!el('protection').hidden && !el('protection').open && "
                  "el('protectTitle').innerText.includes('Review 16 displaced orders')")
            click('#protectTitle')
            check("el('protection').open && el('keepFirst').innerText.includes('33735183')")
            click('#keepFirst')
            check("el('ready').textContent === '188' && el('protection').open && "
                  "['-$124.96','2 orders due before','258f96f8','Last eligible ship day'].every(s=>el('keepResult').innerText.includes(s)) && "
                  "['9ad1f6cd','b27fa38f','$239.94','$114.98'].every(s=>el('keepMoves').innerText.includes(s))")
            check("el('protectTitle').getBoundingClientRect().top >= 0 && "
                  "el('keepMoves').getBoundingClientRect().bottom <= innerHeight && "
                  "['c89ee14d','41e15c52','Jan 14, 2027'].every(s=>el('keepResult').innerText.includes(s))")
            shot('protected-order')
            click('#keepMoves details:last-child button')
            check("el('orders').childElementCount === 1 && ['33735183','Protected in preview','258f96f8','2027-01-14']"
                  ".every(s=>el('orders').innerText.includes(s))")
            click('#keepChoices summary')
            click('#keepList input[value^=\"3760cbee\"]')
            check("el('keepSelected').textContent.includes('(2)')")
            click('#keepSelected')
            check("el('ready').textContent === '188' && el('keepResult').innerText.includes('-$39.98')")
            click('#keepChoices summary')
            click('#keepList input[value^=\"33735183\"]')
            click('#keepSelected')
            check("el('ready').textContent === '190' && el('keepResult').innerText.includes('+$174.97') && "
                  "el('keepMoves').innerText.includes('b27fa38f')")
            click('#keepChoices summary')
            for prefix in ('d2896dd4', '753c3570', '86531c91', '43e61343', 'c3c19dbb', 'bb7cbb4d'):
                click(f'#keepList input[value^="{prefix}"]')
            check("el('keepSelected').textContent.includes('(7)')")
            click('#keepSelected')
            check("el('ready').textContent === '191' && el('keepResult').innerText.includes('+$129.98')")
            click('#keepChoices summary')
            click('#keepList input[value^="efede0e7"]')
            check("el('keepSelected').textContent.includes('(8)')")
            click('#keepSelected')
            check("el('ready').textContent === '191' && el('keepResult').innerText.includes('+$15.00') && "
                  "el('keepMoves').textContent.includes('efede0e7')")
            click('#keepDisplaced')
            check("el('ready').textContent === '187' && el('protectTitle').innerText.includes('9 from the original') && "
                  "el('keepResult').innerText.includes('-$259.93')")
            size(390, 845)
            check("document.documentElement.scrollWidth <= innerWidth")
            click('#keepReady')
            check("el('ready').textContent === '186' && el('keepResult').innerText.includes('-$654.86') && "
                  "el('keepMoves').innerText.includes('Now waiting · 19') && el('protectTitle').innerText.includes('0 from the original') && "
                  "el('keepResult').innerText.includes('112 of 150 protected orders') && "
                  "el('protectTitle').getBoundingClientRect().top >= 0 && el('keepResult').getBoundingClientRect().top < innerHeight && "
                  "document.documentElement.scrollWidth <= innerWidth")
            shot('protected-mobile')
            size(1440, 960)
            click('#keepDefault')
            check("el('ready').textContent === '189' && !el('protection').open && !el('keepResult').textContent && "
                  "el('changeFilters').innerText.includes('Back to waiting 16')")
            click('#inspections summary')
            script("el('units').value = 440")
            click('#release button')
            check("el('ready').textContent === '189' && el('impact').innerText.includes('Custom · 440 eligible')")
            click('#protectTitle')
            click('#keepFirst')
            check("el('ready').textContent === '188' && el('impact').innerText.includes('Custom · 440 eligible') && "
                  "el('inspectionRows').textContent.includes('WHAT-IF-') && el('keepResult').innerText.includes('-$124.96')")
            click('[data-case=full]')
            check("el('ready').textContent === '189' && el('impact').innerText.includes('Sample · 440 eligible') && "
                  "!el('protection').open && !el('keepResult').textContent && !el('keepList').querySelector(':checked')")
            click('#protectTitle')
            click('#keepFirst')
            check("el('ready').textContent === '188'")
            change_day('2026-12-24')
            check("el('ready').textContent === '128' && el('protection').hidden && !el('keepResult').textContent")
            change_day('2026-12-29')
            check("el('ready').textContent === '70' && el('line').value.startsWith('b78908ef') && "
                  "el('decision').textContent.includes('415') && el('simPart').textContent.includes('460 of 1,090')")
            click('#cases button:last-child')
            check("el('ready').textContent === '114' && el('changes').innerText.includes('Newly ready 44')")
            change_day('2026-12-14')
            check(stock)
            click('[data-case=bridge]')
            check("el('ready').textContent === '140'")
            view('inventory')
            check("el('ready').innerText === '117' && el('cutoff').innerText.includes('2027-01-05') && el('bands').innerText.includes('49,666')")
            script("el('item').value='PART001'; el('item').dispatchEvent(new Event('change'))")
            check("el('lot').innerText.includes('10 Each') && el('lot').innerText.includes('179458b8') && !el('lot').innerText.includes('QC-')")
            script("el('item').value='PART006'")
            click('#pick button')
            check("el('lot').innerText.includes('250 Each')")
            shot('inventory')
            script("[...document.querySelectorAll('#holds summary')].find(s => s.textContent === 'Shortbread Tin').click()")
            check("document.querySelectorAll('#holds details[open] li').length === 3 && "
                  "el('holds').innerText.includes('372c1c4a-8e8c-4073-8847-c591e4355023') && el('holds').innerText.includes('780 Each')")
            change_day('2026-12-10')
            check("el('day').validity.rangeUnderflow && el('lot').textContent.includes('on or after 2026-12-11') && "
                  "el('ready').textContent === '–' && !el('holds').textContent && el('planArea').hidden")
            change_day('2035-01-01')
            check("el('lot').textContent.includes('No available lot') && el('ready').textContent === '0'")
            change_day('2026-12-19', '2026-12-11', '2026-12-20')
            check("el('lot').textContent.includes('670') && el('lot').textContent.includes('37cc8de1-a77f-4486-a07b-b07cfdb335d2') && "
                  "el('cutoff').textContent.includes('2027-01-11') && el('holdUnits').textContent === '77,924' && "
                  "el('ready').textContent === '137'")
            change_day('2026-12-14')
            check(stock)
            view('dispatch')
            click('#trackRecord')
            check("!document.querySelector('[data-view=suppliers]').hidden")
            check("el('supplierChoice').value === 'SUP-0003'")
            check("el('call').innerText.includes('88 orders') && el('call').innerText.includes('only 3') && "
                  "el('supplierRows').rows[0].innerText.includes('SUP-0005')")
            shot('suppliers')

            def choose(control, value):
                script("const input = el(" + json.dumps(control) + "); input.value = " + json.dumps(value) +
                       "; input.dispatchEvent(new Event('change', {bubbles:true}))")

            def supplier_report(code, values):
                choose('supplierChoice', code)
                check("el('supplierChoice').value === " + json.dumps(code) + " && " + json.dumps(values) +
                      r".every(v => el('supplierSummary').innerText.match(/\d+(?:\.\d+)?%?/g)?.includes(v))")

            supplier_report('', ['79.4%', '58.7%', '410', '32', '700'])
            check("el('supplierLines').rows.length === 6 && el('mondayPriority').innerText.trim().length > 0")
            priority = script("return el('mondayPriority').innerText")
            supplier_report('SUP-0005', ['55.8%', '56.7%', '67', '3', '117'])
            check("el('supplierLines').rows.length === 2 && [...el('supplierLines').rows].every(r => "
                  "r.innerText.includes('2026-12-13') && !r.innerText.includes('d9882c88'))")
            check("el('mondayPriority').innerText === " + json.dumps(priority))
            supplier_report('SUP-0003', ['85.2%', '64.9%', '71', '8', '100'])
            check("[...el('supplierLines').rows].some(r => ['call','2026-12-09','d9882c88','30','440','870','2f68421d']"
                  ".every(s => r.innerText.toLowerCase().includes(s)))")
            check("el('mondayPriority').innerText === " + json.dumps(priority))
            shot('supplier-call')
            choose('supplierChoice', 'SUP-0001')
            check("!el('supplierLines').rows.length && !el('noLines').hidden && "
                  "el('mondayPriority').innerText === " + json.dumps(priority))
            size(375, 812)
            check("document.documentElement.scrollWidth <= innerWidth && el('supplierChoice').getClientRects().length")
            supplier_report('', ['79.4%', '58.7%', '410', '32', '700'])
            check("el('supplierLines').rows.length === 6 && document.documentElement.scrollWidth <= innerWidth")
            view('dispatch')

            # A call belongs to one date and inbound line. It does not confirm a receipt.
            click('#handoff summary')
            check("['2f68421d','d9882c88','line 30','440','870'].every(s => el('handoffLine').innerText.includes(s)) && "
                  "el('handoffStock').innerText.includes('$1,974.58') && document.documentElement.scrollWidth <= innerWidth")
            choose('handoffOutcome', 'waiting')
            choose('handoffFollowUp', '10000-01-01')
            choose('handoffOutcome', 'unavailable')
            click('[data-case=partial]')
            check("el('ready').textContent === '139' && el('handoffOutcome').value === 'unavailable' && "
                  "el('handoffDownload').disabled && el('handoffPrint').disabled")
            click('#clearFollowUp')
            click('[data-case=stock]')
            check(stock + " && !el('handoffDownload').disabled")
            choose('handoffOutcome', 'waiting')
            choose('handoffFollowUp', '2026-12-15')
            check("el('handoffAction').innerText.includes('Escalate now') && el('ready').innerText === '117'")
            choose('handoffFollowUp', '2026-12-14')
            script("el('line').selectedIndex = 1; el('line').dispatchEvent(new Event('change'))")
            check("el('handoffOutcome').value === 'pending' && !el('handoffFollowUp').value")
            choose('handoffOutcome', 'unavailable')
            check("el('handoffAction').innerText.includes('Exclude this line') && el('ready').innerText === '117'")
            script("el('line').selectedIndex = 0; el('line').dispatchEvent(new Event('change'))")
            check("el('handoffOutcome').value === 'waiting' && el('handoffFollowUp').value === '2026-12-14'")
            script("el('handoff').scrollIntoView()")
            shot('handoff-mobile')

            # The Power BI walkthrough compares each receipt with stock on the same ship date.
            # Ready, waiting, newly ready, back to waiting, net cents, released, held and short dated.
            plans = [
                [117, 23, 0, 0, 0, 0, 0, 0],
                [117, 23, 0, 0, 0, 0, 440, 0],
                [139, 1, 22, 0, 184461, 49, 391, 0],
                [140, 0, 23, 0, 197458, 50, 390, 0],
                [139, 1, 22, 0, 184461, 49, 390, 1],
                [140, 0, 23, 0, 197458, 440, 0, 0],
                [150, 91, 0, 0, 0, 0, 0, 0],
                [189, 52, 55, 16, 420920, 440, 0, 0],
                [70, 243, 0, 0, 0, 0, 0, 0],
                [114, 199, 44, 0, 276440, 460, 0, 0],
            ]
            for number, values in enumerate(plans, 1):
                key = f"{number:02d}"
                day, expiry, part = (('14', '2027-01-05', 'PART001') if number <= 6 else
                                     ('23', '2027-01-14', 'PART001') if number <= 8 else
                                     ('29', '2027-01-20', 'PART003'))
                choose('reportPlan', key)
                check(f"el('reportPlan').value === '{key}' && el('day').value === '2026-12-{day}' && "
                      f"el('reportSummary').dataset.plan === '{key}' && el('reportSummary').getClientRects().length && "
                      f"el('ready').textContent === '{values[0]}' && el('total').textContent === '{sum(values[:2])}' && "
                      f"el('planFacts').textContent.includes('{part}') && el('planFacts').textContent.includes('{expiry}') && "
                      "document.documentElement.scrollWidth <= innerWidth")
                observed = script("""
                    return ['Ready','Waiting','Joined','Dropped','Cents','Released','Held','Short'].map(key => {
                        const field = el('fact' + key);
                        return field.getClientRects().length && field.innerText.trim() ? field.value : null;
                    });
                """)
                assert observed == list(map(str, values)), (key, observed, values)
                if number in (3, 5):
                    check("['071ff5a0','CUST007','$129.97'].every(s => el('orders').innerText.includes(s))")
                if number == 5:
                    check("el('handoffReceipt').innerText.includes('49 eligible') && "
                          "el('handoffReceipt').innerText.includes('1 short dated') && "
                          "el('handoffOrders').innerText.includes('071ff5a0')")
                    size(1440, 960)
                if number == 8:
                    check("el('factCents').innerText.includes('$4,209.20')")
                    check("el('handoffOutcome').value === 'pending' && !el('handoffFollowUp').value && "
                          "el('handoffOrders').querySelectorAll('li').length === 16")
                    script("el('handoff').open=false; el('reportPlan').closest('article').scrollIntoView()")
                    shot('release-impact')
                    click('#handoff summary')
                    click('[data-filter=backToWaiting]')
                    check("el('pageNote').innerText === '1–8 of 16' && el('orders').innerText.includes('33735183')")
                    click('#protectTitle')
                    click('#keepFirst')
                    check("el('ready').textContent === '188' && el('reportSummary').hidden && !el('reportPlan').value")
                    check("el('handoffDecision').innerText.includes('15 back to waiting') && "
                          "el('handoffPriority').innerText.includes('-$124.96') && "
                          "el('handoffOrders').querySelectorAll('li').length === 18")
                    choose('handoffOutcome','expected')
                    script("el('handoff').scrollIntoView()")
                    shot('shift-handoff')
                    # Read the actual text blob in memory. No file is created on the runner.
                    script("""
                        const original = HTMLAnchorElement.prototype.click;
                        const makeURL = URL.createObjectURL;
                        URL.createObjectURL = blob => {
                            blob.text().then(t => window.sheetText = t);
                            return makeURL(blob);
                        };
                        HTMLAnchorElement.prototype.click = function () {
                            window.sheetName = this.download;
                        };
                        try { el('handoffDownload').click(); }
                        finally { HTMLAnchorElement.prototype.click = original; URL.createObjectURL = makeURL; }
                    """)
                    check("window.sheetName === 'shift-handoff-2026-12-23.txt' && window.sheetText && "
                          "['SIMULATION','Supplier expects delivery','9ad1f6cd','b27fa38f','33735183','-$124.96','15 back to waiting']"
                          ".every(s => window.sheetText.includes(s)) && !window.sheetText.includes('CUST') && "
                          "!window.sheetText.includes('Dec 14, 2026')")
                    cdp('Emulation.setEmulatedMedia', media='print')
                    printed = script("""
                        const original = window.print;
                        let verified = false;
                        window.print = () => {
                            const orders = el('handoffOrders');
                            verified = !!el('handoffSheet').getClientRects().length &&
                                !el('queue').getClientRects().length && !el('handoffCall').getClientRects().length &&
                                orders.scrollHeight <= orders.clientHeight + 1;
                        };
                        try { el('handoffPrint').click(); }
                        finally { window.print = original; }
                        return verified && !document.body.classList.contains('print-handoff');
                    """)
                    cdp('Emulation.setEmulatedMedia', media='')
                    assert printed, "Incomplete print view"
                    click('#keepReady')
                    check("el('ready').textContent === '186' && el('handoffPriority').innerText.includes('-$654.86') && "
                          "el('handoffDecision').innerText.includes('0 back to waiting') && "
                          "el('handoffOrders').innerText.includes('Now waiting vs. default priority · 19')")
                if number == 10:
                    check("el('line').value.startsWith('b78908ef') && el('simPart').textContent.includes('460 of 1,090')")
            choose('reportPlan', '01')
            check(stock + " && el('reportSummary').dataset.plan === '01' && !el('reportSummary').hidden")
            click('#inspections summary')
            script("el('units').value = 48")
            click('#release button')
            check("el('impact').innerText.includes('Custom · 48 eligible') && el('reportSummary').hidden && "
                  "!el('reportPlan').value")
            choose('reportPlan', '01')
            check(stock + " && el('reportPlan').value === '01' && !el('reportSummary').hidden")
            check("el('handoffOutcome').value === 'waiting' && el('handoffFollowUp').value === '2026-12-14'")
            click('#handoff summary')
            script("""
                for (const id of ['08','10','03']) {
                    el('reportPlan').value = id;
                    el('reportPlan').dispatchEvent(new Event('change'));
                }
            """)
            check("el('day').value === '2026-12-14' && el('ready').textContent === '139' && "
                  "el('reportPlan').value === '03' && el('handoffOrders').textContent.includes('071ff5a0')")
            choose('reportPlan', '01')
            check(stock)
            script("window.scrollTo(0,0)")
            print("Chrome checked shift actions, delivery scenarios, draft isolation, handoff text and print layout.")
            print("Chrome verified supplier filters and all ten Power BI decisions against the SCO sample.")

            def create_decision(reason):
                view('decisions')
                check("!el('decisionNew').disabled")
                click('#decisionNew')
                check("!el('decisionForm').hidden")
                script("el('decisionReason').value = " + json.dumps(reason) +
                       "; el('decisionReason').dispatchEvent(new Event('input', {bubbles:true}))")
                click('#decisionSubmit')
                check("el('decisionState').textContent === 'pending' && !el('decisionDetail').hidden && "
                      "el('decisionIntent').textContent.includes(" + json.dumps(reason) + ")")

            def act(action, note, status):
                old = script("return Number(el('decisionVersion').textContent)")
                button = f'#decisionActions [data-action="{action}"]'
                script("el('decisionNote').value = " + json.dumps(note) +
                       "; el('decisionNote').dispatchEvent(new Event('input', {bubbles:true}))")
                check("!!document.querySelector(" + json.dumps(button + ":enabled") + ")")
                click(button)
                check(f"Number(el('decisionVersion').textContent) === {old + 1} && "
                      f"el('decisionState').textContent === '{status}' && "
                      "el('decisionEvents').textContent.includes(" + json.dumps(note) + ")")

            def check_decision_filters():
                def cleared():
                    check("!el('decisionRefresh').disabled && !el('decisionMessage').textContent && "
                          "el('decisionDetail').hidden && !el('decisionEmpty').hidden && "
                          "!el('decisionId').textContent && !el('decisionNote').value && "
                          "!el('decisionActions').childElementCount && "
                          "!el('decisionList').querySelector('[aria-current]')")

                def open_record(uid):
                    selector = f'#decisionList button[data-id="{uid}"]'
                    click(selector)
                    check(f"!el('decisionDetail').hidden && el('decisionId').textContent === '{uid}' && "
                          f"document.querySelector('{selector}').getAttribute('aria-current') === 'true'")

                create_decision('Check stock before the morning shift')
                first = script("return el('decisionId').textContent")
                act('handoff', 'Check stock with the next shift', 'pending')
                create_decision('Review the next wave separately')
                second = script("return el('decisionId').textContent")
                assert first != second
                script("el('decisionNote').value = 'Note for the second wave'")
                choose('decisionFilter', 'pending')
                check(f"el('decisionId').textContent === '{second}' && "
                      "el('decisionNote').value === 'Note for the second wave'")
                choose('decisionFilter', 'handoff')
                check(f"el('decisionList').querySelector('button[data-id=\"{first}\"]') && "
                      f"!el('decisionList').querySelector('button[data-id=\"{second}\"]')")
                cleared()
                click('#decisionRefresh')
                cleared()
                view('dispatch')
                view('decisions')
                cleared()
                open_record(first)
                act('approve', 'Approve the morning shift only', 'approved')
                check(f"el('decisionId').textContent === '{first}' && el('decisionFilter').value === 'all'")
                act('acknowledge', 'Morning shift received', 'approved')
                size(390, 845)
                choose('decisionFilter', 'handoff')
                check("el('decisionList').textContent.includes('No matching decisions.')")
                cleared()
                click('#decisionRefresh')
                cleared()
                choose('decisionFilter', 'all')
                cleared()
                open_record(second)
                check("el('decisionState').textContent === 'pending' && el('decisionVersion').textContent === '1'")
                act('cancel', 'Withdraw the second wave', 'cancelled')
                open_record(first)
                check("el('decisionState').textContent === 'approved' && el('decisionHandoff').textContent.includes('Received')")
                act('cancel', 'Finish the morning review', 'cancelled')
                size(1440, 960)
                print("Chrome verified decision selection, cleared actions, refresh, re-entry and approval target.")

            def receipt_review():
                choose('reportPlan', '08')
                check("el('ready').textContent === '189'")
                click('#protectTitle')
                click('#keepChoices summary')
                click('#keepList input[value^="3760cbee"]')
                click('#keepSelected')
                check("el('ready').textContent === '190'")
                create_decision('Check the receipt before promising delivery')
                check("el('decisionMeta').textContent.includes('14,332.17')")
                act('approve', 'Keep one earlier commitment', 'conditional')
                check("!document.querySelector('#decisionActions [data-action=start]') && el('decisionTasks').hidden")
                act('handoff', 'Verify the lot labels', 'conditional')
                choose('decisionFilter', 'handoff')
                check("!!el('decisionList').querySelector('button[data-id]')")
                choose('decisionFilter', 'all')
                act('acknowledge', 'Taking the next shift', 'conditional')
                size(390, 845)
                check("document.documentElement.scrollWidth <= innerWidth")
                size(1440, 960)
                act('cancel', 'No physical receipt yet', 'cancelled')
                view('dispatch')
                choose('reportPlan', '01')
                check(stock)

            if script("return el('nativeLink').hostname === 'github.com'"):
                check("decisionRehearsal && !el('decisionReset').hidden")
                receipt_review()
                create_decision('Confirm the stock-only queue')
                act('approve', 'Queue reviewed', 'approved')
                act('start', 'Use eligible batches', 'active')
                check("el('taskOrder').options.length === 117 && el('taskPicks').children.length > 0")
                choose('taskOutcome', 'exception')
                act('report', 'Inspect a damaged carton', 'active')
                check("el('decisionExceptions').textContent === '1' && el('decisionCompleted').textContent === '0'")
                ticket = script("return el('taskOrder').value")
                choose('decisionFilter', 'exceptions')
                check("!el('decisionDetail').hidden && el('decisionList').querySelector('[aria-current]') && "
                      "el('taskOrder').value === " + json.dumps(ticket))
                choose('taskOutcome', 'done')
                act('report', 'Second order checked', 'active')
                check("el('decisionCompleted').textContent === '1'")
                act('handoff', 'Review the damaged carton on the next shift', 'active')
                script("el('decisionDetail').scrollIntoView()")
                shot('decision-rehearsal')
                click('#decisionReset')
                check("el('decisionDetail').hidden && !el('decisionList').querySelector('button[data-id]')")
                check_decision_filters()
                click('#decisionReset')
                check("el('decisionDetail').hidden && !el('decisionList').querySelector('button[data-id]') && "
                      "!performance.getEntriesByType('resource').some(e => e.name.includes('/packing/decisions'))")
                view('dispatch')
                check(stock)
            else:
                view('decisions')
                check("!decisionRehearsal && el('decisionReset').hidden && !el('decisionNew').disabled && "
                      "!el('decisionMessage').textContent && el('decisionSource').textContent.includes('117 ready')")
                click('#decisionNew')
                check("!el('decisionForm').hidden && !el('decisionReason').validity.valid")
                click('#decisionDiscard')
                check("el('decisionForm').hidden")

            view('humidity')
            check("document.querySelector('#issues a').getAttribute('href').startsWith('/api/SC/scdata/v1/issues/PACK-RH-')")
            if fixtures:
                view('dispatch')
                receipt_review()
                check_decision_filters()
                view('humidity')
                check("document.querySelectorAll('#issues .issue').length === 10 && el('issues').textContent.includes('PACK-RH-LIVE-20261208')")
                check("el('weather').textContent.includes('65% outdoor RH · Open-Meteo') && el('weather').textContent.includes('Stale') && "
                      "el('peak').textContent.includes('Peak across live observations 76%') && el('replay').textContent.includes('83%')")
                check("el('alertNote').textContent.includes('10 of 11') && el('openBadge').textContent === '11'")
                click('#moreIssues')
                check("el('openIssues').children.length === 11 && el('moreIssues').hidden")
                check("el('pollTotals').textContent.includes('0 total polls') && el('pollChart').children.length === 5")
                script("el('openIssues').scrollTop=1000; window.oldCards=el('openIssues').firstChild; "
                       "document.dispatchEvent(new Event('visibilitychange'))")
                check("el('openIssues').firstChild !== window.oldCards && el('openIssues').children.length === 11 && "
                      "el('openIssues').scrollTop > 0 && el('openIssues').lastChild.innerText.includes('202612090800')")
                cdp("Network.setBlockedURLs", urls=["*/packing/alerts?after=*"])
                script("document.dispatchEvent(new Event('visibilitychange'))")
                check("!el('retryIssues').hidden && !el('openIssues').children.length && el('openBadge').hidden")
                cdp("Network.setBlockedURLs", urls=[])
                click('#retryIssues')
                check("el('openIssues').children.length === 11 && el('retryIssues').hidden")
            else:
                check("el('weather').innerText.includes('83%') || el('replay').innerText.includes('83%')")
                check("el('pollChart').children.length === 5 && el('pollTotals').textContent.includes('total poll')")
            shot('humidity')
            check("!performance.getEntriesByType('resource').some(r => r.name.endsWith('/packing/interfaces'))")
            click('#collector a[href="#interfaces"]')
            check("!document.querySelector('[data-view=interfaces]').hidden && !el('traffic').hidden")
            check("el('targets').rows.length > 0 && el('scope').textContent === 'All targets' && "
                  "el('errorTotals').textContent.includes('flagged')")
            click('#targets button')
            check("document.querySelector('#targets button').getAttribute('aria-pressed') === 'true' && "
                  "el('scope').textContent === document.querySelector('#targets button').textContent")
            click('#allTargets')
            check("el('allTargets').getAttribute('aria-pressed') === 'true'")
            shot('interfaces')
            cdp("Network.setBlockedURLs", urls=["*/packing/interfaces"])
            click('#reloadTraffic')
            check("el('traffic').hidden && el('trafficStatus').innerText.includes('unavailable') && "
                  "el('ready').innerText === '117'")
            cdp("Network.setBlockedURLs", urls=[])
            click('#reloadTraffic')
            check("!el('traffic').hidden")
            script("renderTraffic({targets:[],limit:1000})")
            check("el('traffic').hidden && el('trafficStatus').innerText.includes('No SC requests')")
            if fixtures:
                import runpy
                example = runpy.run_path("verify-native.py")["check_message_errors"]()
                script("renderTraffic(" + json.dumps(example) + "); "
                       "text('trafficStatus','Isolated SC test · 7 sample requests and 3 replies · all test headers rolled back.')")
                check("el('errorTotals').textContent === '4 of 7 flagged · 57.1%' && "
                      "el('errorCodes').children.length === 4 && el('errorCodes').innerText.includes('2 · 50.0%') && "
                      "el('errorCodes').innerText.includes('Unclassified')")
                size(1440, 1080)
                shot('interface-errors')
                click('#targets button')
                check("el('scope').textContent === 'Example.Weather' && "
                      "el('errorTotals').textContent === '2 of 3 flagged · 66.7%' && "
                      "el('errorCodes').innerText.includes('Code 5001') && el('errorCodes').innerText.includes('2 · 100.0%') && "
                      "!el('errorCodes').innerText.includes('5002')")
                shot('interface-weather')
                size(390, 844)
                check("document.documentElement.scrollWidth <= innerWidth && el('errorCodes').innerText.includes('100.0%')")
                shot('interface-errors-mobile')
            click('#reloadTraffic')
            check("!el('traffic').hidden")
            size(390, 844)
            for name in ('inventory', 'suppliers', 'humidity', 'interfaces', 'dispatch'):
                view(name)
                if name == 'interfaces':
                    check("!el('traffic').hidden && document.documentElement.scrollWidth <= innerWidth")
                    shot('interfaces-mobile')
            shot('mobile')
            change_day('2026-12-23')
            check("el('ready').textContent === '150'")
            click('[data-case=full]')
            check("el('ready').textContent === '189' && document.documentElement.scrollWidth <= innerWidth")
            change_day('2026-12-14')
            check(stock)
            size(1440, 960)
            cdp("Network.setBlockedURLs", urls=["*/packing/plan?*scenario=*"])
            choose('reportPlan','06')
            check(stock + " && el('status').textContent.includes('Preview failed')")
            check("el('reportPlan').value === '01' && !el('handoff').hidden && "
                  "el('handoffGuard').textContent.includes('SAMPLE STOCK') && !el('handoffPriority').textContent")
            cdp("Network.setBlockedURLs", urls=["*/packing/plan?*protect=*"])
            change_day('2026-12-23')
            check("el('ready').textContent === '150'")
            click('[data-case=full]')
            check("el('ready').textContent === '189' && !el('protection').hidden")
            click('#protectTitle')
            click('#keepFirst')
            check("el('ready').textContent === '150' && el('protection').hidden && !el('keepResult').textContent && "
                  "el('status').textContent.includes('Preview failed') && el('mode').textContent === 'Stock only'")
            cdp("Network.setBlockedURLs", urls=[])
            change_day('2026-12-10')
            click('#refresh')
            check("!el('day').disabled && el('day').validity.rangeUnderflow && "
                  "el('supplierLines').rows.length === 6 && el('mondayPriority').textContent.includes('440')")
            change_day('2026-12-23')
            check("el('ready').textContent === '150' && el('reportPlan').value === '07'")
            click('[data-case=full]')
            check("el('ready').textContent === '189' && !el('status').classList.contains('fail') && !el('status').textContent")
            click('#protectTitle')
            click('#keepFirst')
            check("el('ready').textContent === '188' && el('keepResult').innerText.includes('-$124.96')")
            cdp("Network.setBlockedURLs", urls=["*/packing/plan?*"])
            change_day('2026-12-20')
            check("el('status').textContent.includes('Could not calculate') && el('planArea').hidden && "
                  "el('handoff').hidden && el('reportSummary').hidden && "
                  "el('ready').textContent === '–' && !el('holds').textContent")
            cdp("Network.setBlockedURLs", urls=["*/packing/readings", "*/packing/alerts"])
            change_day('2026-12-14')
            check(stock)
            click('#refresh')
            check(stock + " && el('rhNote').textContent.includes('unavailable') && !el('pollTotals').textContent && "
                  "el('pollHistory').hidden && !el('pollRows').childElementCount && !el('pollDetails').textContent && "
                  "el('rh').textContent === '–' && el('rhSource').hidden && el('replay').hidden && "
                  "!el('weather').classList.contains('stale') && !el('peak').textContent && "
                  "el('alertNote').textContent.includes('unavailable') && !el('openIssues').textContent")
            # Exercise mixed source and poll states in the browser without writing observations to SCO.
            states = script("""
                const replay = {source:'Demo replay', time:'2026-12-11T12:00', rh:83};
                const live = {...replay, source:'Open-Meteo', rh:75};
                function show(weather, outcome, stale=false, feedStale=stale) {
                    const failed = Number(outcome === 'network');
                    const collector = {outcome, stale:feedStale, attempts:Number(!!outcome), failed,
                        successes:Number(outcome === 'success'), errors:{network:failed, provider:0, invalid:0, store:0}};
                    renderReadings({weather, replay:weather && replay, stale, collector, issues:[]});
                    return [el('rh').textContent, el('rhNote').textContent, !!el('rhSource').getClientRects().length,
                            el('weather').classList.contains('stale'), !el('replay').hidden];
                }
                return [show(null, 'network'), show(replay, null), show(replay, 'network'),
                        show(live, 'network', true), show(live, 'network'), show(live, 'success'),
                        show({...live, rh:74}, 'success', false, true), show({...live, rh:74}, 'success')];
            """)
            assert states == [
                ['–', 'No reading · Auto feed failed', False, False, False],
                ['83%', 'Demo replay', False, False, False],
                ['83%', 'Demo replay · Auto feed failed', False, False, False],
                ['75%', 'Stale reading · Auto feed failed', True, True, True],
                ['75%', 'Inspect receiving doors · Auto feed failed', True, False, True],
                ['75%', 'Inspect receiving doors', True, False, True],
                ['74%', 'Check auto feed', True, False, True],
                ['74%', 'Below 75% threshold', True, False, True],
            ], states
            view('humidity')
            size(390, 844)
            diagnostics = script("""
                const panel = el('pollHistory'), rows = el('pollRows'), log = el('pollLog');
                const details = el('pollDetails'), status = el('feedStatus');
                const old = {outcome:'success', attempts:15, successes:15, failed:0,
                             errors:{network:0, provider:0, invalid:0, store:0}};
                const at = n => new Date(Date.UTC(2026,11,16,0,n*15)).toISOString();
                const history = Array.from({length:15}, (_,n) => ({at:at(n), outcome:'success', tries:['ok']}));
                delete history[0].tries;
                history[1].tries = [];
                history.push({at:at(15), outcome:'store', tries:['ok']},
                             {at:at(16), outcome:'network', tries:['network','network']},
                             {at:at(17), outcome:'provider', tries:[429]});
                const failure = {...old, outcome:'provider', attempts:18, failed:3, failureStreak:3,
                    errors:{network:1, provider:1, invalid:0, store:1}, lastFailure:at(17), reason:'provider',
                    retryPolls:1, retrySuccesses:0, lastHttpStatus:429, lastHttpAt:at(17),
                    retryNotBefore:at(19), deferred:1, history};
                renderCollector(failure, true);
                const checks = {
                    paused: status.innerText.includes('paused until at least 2026-12-16 04:45:00 UTC') &&
                            status.classList.contains('warning') && details.innerText.includes('429') &&
                            el('pollTimes').innerText.includes('Consecutive failed polls · 3') &&
                            el('pollTimes').innerText.includes('skipped during provider waits · 1'),
                    collapsed: !panel.hidden && !panel.open
                };
                el('pollLabel').click();
                checks.ordered = rows.children.length === 18 && rows.firstChild.innerText.includes('HTTP 429') &&
                    rows.children[1].innerText.includes('Network → Network') &&
                    rows.children[2].innerText.includes('Failed · SCO processing') &&
                    rows.children[2].innerText.includes('Fetched');
                checks.missing = [16,17].every(n => rows.children[n].innerText.includes('No request details'));
                log.scrollTop = rows.children[5].offsetTop;
                const relativeTop = index => rows.children[index].getBoundingClientRect().top - log.getBoundingClientRect().top;
                const anchor = relativeTop(5);
                const first = rows.firstChild;
                renderCollector(failure, true);
                checks.unchanged = first === rows.firstChild && log.scrollTop > 0;
                renderCollector({...failure, outcome:'success', attempts:19, successes:16, failureStreak:0,
                    retryPolls:2, retrySuccesses:1, lastHttpStatus:503, lastHttpAt:at(19), retryNotBefore:null,
                    lastRecovery:{failedAt:at(15), recoveredAt:at(19), failures:3}, lastSuccess:at(19),
                    history:[...history, {at:at(19), outcome:'success', tries:[503,'ok']}]}, false);
                checks.restored = status.innerText === 'Automatic feed is current.' &&
                    !status.classList.contains('warning') && details.innerText.includes('1 of 2 retried polls') &&
                    details.innerText.includes('503 · Poll ended 2026-12-16 04:45:00 UTC') &&
                    details.innerText.includes('Last recovery after 3 failed polls') &&
                    details.innerText.includes('03:45:00 UTC → 2026-12-16 04:45:00 UTC') &&
                    !el('pollTimes').innerText.includes('Consecutive failed') &&
                    rows.firstChild.innerText.includes('HTTP 503 → Fetched') && rows.firstChild.innerText.includes('Success');
                checks.stable = panel.open && Math.abs(relativeTop(6) - anchor) <= 1 &&
                    document.documentElement.scrollWidth <= innerWidth && log.scrollWidth <= log.clientWidth;
                renderCollector(old, false);
                checks.legacy = panel.hidden && !rows.childElementCount && !details.textContent &&
                    el('pollChart').childElementCount === 5;
                return checks;
            """)
            assert all(diagnostics.values()), diagnostics
            size(1440, 960)
            view('dispatch')
            for pattern, available in [("*PackingOTDSUP0001", 5), ("*PackingOTD*", 0)]:
                cdp("Network.setBlockedURLs", urls=[pattern])
                click('#refresh')
                check("document.querySelectorAll('#supplierRows tr').length === 6 && "
                      f"document.querySelectorAll('#supplierRows meter').length === {available} && "
                      f"[...document.querySelectorAll('#supplierRows tr')].filter(r => r.cells[2].textContent === 'KPI unavailable').length === {6 - available} && "
                      "el('call').textContent.includes('ranking incomplete') && el('lot').textContent.includes('250 Each')")
                check(stock + " && !!document.querySelector('#issues .issue')")
                if not available:
                    check("el('trackRecord').innerText.includes('KPI unavailable')")
            cdp("Network.setBlockedURLs", urls=[])
            click('#refresh')
            check(stock + " && document.querySelectorAll('#supplierRows meter').length === 6 && "
                  "!!el('pollTotals').textContent && !!document.querySelector('#issues .issue') && "
                  "el('rhSource').hidden === !el('weather').textContent.includes('Open-Meteo')")
            print("Chrome verified dispatch, FEFO, supplier, issue, interface errors, rapid change, failure recovery and mobile views.")
            dashboard = script("return el('nativeLink').href")
            assert dashboard.startswith(BASE + "/csp/sc/_DeepSee.UserPortal.DashboardViewer.zen?")
            command(base + "/url", {"url":dashboard})
            wait_for("""
                function visibleText(win) {
                    let text = win.document.body?.innerText || '';
                    for (const frame of win.document.querySelectorAll('iframe,frame')) {
                        if (frame.contentDocument) text += ' ' + visibleText(frame.contentWindow);
                    }
                    return text;
                }
                const text = visibleText(window);
                return ['SUP-0001', 'SUP-0006', 'Demo replay', 'Ready', 'Waiting', 'Eligible', 'Short dated']
                       .every(s => text.includes(s));
            """, "return [document.title,document.body.innerText.slice(0,1000)]")
            if fixtures:
                wait_for("return document.body.innerText.includes('Open-Meteo') || "
                         "[...document.querySelectorAll('iframe,frame')].some(f => f.contentDocument?.body?.innerText.includes('Open-Meteo'))")
            shot('native')
            print("Native dashboard viewer rendered all four pivots.")
            command(base + "/url", {"url":BASE + "/packing/#interfaces"})
            check("!document.querySelector('[data-view=interfaces]').hidden && !el('traffic').hidden && "
                  "el('targets').rows.length > 0 && el('ready').innerText === '117'")
            print("The native widget destination also works as a direct link.")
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

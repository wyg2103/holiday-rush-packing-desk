"""HTTP client for the loopback-only SCO demo."""
import base64
import getpass
import json
import os
import urllib.error
import urllib.request

BASE = "http://127.0.0.1:" + str(int(os.environ.get("PACKING_PORT", "52773")))
_auth = None


def request(path, body=None, method=None):
    global _auth
    if _auth is None:
        password = os.environ.get("PACKING_PASSWORD") or getpass.getpass("SCO demo password: ")
        user = os.environ.get("PACKING_USER", "SuperUser")
        _auth = base64.b64encode(f"{user}:{password}".encode()).decode()
    req = urllib.request.Request(BASE + path, method=method,
                                 data=None if body is None else json.dumps(body).encode(),
                                 headers={"Authorization":"Basic " + _auth, "Content-Type":"application/json"})
    try:
        with urllib.request.urlopen(req, timeout=45) as reply:
            text = reply.read().decode()
    except urllib.error.HTTPError as err:
        # Only sanitized error fields are needed in a public CI log.
        if err.code >= 500:
            try:
                body = json.load(err)
                detail = body.get("errors") or [body]
                reason = detail[0].get("error") or body.get("summary") or body.get("Message")
                print("SCO request failed:", err.code, path, str(reason)[:1400])
            except (ValueError, AttributeError):
                pass
        raise
    return json.loads(text) if text.strip() else None

"""Ingest a reproducible fixture or a live Open-Meteo reading at the SCO warehouse."""
import argparse
from datetime import datetime
import json
import time
import urllib.error
import urllib.parse
from http.client import HTTPException
import urllib.request

from client import request


def fetch_current(warehouse):
    params = urllib.parse.urlencode(dict(latitude=warehouse["lat"], longitude=warehouse["lon"],
                                         current="relative_humidity_2m", timezone="GMT"))
    url = "https://api.open-meteo.com/v1/forecast?" + params
    with urllib.request.urlopen(url, timeout=20) as response:
        observation = json.load(response)
    if not isinstance(observation, dict):
        raise ValueError("Expected a weather object")
    observation["source"] = "Open-Meteo"
    return observation


def automatic_input(warehouse):
    """Return a bounded message or a stable failure category to the SCO service."""
    for attempt in range(2):
        try:
            body = json.dumps(fetch_current(warehouse), allow_nan=False)
            return body if len(body) <= 8192 else "invalid"
        except urllib.error.HTTPError as exc:
            exc.close()
            return "provider"
        except (OSError, HTTPException):
            if attempt:
                return "network"
            # DNS can still be coming up after the first container restart.
            time.sleep(2)
        except (ValueError, TypeError, RecursionError):
            return "invalid"


def ingest(replay):
    warehouse = request("/packing/warehouse")
    if replay:
        observation = {"source":"Demo replay", "latitude":warehouse["lat"], "longitude":warehouse["lon"],
                       "utc_offset_seconds":0, "current_units":{"relative_humidity_2m":"%"},
                       "current":{"time":"2026-12-11T12:00", "relative_humidity_2m":83}}
    else:
        observation = fetch_current(warehouse)
    saved = request("/packing/weather", observation)
    current = observation["current"]
    time = current["time"]
    rh = current["relative_humidity_2m"]
    source = observation["source"]
    expected_issue = None
    if rh >= 75:
        prefix = "PACK-RH-" + ("DEMO-" if replay else "LIVE-")
        expected_issue = saved.get("issue") if isinstance(saved, dict) else None
        try:
            if not isinstance(expected_issue, str) or not expected_issue.startswith(prefix):
                raise ValueError
            first = datetime.strptime(expected_issue[len(prefix):], "%Y%m%d%H%M")
            elapsed = (datetime.fromisoformat(time) - first).total_seconds()
            if first.strftime("%Y%m%d%H%M") != expected_issue[len(prefix):] or elapsed < 0 or elapsed % 900:
                raise ValueError
        except ValueError:
            raise RuntimeError("Invalid episode in SCO weather receipt") from None
    expected = dict(time=time, rh=rh, source=source, issue=expected_issue)
    if (not isinstance(saved, dict) or type(saved.get("rh")) not in (int, float)
            or any(key not in saved or saved[key] != value for key, value in expected.items())):
        raise RuntimeError("SCO receipt does not match the submitted weather observation")
    if expected_issue:
        issue = request("/api/SC/scdata/v1/issues/" + expected_issue)
        if not isinstance(issue, dict) or issue.get("impactedObjectId") != warehouse["id"] or not issue.get("status"):
            raise RuntimeError("Could not verify the native humidity issue for this warehouse")
    return saved


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--replay", action="store_true")
    print(json.dumps(ingest(parser.parse_args().replay), indent=2))

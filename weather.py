"""Ingest a reproducible fixture or a live Open-Meteo reading at the SCO warehouse."""
import argparse
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
import json
import math
import random
import time
import urllib.error
import urllib.parse
from http.client import HTTPException
import urllib.request

from client import request

TRANSIENT_HTTP = {408, 429, 500, 502, 503, 504}
REQUEST_TIMEOUT = 20
POLL_BUDGET = 85


def fetch_current(warehouse):
    params = urllib.parse.urlencode(dict(latitude=warehouse["lat"], longitude=warehouse["lon"],
                                         current="relative_humidity_2m", timezone="GMT"))
    url = "https://api.open-meteo.com/v1/forecast?" + params
    with urllib.request.urlopen(url, timeout=REQUEST_TIMEOUT) as response:
        observation = json.load(response)
    if not isinstance(observation, dict):
        raise ValueError("Expected a weather object")
    observation["source"] = "Open-Meteo"
    return observation


def retry_at(header, now):
    """Convert either Retry-After format to UTC without retaining raw headers."""
    value = (header or "").strip()
    if not value:
        return None
    try:
        if value.isascii() and value.isdigit():
            return now + timedelta(seconds=int(value))
        stamp = parsedate_to_datetime(value)
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone.utc)
        return stamp.astimezone(timezone.utc)
    except (TypeError, ValueError, OverflowError):
        return None


def automatic_input(warehouse, trace=None):
    """Fetch one observation. Only the scheduled worker retries, never the write."""
    if trace is None:
        trace = {}
    tries = trace["tries"] = []
    deadline = time.monotonic() + POLL_BUDGET
    for attempt in range(3):
        try:
            body = json.dumps(fetch_current(warehouse), allow_nan=False)
            if len(body) > 8192:
                tries.append("invalid")
                return "invalid"
            tries.append("ok")
            return body
        except urllib.error.HTTPError as exc:
            with exc:
                status = exc.code
                tries.append(status)
                if status not in TRANSIENT_HTTP:
                    return "provider"
                now = datetime.now(timezone.utc)
                resume = retry_at((exc.headers or {}).get("Retry-After"), now)
            delay = (5 if status == 429 else 2) * 3**attempt + random.uniform(0, 1)
            if resume and resume > now:
                delay = max(delay, math.ceil((resume - now).total_seconds()))
            if attempt == 2 or time.monotonic() + delay + REQUEST_TIMEOUT > deadline:
                if resume and resume > now:
                    trace["retryNotBefore"] = resume.isoformat()
                return "provider"
        except (OSError, HTTPException):
            tries.append("network")
            if attempt or time.monotonic() + 2 + REQUEST_TIMEOUT > deadline:
                return "network"
            delay = 2
        except (ValueError, TypeError, RecursionError):
            tries.append("invalid")
            return "invalid"
        time.sleep(delay)


def scheduled_input(warehouse, not_before):
    """Keep a long provider cooldown across service calls and restarts."""
    trace = {}
    if not_before and datetime.now(timezone.utc) < datetime.fromisoformat(not_before):
        return {"body": "deferred", "trace": trace}
    return {"body": automatic_input(warehouse, trace), "trace": trace}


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

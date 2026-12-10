"""Ingest a reproducible fixture or a live Open-Meteo reading at the SCO warehouse."""
import argparse
import json
import urllib.parse
import urllib.request

from client import request


def ingest(replay):
    warehouse = request("/packing/brief")["warehouse"]
    if replay:
        observation = {"source":"Demo replay", "latitude":warehouse["lat"], "longitude":warehouse["lon"],
                       "utc_offset_seconds":0, "current_units":{"relative_humidity_2m":"%"},
                       "current":{"time":"2026-12-11T12:00", "relative_humidity_2m":83}}
    else:
        params = urllib.parse.urlencode(dict(latitude=warehouse["lat"], longitude=warehouse["lon"],
                                             current="relative_humidity_2m", timezone="GMT"))
        url = "https://api.open-meteo.com/v1/forecast?" + params
        with urllib.request.urlopen(url, timeout=20) as response:
            observation = json.load(response)
        observation["source"] = "Open-Meteo"
    return request("/packing/weather", observation)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--replay", action="store_true")
    print(json.dumps(ingest(parser.parse_args().replay), indent=2))

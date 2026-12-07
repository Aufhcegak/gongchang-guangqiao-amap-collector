"""24/7 Cloud Amap collector (Beijing Time CST, 1-light verified anchors).

Supports internal multi-round loop (--rounds N --interval S) so an hourly
GitHub Actions cron job captures continuous 3-minute samples reliably.
Reads AMAP_KEY strictly from environment variable AMAP_KEY (GitHub Secret).
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA_DIR = HERE / "data"
CST = timezone(timedelta(hours=8))


def amap_get(url: str, params: dict, key: str) -> dict:
    q = dict(params)
    q["key"] = key
    qs = urllib.parse.urlencode(q)
    last_err = None
    for attempt in range(4):
        try:
            time.sleep(0.65)
            with urllib.request.urlopen(f"{url}?{qs}", timeout=15) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            if str(data.get("status")) == "1":
                return data
            if str(data.get("infocode")) == "10021" and attempt < 3:
                time.sleep(1.5)
                continue
            last_err = f"Amap API error {url}: {data}"
        except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
            last_err = f"Network/JSON error {url}: {exc}"
            time.sleep(2.0)
    raise RuntimeError(last_err or f"Failed {url}")


def append_rows(csv_path: Path, fieldnames: list[str], rows: list[dict]) -> None:
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    write_header = not csv_path.is_file() or csv_path.stat().st_size == 0
    with csv_path.open("a", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        if write_header:
            w.writeheader()
        w.writerows(rows)


def collect_once(key: str, anchors_doc: dict) -> None:
    directed_pairs = anchors_doc["directed_pairs"]
    center_loc = anchors_doc["center"]["location"]
    now_str = datetime.now(CST).strftime("%Y-%m-%d %H:%M:%S")

    # 1. 4-direction 1-light driving travel time & TMC breakdown
    travel_rows = []
    for label, pts in directed_pairs.items():
        drv = amap_get(
            "https://restapi.amap.com/v5/direction/driving",
            {
                "origin": pts["origin"],
                "destination": pts["destination"],
                "show_fields": "cost,tmcs",
            },
            key,
        )
        p0 = (drv.get("route", {}).get("paths") or [{}])[0]
        dist_m = int(p0.get("distance", 0))
        dur_s = int(p0.get("cost", {}).get("duration", 0))
        lights = int(p0.get("cost", {}).get("traffic_lights", 0))
        spd_kmh = round(3.6 * dist_m / dur_s, 2) if dur_s > 0 else 0.0

        tmc_totals = {"畅通": 0, "缓行": 0, "拥堵": 0, "严重拥堵": 0, "未知": 0}
        for step in p0.get("steps", []):
            for tmc in step.get("tmcs", []):
                st = tmc.get("tmc_status", "未知")
                d = int(float(tmc.get("tmc_distance", 0) or 0))
                if st in tmc_totals:
                    tmc_totals[st] += d
                else:
                    tmc_totals["未知"] += d

        travel_rows.append({
            "timestamp_cst": now_str,
            "direction": label,
            "distance_m": dist_m,
            "duration_s": dur_s,
            "equiv_speed_kmh": spd_kmh,
            "traffic_lights": lights,
            "tmc_expedite_m": tmc_totals["畅通"],
            "tmc_slow_m": tmc_totals["缓行"],
            "tmc_congested_m": tmc_totals["拥堵"],
            "tmc_blocked_m": tmc_totals["严重拥堵"],
            "tmc_unknown_m": tmc_totals["未知"],
        })

    append_rows(
        DATA_DIR / "amap_directional_travel.csv",
        [
            "timestamp_cst", "direction", "distance_m", "duration_s", "equiv_speed_kmh",
            "traffic_lights", "tmc_expedite_m", "tmc_slow_m", "tmc_congested_m",
            "tmc_blocked_m", "tmc_unknown_m",
        ],
        travel_rows,
    )

    # 2. Circle traffic status
    ts = amap_get(
        "https://restapi.amap.com/v3/traffic/status/circle",
        {"location": center_loc, "radius": "600", "extensions": "all"},
        key,
    )
    ti = ts.get("trafficinfo", {})
    ev = ti.get("evaluation", {})
    status_rows = []
    for rd in ti.get("roads", []):
        status_rows.append({
            "timestamp_cst": now_str,
            "road_name": rd.get("name", ""),
            "direction": rd.get("direction", ""),
            "road_status": rd.get("status", ""),
            "speed_kmh": rd.get("speed", ""),
            "angle": rd.get("angle", ""),
            "area_expedite_pct": ev.get("expedite", ""),
            "area_congested_pct": ev.get("congested", ""),
            "area_blocked_pct": ev.get("blocked", ""),
            "area_desc": ev.get("description", ""),
        })

    append_rows(
        DATA_DIR / "amap_traffic_status.csv",
        [
            "timestamp_cst", "road_name", "direction", "road_status", "speed_kmh", "angle",
            "area_expedite_pct", "area_congested_pct", "area_blocked_pct", "area_desc",
        ],
        status_rows,
    )
    print(f"[{now_str} CST] Appended {len(travel_rows)} travel + {len(status_rows)} status rows.", flush=True)


def git_flush(label: str) -> None:
    try:
        subprocess.run(["git", "add", "data/*.csv"], cwd=str(HERE), check=False)
        diff = subprocess.run(["git", "diff", "--cached", "--quiet"], cwd=str(HERE))
        if diff.returncode == 0:
            return
        subprocess.run(
            ["git", "commit", "-m", f"chore: append amap 1-light checkpoint ({label})"],
            cwd=str(HERE),
            check=True,
        )
        for _ in range(3):
            res = subprocess.run(["git", "push"], cwd=str(HERE))
            if res.returncode == 0:
                print(f"[git_flush] Pushed checkpoint ({label})", flush=True)
                return
            subprocess.run(["git", "pull", "--rebase", "origin", "main"], cwd=str(HERE), check=False)
        print(f"[git_flush] Warning: push failed after retries ({label})", flush=True)
    except Exception as exc:
        print(f"[git_flush] Warning: {exc}", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--rounds", type=int, default=1)
    parser.add_argument("--interval", type=int, default=180)
    parser.add_argument("--git-flush-every", type=int, default=0)
    args = parser.parse_args()

    key = os.environ.get("AMAP_KEY", "").strip()
    if not key:
        raise RuntimeError("AMAP_KEY environment variable is required")
    anchors_doc = json.loads((HERE / "amap_anchors.json").read_text(encoding="utf-8"))

    successes = 0
    for idx in range(args.rounds):
        t0 = time.monotonic()
        try:
            collect_once(key, anchors_doc)
            successes += 1
        except Exception as exc:
            print(f"[round {idx + 1}/{args.rounds}] transient error: {exc}", flush=True)
        if args.git_flush_every > 0 and (idx + 1) % args.git_flush_every == 0:
            git_flush(f"round {idx + 1}/{args.rounds}")
        if idx + 1 < args.rounds:
            elapsed = time.monotonic() - t0
            sleep_s = max(1.0, args.interval - elapsed)
            time.sleep(sleep_s)

    if args.git_flush_every > 0:
        git_flush("final")

    if successes == 0:
        raise RuntimeError("All collection rounds failed in this batch")


if __name__ == "__main__":
    main()

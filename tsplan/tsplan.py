#!/usr/bin/env python3
"""Print the night's plan from the Target Scheduler plugin for N.I.N.A.

Target Scheduler (5.9.0.0 or later) has a read-only HTTP API with a plan preview, the
same one the plugin's Plan Preview tab shows. This script asks for it and prints one
line per target block:

  start  end    hours  target             exposures
  18:33  18:43   0.17  Veil Panel 4       O 1x600s
  18:53  19:45   0.86  Veil Panel 4       O 4x600s, R 4x60s, G 4x60s, B 4x60s

followed by the total per target and filter.

Setup, once, on the PC that runs N.I.N.A.:
  1. Target Scheduler > Profile Preferences > Enable API (default port 8188).
  2. Allow inbound TCP on that port from the PC you run this on. The API has no
     password, so keep it to a private network.
N.I.N.A. must be running when you ask.

The preview is the plugin's own estimate. It assumes slews, autofocus, meridian flips
and filter changes take no time and that every sub is kept, so it runs ahead of a
real night.

Examples:
  python tsplan.py --host rig-pc
  python tsplan.py --host rig-pc --start 2026-11-26T13:00
  python tsplan.py --host rig-pc --json > plan.json

Times are printed as the API gives them: local time on the N.I.N.A. PC.
"""
import argparse, json, sys, urllib.error, urllib.parse, urllib.request


def get(base, path, timeout):
    with urllib.request.urlopen(base + path, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8-sig"))


def pick_profile(profiles, want=None):
    """Profile id by id or name; else the active profile; else the only one."""
    if want:
        for p in profiles:
            if want.lower() in (str(p["Id"]).lower(), str(p["Name"]).lower()):
                return p["Id"]
        raise SystemExit(f"no profile '{want}'. Found: " + ", ".join(p["Name"] for p in profiles))
    active = [p for p in profiles if p.get("Active")]
    if active:
        return active[0]["Id"]
    if len(profiles) == 1:
        return profiles[0]["Id"]
    raise SystemExit("no active profile; pass --profile. Found: " + ", ".join(p["Name"] for p in profiles))


def totals(exposure_plan):
    """[(filter, exposure seconds, count)] summed over a block, in first-seen order."""
    out = {}
    for e in exposure_plan:
        key = (e["FilterName"], float(e["Exposure"]))
        out[key] = out.get(key, 0) + int(e["Count"])
    return [(f, x, n) for (f, x), n in out.items()]


def hhmm(t):
    return t[11:16]


def hours(start, end):
    """Hours between two ISO times from the API (same UTC offset, fractions ignored)."""
    from datetime import datetime
    a, b = (datetime.fromisoformat(t[:19]) for t in (start, end))
    return (b - a).total_seconds() / 3600


def fmt(tot):
    return ", ".join(f"{f} {n}x{x:g}s" for f, x, n in tot)


def report(blocks):
    lines = []
    if not blocks:
        return ["no plan: Target Scheduler found nothing to image"]
    width = max([len(b["Name"]) for b in blocks if not b["WaitPeriod"]] + [6])
    lines.append(f"{blocks[0]['StartTime'][:10]}")
    lines.append(f"start  end    hours  {'target':<{width}}  exposures")
    per_target = {}
    for b in blocks:
        h = hours(b["StartTime"], b["EndTime"])
        if b["WaitPeriod"]:
            lines.append(f"{hhmm(b['StartTime'])}  {hhmm(b['EndTime'])}  {h:5.2f}  {'(wait)':<{width}}")
            continue
        tot = totals(b["ExposurePlan"])
        lines.append(f"{hhmm(b['StartTime'])}  {hhmm(b['EndTime'])}  {h:5.2f}  {b['Name']:<{width}}  {fmt(tot)}")
        t = per_target.setdefault(b["Name"], {})
        for f, x, n in tot:
            t[(f, x)] = t.get((f, x), 0) + n
    lines.append("")
    lines.append(f"{'target':<{width}}  hours  exposures")
    for name, t in per_target.items():
        secs = sum(x * n for (f, x), n in t.items())
        lines.append(f"{name:<{width}}  {secs / 3600:5.2f}  {fmt([(f, x, n) for (f, x), n in t.items()])}")
    return lines


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--host", default="localhost", help="PC that runs N.I.N.A. (default localhost)")
    ap.add_argument("--port", type=int, default=8188, help="Target Scheduler API port (default 8188)")
    ap.add_argument("--profile", help="N.I.N.A. profile name or id (default: the active profile)")
    ap.add_argument("--start", help="plan from this local time on the N.I.N.A. PC, e.g. 2026-11-26T13:00 "
                                    "(default: 13:00 today)")
    ap.add_argument("--json", action="store_true", help="print the API's JSON instead of the table")
    ap.add_argument("--timeout", type=float, default=60, help="seconds to wait for an answer (default 60)")
    a = ap.parse_args(argv)

    base = f"http://{a.host}:{a.port}/ts/v0"
    try:
        pid = pick_profile(get(base, "/profiles", a.timeout), a.profile)
        q = "?startTime=" + urllib.parse.quote(a.start) if a.start else ""
        blocks = get(base, f"/profiles/{pid}/preview{q}", a.timeout)
    except (urllib.error.URLError, OSError) as e:
        raise SystemExit(f"can't reach the Target Scheduler API at {base}: {e}\n"
                         "Check that N.I.N.A. is running, the API is enabled in Target Scheduler's "
                         "Profile Preferences, and the port is open.")
    if a.json:
        print(json.dumps(blocks, indent=2))
    else:
        print("\n".join(report(blocks)))
    return 0


if __name__ == "__main__":
    sys.exit(main())

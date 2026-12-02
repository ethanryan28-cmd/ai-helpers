#!/usr/bin/env python3
"""usage_summary.py - one-glance helper usage from usage.log (for the 8am digest). Stdlib only.

    python usage_summary.py [--hours 24]
Prints calls / tokens / avg latency per provider+model, total cost (must be 0), and failures per role.
"""
import argparse, collections, json, os
from datetime import datetime, timedelta, timezone

LOG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "usage.log")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--hours", type=float, default=24)
    a = ap.parse_args()
    since = datetime.now(timezone.utc) - timedelta(hours=a.hours)
    rows = []
    try:
        for line in open(LOG, encoding="utf-8"):
            try:
                r = json.loads(line)
                if datetime.fromisoformat(r["ts"]) >= since:
                    rows.append(r)
            except Exception:
                continue
    except OSError:
        print("HELPER USAGE: no usage.log")
        return
    by = collections.defaultdict(lambda: [0, 0, 0.0])
    cost = 0.0
    for r in rows:
        k = f'{r["provider"]}/{r["model"]}'
        by[k][0] += 1
        by[k][1] += int(r.get("total_tokens") or 0)
        by[k][2] += float(r.get("latency_s") or 0)
        cost += float(r.get("cost") or 0)
    print(f"HELPER USAGE (last {a.hours:g}h): {len(rows)} calls, cost ${cost:.2f}" + ("" if cost == 0 else "  <-- FAIL, must be 0"))
    for k, (n, t, lat) in sorted(by.items(), key=lambda x: -x[1][0]):
        print(f"  {k}: {n} calls, {t} tokens, avg {lat / n:.1f}s")


if __name__ == "__main__":
    main()

"""Show when the slow requests of a load test happened.

Usage:  python loadtest/analyse_loadtest.py loadtest/results/loadtest_200rps.csv [threshold_ms]

Assumes the load test defaults: first kill at 10 s, a kill every 20 s, provider down for 8 s (+2 s settle).
"""
import csv, sys

path = sys.argv[1]
threshold = float(sys.argv[2]) if len(sys.argv) > 2 else 1000.0   # ms
first_kill, every, down, settle = 10, 20, 8, 2

with open(path) as f:
    rows = [(float(r["t_seconds"]), float(r["latency_ms"])) for r in csv.DictReader(f)]
windows = [(first_kill + k * every, first_kill + k * every + down + settle) for k in range(10)]
in_outage = lambda t: any(a <= t <= b for a, b in windows)
slow = sorted((t, ms) for t, ms in rows if ms > threshold)
print(f"{len(rows)} requests, {len(slow)} slower than {threshold:.0f} ms")
print(f"  during outage windows: {sum(1 for t, _ in slow if in_outage(t))}")
print(f"  during steady running: {sum(1 for t, _ in slow if not in_outage(t))}")
ranges = []
for t, ms in slow:
    s = int(t)
    if ranges and s - ranges[-1][1] <= 1:
        ranges[-1][1], ranges[-1][2], ranges[-1][3] = s, ranges[-1][2] + 1, max(ranges[-1][3], ms)
    else:
        ranges.append([s, s, 1, ms])
for a, b, n, mx in ranges:
    print(f"  seconds {a}-{b}: {n} slow requests, max {mx:.0f} ms")
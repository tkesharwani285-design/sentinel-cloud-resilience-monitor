"""End-to-end failover test against the running stack (real Nginx, providers and Redis).

Run from the project root after `docker compose up -d`:  python tests/e2e_failover.py
It kills provider A and stops Redis for a few seconds, then restores both.
"""
import json, subprocess, sys, time, urllib.request

BASE = "http://localhost:8080"


def call(path, method="GET"):
    req = urllib.request.Request(BASE + path, method=method)
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, r.headers.get("X-Provider"), r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("X-Provider"), e.read()
    except OSError:
        return 0, None, b""


def status():
    code, _, body = call("/api/status")
    return json.loads(body) if code == 200 else None


def wait_for(what, ok, seconds=30):
    end = time.time() + seconds
    while time.time() < end:
        if ok():
            print("PASS", what)
            return
        time.sleep(0.5)
    sys.exit("FAIL " + what)


def work(provider, what, n=20):
    seen = [call("/work")[:2] for _ in range(n)]
    good = sum(1 for s in seen if s == (200, provider))
    if good != n:
        sys.exit(f"FAIL {what}: {good}/{n} were 200 from {provider}, got {sorted(set(seen), key=str)}")
    print(f"PASS {what}: {n}/{n} were 200 from {provider}")


def active(p):
    s = status()
    return bool(s) and s["active"] == p and "stale_seconds" not in s


def healthy():
    s = status()
    return bool(s) and s["providers"]["a"]["up"] and s["providers"]["b"]["up"] and s["active"] == "a"


def compose(*args):
    subprocess.run(["docker", "compose", *args], check=True)


wait_for("stack is up and both providers are healthy", healthy, 90)
if status()["mode"] != "sim":
    sys.exit("FAIL switch the dashboard to Simulation mode first")
try:
    work("a", "before the kill")
    call("/api/kill/a", "POST")
    time.sleep(1)                      # providers poll the kill flag every 0.2 s
    work("b", "right after the kill")
    wait_for("Sentinel routes to B", lambda: active("b"))

    compose("stop", "redis")
    try:
        work("b", "Redis stopped, A still killed")
        s = status()
        if not s or "stale_seconds" not in s:
            sys.exit("FAIL status API should return the last known state while Redis is down")
        print("PASS status API returns the last known state while Redis is down")
    finally:
        compose("start", "redis")
    wait_for("status is live again after Redis returns", lambda: active("b"))

    call("/api/revive/a", "POST")
    wait_for("Sentinel fails back to A", lambda: active("a"))
    work("a", "after the restart")
    print("\nEnd-to-end failover test passed")
finally:
    call("/api/revive/a", "POST")

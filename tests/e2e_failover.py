"""End-to-end failover test against the running stack (real Nginx, providers and Redis).

Run from the project root after `docker compose up -d`:  python tests/e2e_failover.py
It kills provider A and stops Redis for a few seconds, then restores both.
"""
import json, subprocess, sys, time, urllib.parse, urllib.request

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


def get_json(url):
    try:
        with urllib.request.urlopen(url, timeout=5) as r:
            return json.loads(r.read())
    except (OSError, ValueError):
        return None


def prom_value(query):
    d = get_json("http://localhost:9090/api/v1/query?query=" + urllib.parse.quote(query))
    result = d["data"]["result"] if d else []
    return result[0]["value"][1] if result else None


def share():
    s = status()
    return s["breaker"]["share_a"] if s and "stale_seconds" not in s else None


def replica(*args):
    cmd = ["docker", "compose", "exec", "-T", "redis_replica", "redis-cli", *args]
    return subprocess.run(cmd, capture_output=True, text=True).stdout.strip()


def compose(*args):
    subprocess.run(["docker", "compose", *args], check=True)


wait_for("stack is up and both providers are healthy", healthy, 90)
wait_for("breaker is closed", lambda: share() == 100)
if status()["mode"] != "sim":
    sys.exit("FAIL switch the dashboard to Simulation mode first")
wait_for("Prometheus is scraping Sentinel", lambda: prom_value('sentinel_provider_up{provider="a"}') == "1", 90)
wait_for("Grafana has the dashboard", lambda: get_json("http://localhost:3000/api/dashboards/uid/sentinel") is not None, 90)
try:
    work("a", "before the kill")
    call("/api/kill/a", "POST")
    time.sleep(1)                      # providers poll the kill flag every 0.2 s
    work("b", "right after the kill")
    wait_for("Sentinel routes to B", lambda: active("b"))
    wait_for("breaker is open", lambda: share() == 0)
    wait_for("Prometheus shows A down", lambda: prom_value('sentinel_provider_up{provider="a"}') == "0")

    wait_for("replica has the kill flag", lambda: replica("get", "a:killed") == "1")
    compose("stop", "redis")
    try:
        if replica("get", "a:killed") != "1":
            sys.exit("FAIL replica lost the data when the primary stopped")
        print("PASS replica still has the data with the primary stopped")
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
    wait_for("breaker lets part of the traffic back to A", lambda: share() in (10, 50))
    wait_for("breaker is closed again", lambda: share() == 100)
    time.sleep(2)                      # let Sentinel write the new share
    work("a", "after the restart")
    print("\nEnd-to-end failover test passed")
finally:
    call("/api/revive/a", "POST")

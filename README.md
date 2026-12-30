# Sentinel: Cloud Resilience Monitor

![CI](https://github.com/tkesharwani285-design/sentinel-cloud-resilience-monitor/actions/workflows/ci.yml/badge.svg)

A multi-cloud failover monitor. It health-checks two cloud providers every second, automatically reroutes traffic when one fails, and shows uptime, latency, failover events and state-sync status on a live dashboard. A kill switch lets you cause an outage on demand and watch the system recover.

![Sentinel dashboard](docs/dashboard.png)

_Dashboard after 20 scripted kill-switch tests. The red history bars and Nimbus's lower uptime are the simulated outages._

## Features

- **Two modes:** Simulation (two mock cloud providers you can kill) and Live (real HTTPS probes to AWS and Google Cloud endpoints)
- **Automatic failover and failback** through Nginx, with a timestamped failover log
- **Kill switch, restart button and latency-spike injection** to test outages on either provider
- **Live-mode latency breakdown:** DNS, TCP, TLS and time to first byte
- **History charts:** 1h / 24h / 7d uptime bars and a latency graph, saved across restarts
- **Measured failover, detection (MTTD) and recovery (restart to healthy) times** from kill-switch tests
- **Discord alerts** for failed checks, failovers and recoveries (optional)
- **Per-request tracing:** every test request through Nginx is classified (primary, rescued by an Nginx retry, backup, failed) and flagged if it overlapped a routing switch
- **CSV export** of the event log, 24h history and request trace
- **Redis-outage resilience:** providers keep serving traffic and keep the last known kill flag when Redis is down
- **Recreated containers are picked up automatically:** Nginx re-resolves provider names every 2 s
- **Load test script** that kills the primary provider under steady traffic ([results](#load-testing))
- **Automated tests** and GitHub Actions CI, including an end-to-end failover test on the real stack
- **Prometheus and Grafana monitoring**, and a Redis replica (a copy only)
- **State-sync panel** showing a provider catching up after recovery (simulated, see below)

## Architecture

```mermaid
flowchart LR
  U[Users] --> N[Nginx gateway]
  N -->|primary| A[Provider A]
  N -->|backup| B[Provider B]
  S[Sentinel service] -->|health checks| A
  S -->|health checks| B
  S <--> R[(Redis)]
  A -.->|poll flags| R
  B -.->|poll flags| R
  D[React dashboard] -->|/api| S
```

| Service                    | Technology               | Role                                                                                                                                                                                                           |
| -------------------------- | ------------------------ | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `provider_a`, `provider_b` | Python (Flask, gunicorn) | Mock cloud providers (about 35 ms and 70 ms base latency)                                                                                                                                                      |
| `gateway`                  | Nginx                    | Load balancer: sends traffic to A and retries on B when A errors, times out or is killed. Provider names are re-resolved every 2 s, so recreated containers are found automatically. Also serves the dashboard |
| `sentinel`                 | Python (Flask)           | Health checks every second, failover tracking, history, alerts, control API                                                                                                                                    |
| `redis`                    | Redis 7                  | Kill flags, counters, history and event log (saved to a Docker volume)                                                                                                                                         |
| Dashboard                  | React                    | Live view and control buttons                                                                                                                                                                                  |

The Compose stack also runs `redis_replica` (a live copy of the Redis data), `prometheus` and `grafana` (see [Monitoring](#monitoring)).

## Run it

Requires [Docker Desktop](https://www.docker.com/products/docker-desktop/).

```
docker compose up --build
```

Then open http://localhost:8080

Stop with `Ctrl + C`, then `docker compose down` (history is kept in the `redisdata` volume).

### Optional: Discord alerts

1. In Discord, create a webhook for a channel (Edit Channel, Integrations, Webhooks).
2. Copy `.env.example` to `.env` and set `DISCORD_WEBHOOK_URL=<your webhook URL>`.
3. Restart Sentinel: `docker compose up -d --force-recreate sentinel`

`.env` is in `.gitignore`. Never commit a webhook URL.

### Optional: change the Live-mode targets

Live mode probes `https://dynamodb.ap-south-1.amazonaws.com/ping` and `https://storage.googleapis.com/` by default. To change them, add `LIVE_URL_A` and `LIVE_URL_B` under `sentinel:` `environment:` in `docker-compose.yml`. Any HTTPS URL works, and any response below HTTP 500 counts as reachable.

## Try it

1. Click **Kill Nimbus**. Within about a second the health check fails, traffic moves to Stratus, and the failover log fills in.
2. Click **Restart**. Nimbus recovers, traffic fails back, and the state-sync panel shows it catching up.
3. Switch to **Live data** to see real latency measured against public cloud endpoints. In Live mode the kill button simulates a blocked route, since you cannot switch off AWS.
4. Click **Reset metrics** to clear the history and counters. This also restarts any killed provider.

Useful terminal commands:

| Command                                        | What it does                                                  |
| ---------------------------------------------- | ------------------------------------------------------------- |
| `docker compose ps`                            | Lists the containers                                          |
| `docker compose logs sentinel --tail 15`       | Last 15 Sentinel log lines                                    |
| `curl.exe http://localhost:8080/work`          | Sends one request through Nginx (prints the serving provider) |
| `curl.exe -i http://localhost:8080/api/status` | Reads Sentinel's status API                                   |
| `docker compose stop redis` / `start redis`    | Simulates a Redis outage                                      |

## How it works

When you press **Kill**:

1. The dashboard calls the Sentinel API, which sets a kill flag for that provider in Redis and records the time.
2. Each provider refreshes its flags from Redis in a background thread every 0.2 s. A killed provider starts returning HTTP 503.
3. Until the circuit breaker trips, Nginx tries Provider A first and retries on Provider B if A errors, times out or returns 503, so users usually still get answers.
4. Sentinel's next health check fails. It marks the provider down, switches the active provider, logs the failover and sends a Discord alert if configured.
5. After **Restart**, the next check succeeds, traffic fails back, and the provider catches up on writes.

## Measured results

Simulation mode, scripted kill-switch tests (kill the primary, wait 6 s, restart it, wait 10 s), 20 runs after resetting metrics. The Redis-outage test has since been re-run twice on gunicorn (Redis stopped, Provider A killed): 10 of 10 requests returned 200 from Provider B in 0.09 to 0.26 s. The runs below and the request trace were done while the providers still used the Flask development server, as were the other resilience tests:

| Metric                                   | Average over 20 runs                                                |
| ---------------------------------------- | ------------------------------------------------------------------- |
| Failover time (Kill to traffic rerouted) | **0.6 s**                                                           |
| Failure-detection time (MTTD)            | **0.6 s**                                                           |
| Recovery time (Restart to healthy)       | **0.8 s**                                                           |
| Request success rate                     | **100%** (882 test requests across 40 failover and failback events) |

- **What "failover time" means:** the time from pressing Kill to Sentinel switching its routing decision. It is not user-visible downtime, because Nginx retries failed requests on the backup immediately.
- **Recovery time** starts when Restart is pressed and ends when the provider passes its next health check.
- Health checks run once per second and providers refresh the kill flag every 0.2 s, so timings have about 1 s resolution and vary by a few tenths of a second between runs. Earlier runs gave 0.6 s over 28 tests (before the Redis-outage fix) and 0.9 s over 17 tests (after it).
- The success-rate traffic comes from Sentinel itself (a few requests per second), so it is a functional check, not a load test.

## Request tracing

In Simulation mode Sentinel sends about 3 test requests per second through Nginx on its own thread, independent of the health-check loop, so requests land at random moments relative to health checks. Each one is recorded and classified:

| Class                  | Meaning                                                                                            |
| ---------------------- | -------------------------------------------------------------------------------------------------- |
| Served by primary      | Answered by Provider A                                                                             |
| Rescued by Nginx retry | Hit a killed primary; Nginx retried it on the backup before Sentinel switched its routing decision |
| Served by backup       | Answered by Provider B after Sentinel switched                                                     |
| Failed                 | No successful answer                                                                               |

A switchover epoch counter goes up at every Sentinel failover or failback. It is read at the start and end of each request, and requests where it changed are flagged as having overlapped a routing switch. The epoch tracks Sentinel's routing decision; Nginx does the actual routing.

![Request trace](docs/trace_panel.png)

Snapshot after 10 scripted kill/restart cycles (20 routing changes):

| Result                               | Requests                |
| ------------------------------------ | ----------------------- |
| Served by primary                    | 514                     |
| Rescued by an Nginx retry            | 13 (about 1.3 per kill) |
| Served by backup                     | 147                     |
| Failed                               | **0**                   |
| Overlapped a Sentinel routing switch | 1 (it succeeded)        |

- Rescued requests averaged 75 ms (max 97 ms), close to the 79 ms of requests served by the backup, so the retry adds little on top of the backup's own latency. Primary requests averaged 41 ms.
- A provider checks its kill flag when a request starts, so a request already being processed when Kill is pressed completes normally. The requests that matter are the ones that start after the kill, and Nginx rescued those.
- This is Sentinel's own test traffic at a few requests per second, so it shows behaviour during switches, not performance under load.

## Resilience testing

Both problems below were found by testing and then fixed.

### What Redis down does

|                                     | Before the fix                    | After the fix                  |
| ----------------------------------- | --------------------------------- | ------------------------------ |
| `GET /work` with Redis stopped      | Hung, then Nginx returned **504** | **200 in about 0.05 s**        |
| Killed provider while Redis is down | Not tested                        | **Stays killed** (cached flag) |

The cause was that each provider read Redis on every request with no timeout. Providers now read flags from memory, refreshed by a background thread, and keep the last known value if Redis is unreachable. When Redis returns, the polled value replaces the cached one, so a stale kill does not outlive the real one.

### What recreating a provider does

|                                                                   | Before the fix                          | After the fix                                |
| ----------------------------------------------------------------- | --------------------------------------- | -------------------------------------------- |
| Recreate both providers (container addresses swapped), no restart | **502** until the gateway was restarted | **200** on every request, no gateway restart |

The cause was that Nginx looked up the provider addresses once, at startup. The gateway now resolves the provider names at request time through Docker's DNS and caches them for 2 s.

## Load testing

`loadtest/run_loadtest.py` sends steady traffic through Nginx for 60 s per rate. Latency is measured from each request's scheduled send time, so a slow server cannot hide its delay. The mock providers run under gunicorn (4 workers x 32 threads).

These are single runs on one Windows laptop that also hosts Docker and the load generator, so the numbers are machine-specific.

**Provider A killed for 8 s every 20 s**

| Target req/s | Achieved | Requests | Success | p50   | p95    | p99    | Max    |
| ------------ | -------- | -------- | ------- | ----- | ------ | ------ | ------ |
| 50           | 50.0     | 3,000    | 100%    | 49 ms | 96 ms  | 108 ms | 198 ms |
| 100          | 99.9     | 6,000    | 100%    | 48 ms | 95 ms  | 106 ms | 125 ms |
| 200          | 199.9    | 12,000   | 100%    | 48 ms | 95 ms  | 105 ms | 132 ms |
| 400          | 399.7    | 24,000   | 100%    | 54 ms | 350 ms | 519 ms | 787 ms |

Each of these runs recorded the expected 6 Sentinel routing changes (3 failovers and 3 failbacks), and about 40% of requests were served by the backup.

**No kills**

| Target req/s | Achieved | Requests | Success | p50   | p95    | p99      | Max      |
| ------------ | -------- | -------- | ------- | ----- | ------ | -------- | -------- |
| 400          | 383.7    | 24,000   | 100%    | 44 ms | 440 ms | 2,713 ms | 2,991 ms |
| 600          | 599.1    | 36,000   | 100%    | 80 ms | 210 ms | 431 ms   | 930 ms   |

No routing changes happened without kills. The 400 req/s test was then repeated three times: p99 was 2,697 ms, 3,758 ms and 170 ms, with 1,944, 2,213 and 0 requests over 1 s, and all 72,000 requests succeeded. Where slow requests appeared, they came in bursts at different times. Later runs did not explain it. With the load generator inside Docker, the tail remained (p99 3,267 ms). With 256 connections instead of 64, it got worse in the run inspected (p99 6,773 ms, 40 of 24,000 requests failed, slow requests in the last 10 s). Across three Windows runs, the load test counted 6,109 requests over 1 s but Nginx's slow log recorded 23. The cause is not yet known. Tails also vary between runs: another 200 req/s run with kills had a p99 of 523 ms, with every request over 1 s in the first 3 s, before the first kill.

### What load testing changed

- **Development server to gunicorn.** The single-process Flask server could not keep up with 400 req/s, and `docker stats` pointed to the provider as the bottleneck.
- **8 to 32 threads per worker.** With 8 threads, p99 at 200 req/s with kills was about 2 s, and one run had 4 failed requests (Nginx timed out waiting for Provider B). With 32 threads the slow requests during outages disappeared in the runs above. The thread limit is the likely cause.

```
python loadtest/run_loadtest.py --rates 50,100,200,400
python loadtest/run_loadtest.py --rates 400,600 --kill-every 0
```

Run these from the project root with the stack up and the dashboard in Simulation mode. `python loadtest/analyse_loadtest.py loadtest/results/loadtest_200rps.csv` shows when the slow requests happened.

## Monitoring

`docker compose up -d` also starts Prometheus (http://localhost:9090) and Grafana (http://localhost:3000, dashboard "Sentinel"). Sentinel exposes its metrics at `/metrics` inside the Docker network. Both ports are bound to localhost only, and Grafana allows anonymous read access.

The request metrics cover Sentinel's own test traffic (about 3 requests per second), not load-test traffic.

## Circuit breaker

Sentinel decides how much traffic Provider A gets and writes it to a file that a small script in Nginx (`nginx/breaker.js`) reads on every request, so no reload is needed.

| State | A's share | Moves on when |
|---|---|---|
| closed | 100% | one health check fails |
| open | 0% | 3 health checks pass in a row |
| recovering | 10%, then 50% | 5 checks pass on each step; any failure opens it again |

Nginx still retries on the other provider, so requests are covered before the breaker trips. It only protects Provider A, it is driven by one health check per second, and it is off in Live mode.

The tables under Load testing were measured before the breaker was added. With the load test's default kill schedule, A rarely gets back to 100% before the next kill, so more requests now go to B.

## Redis replica and slow-request log

`redis_replica` keeps a live copy of the Redis data. It is a copy only: nothing switches to it automatically, and both run on the same machine. The state sync shown on the dashboard is still simulated.

Nginx logs only requests that take 1 s or more. View them with `docker compose logs gateway`.

## Known limitations

- **Redis has no automatic failover.** While it is down, the dashboard shows the last known state marked as stale, other API calls return HTTP 503, history stops recording, and pressing Kill has no effect because the button also goes through Redis. A damaged append-only file once stopped Redis from starting until it was repaired with `redis-check-aof`.
- **Nginx is a single instance.**
- **There is no third provider.** If Provider B does not answer within 2 s during a retry, the request fails.
- **The circuit breaker takes about a second to trip.** Until then Nginx still tries A first. A killed or stopped A fails instantly, but an unreachable A costs up to 1 s (the connect timeout) per request before the retry on B.
- **State sync is simulated.** It is a counter that shows a provider catching up after recovery, not real database replication.
- **Tracing covers Sentinel's own test traffic only.** It is about 3 requests per second in Simulation mode, so it is not a load test, and Live mode sends no requests through Nginx.
- **Simulation mode providers are mock services,** and in Live mode the outages are still simulated.

## Tests and CI

Thirty-three pytest tests run on every push with GitHub Actions, which also checks the Compose file.

- `tests/test_sentinel.py` (18): metrics output, failover and failback, total outage, failover timing, state sync, history maths, status API, CSV export, recovery-time measurement, the restart and reset endpoints, request classification, the switchover epoch and mid-switch request tracking.
- `tests/test_provider.py` (7): the Redis-outage behaviour (flags are cached, requests are served in under 0.5 s with Redis down, a killed provider stays killed, a stale kill is cleared when Redis returns) and that only one flag-polling thread starts.
- `tests/test_breaker.py` (4): tripping, stepped recovery and how the share is written.
- `tests/test_loadtest.py` (4): the load test's percentile, outage-window, failure-splitting and achieved-rate calculations.

They use a fake Redis, so they check logic only. A second CI job starts the whole Compose stack and runs `tests/e2e_failover.py`, which kills Provider A, stops Redis, and checks failover and failback through the real Nginx.

Run locally:

```
pip install -r services/requirements.txt fakeredis pytest
pytest -q
```

## Project structure

```
.
├── docker-compose.yml
├── nginx/nginx.conf          # load balancer, per-request name resolution, dashboard hosting
├── services/
│   ├── provider.py           # mock cloud provider
│   ├── breaker.py            # circuit breaker for Provider A
│   ├── sentinel.py           # monitor and API
│   ├── gunicorn.conf.py      # provider server settings
│   ├── Dockerfile
│   └── requirements.txt
├── monitoring/               # Prometheus config, Grafana dashboard
├── dashboard/index.html      # React dashboard
├── loadtest/
│   ├── run_loadtest.py       # steady traffic while Provider A is killed
│   └── analyse_loadtest.py   # when the slow requests happened
├── tests/
│   ├── test_sentinel.py      # routing, history and API tests
│   ├── test_provider.py      # Redis-outage behaviour tests
│   ├── test_loadtest.py      # load test calculations
│   └── e2e_failover.py       # failover test against the running stack
├── .github/workflows/ci.yml
├── docs/                     # screenshots
├── .env.example
└── LICENSE
```

## Troubleshooting

- **`docker` is not recognized or the engine is stopped:** open Docker Desktop and wait for "Engine running".
- **Port 8080 is in use:** change `"8080:80"` in `docker-compose.yml`.
- **`/work` returns 502 or 503:** both providers are down or killed. Run `docker compose ps` and press **Restart** on the killed provider.
- **Dashboard shows "Can't reach the Sentinel API":** wait about 10 seconds after startup and refresh.

## Roadmap

- Explain the slow tail in the 400 req/s no-kill load test
- Automatic failover to the Redis replica

## License

MIT

## Author

Tanish Kesharwani
[LinkedIn](https://linkedin.com/in/tanish-kesharwani-61868237b) · [GitHub](https://github.com/tkesharwani285-design)

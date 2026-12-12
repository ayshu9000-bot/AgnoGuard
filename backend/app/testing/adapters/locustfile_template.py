"""AgnoGuard's own Locust script. Product code is never used as a locustfile.

Reads its settings from the JSON file named in AGNOGUARD_LOCUST_CONFIG:
  endpoints:   [{"path": "/items", "weight": 1}]   GET only
  ratePerUser: requests per second per simulated user (caps total load)
  abortErrorRate: stop the test early when this share of requests fails (0..1)
  timeout:     per-request timeout in seconds
  abortFile:   where to write why the test was stopped early

Only 5xx responses, timeouts and connection errors count as failures. 4xx answers
(e.g. 404 for a sample id) are normal API behaviour and are recorded, not failed.
"""

import json
import os
import random

import gevent
from locust import HttpUser, constant_throughput, events, task

CONFIG = json.loads(open(os.environ["AGNOGUARD_LOCUST_CONFIG"], encoding="utf-8").read())
ENDPOINTS = CONFIG["endpoints"]
# Appended to the target's address, so only a path may follow it: "http://x" or "@x" would change the host.
if any(not str(e["path"]).startswith("/") for e in ENDPOINTS):
    raise SystemExit("An endpoint is not a path on the target.")
HEADERS = CONFIG.get("headers") or {}  # test login from the product's settings
WEIGHTS = [max(1, int(e.get("weight", 1))) for e in ENDPOINTS]
MIN_REQUESTS_BEFORE_ABORT = 20


class Visitor(HttpUser):
    wait_time = constant_throughput(CONFIG["ratePerUser"])

    @task
    def visit(self) -> None:
        endpoint = random.choices(ENDPOINTS, weights=WEIGHTS, k=1)[0]
        with self.client.get(
            endpoint["path"], name=endpoint["path"], headers=HEADERS, timeout=CONFIG["timeout"], allow_redirects=False, catch_response=True
        ) as response:
            if response.status_code == 0:
                response.failure("No response (connection error or timeout)")
            elif response.status_code >= 500:
                response.failure(f"Server error {response.status_code}")
            else:
                response.success()


def _watch(environment) -> None:
    limit = CONFIG["abortErrorRate"]
    while True:
        gevent.sleep(2)
        total = environment.stats.total
        if total.num_requests >= MIN_REQUESTS_BEFORE_ABORT and total.fail_ratio > limit:
            with open(CONFIG["abortFile"], "w", encoding="utf-8") as fh:
                json.dump({"reason": "error_rate", "failRatio": total.fail_ratio, "requests": total.num_requests}, fh)
            environment.runner.quit()
            return


@events.test_start.add_listener
def _start(environment, **_kwargs) -> None:
    gevent.spawn(_watch, environment)

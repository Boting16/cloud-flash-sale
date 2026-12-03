"""
Locust load test for the Cloud Flash Sale System (Exp 1 / Exp 2 / Exp 4)

Two kinds of traffic, selected with --tags:
  browse : GET  /api/products/1   (read API - repeatable, used for scaling tests)
  buy    : POST /api/buy          (purchase API - every request has a new request_id)

Think time per virtual user is controlled by the WAIT_SECONDS environment
variable (default 1.0 s), so N users send roughly N requests per second.

Examples (run on the load-generator EC2):
  # 200 users, browse only, 10 minutes, results saved as CSV + HTML
  locust -f locustfile.py --host http://<ALB-DNS> --headless \
         -u 200 -r 20 -t 10m --tags browse \
         --csv results/exp1-200u --html results/exp1-200u.html

  # purchase API (stock should be reset to a large number first)
  locust -f locustfile.py --host http://<ALB-DNS> --headless \
         -u 200 -r 20 -t 5m --tags buy --csv results/exp4-buy
"""

import os
import uuid

from locust import HttpUser, constant, tag, task

WAIT_SECONDS = float(os.environ.get("WAIT_SECONDS", "1.0"))


class FlashSaleUser(HttpUser):
    wait_time = constant(WAIT_SECONDS)

    @tag("browse")
    @task
    def view_product(self):
        self.client.get("/api/products/1", name="GET /api/products/1")

    @tag("buy")
    @task
    def buy(self):
        payload = {"request_id": uuid.uuid4().hex, "user_id": "locust", "product_id": 1}
        with self.client.post("/api/buy", json=payload, name="POST /api/buy",
                              catch_response=True) as resp:
            # 200 = success or duplicate, 409 = sold out: all are correct business outcomes.
            # Anything else (5xx, timeouts, 503 busy) counts as a failure.
            if resp.status_code in (200, 409):
                resp.success()
            else:
                resp.failure(f"HTTP {resp.status_code}")

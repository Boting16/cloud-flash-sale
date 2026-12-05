"""
Experiment 1 - Scalability: one continuous Locust run with stepped load.

Stages (read API, tag "browse", about 1 request/s per user):
    0 -  5 min :   50 users   (low)
    5 - 10 min :  200 users   (medium)
   10 - 25 min : 1000 users   (high; long enough for Auto Scaling to react)
   25 - 50 min :   50 users   (traffic falls back; lets the 15-minute scale-in alarm fire)
Then Locust stops by itself.

Each stage change is printed with a UTC timestamp so it can be matched with
CloudWatch and the Auto Scaling activity history.

STAGE_TIME_SCALE (default 1.0) shortens every stage for a quick dry run,
e.g. STAGE_TIME_SCALE=0.02 runs the whole profile in about one minute.

Run (load generator):
  locust -f exp1_shape.py --host $ALB --headless --tags browse --only-summary \
         --processes 2 --csv results/exp1-step --html results/exp1-step.html
"""

import os
import sys
import time

sys.path.insert(0, "/opt/flashsale")          # where locustfile.py lives on the load generator
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from locust import LoadTestShape              # noqa: E402
from locustfile import FlashSaleUser          # noqa: E402,F401  (Locust picks up this user class)

SCALE = float(os.environ.get("STAGE_TIME_SCALE", "1.0"))

# (stage end in seconds since start, users, spawn rate per second, label)
STAGES = [
    (5 * 60, 50, 10, "low 50 users"),
    (10 * 60, 200, 20, "medium 200 users"),
    (25 * 60, 1000, 50, "high 1000 users"),
    (50 * 60, 50, 50, "back to 50 users"),
]


class StepLoad(LoadTestShape):
    _current = None

    def tick(self):
        t = self.get_run_time()
        for end, users, rate, label in STAGES:
            if t < end * SCALE:
                if label != self._current:
                    self._current = label
                    print(f"##### STAGE {label} from {time.strftime('%H:%M:%S', time.gmtime())} UTC "
                          f"(t = {int(t)} s)", flush=True)
                return users, rate
        if self._current != "stop":
            self._current = "stop"
            print(f"##### STAGE stop at {time.strftime('%H:%M:%S', time.gmtime())} UTC", flush=True)
        return None

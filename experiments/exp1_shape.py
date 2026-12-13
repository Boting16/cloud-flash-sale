"""Exp 1 - Scalability: stepped load 50 -> 200 -> 1000 -> 50 users (browse)."""
import os, sys, time
sys.path.insert(0, "/opt/flashsale")
from locust import LoadTestShape
from locustfile import FlashSaleUser  # noqa: F401

SCALE = float(os.environ.get("STAGE_TIME_SCALE", "1.0"))
# (stage end in seconds, users, spawn rate, label)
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
                    print(f"##### STAGE {label} from {time.strftime('%H:%M:%S', time.gmtime())} UTC (t = {int(t)} s)", flush=True)
                return users, rate
        if self._current != "stop":
            self._current = "stop"
            print(f"##### STAGE stop at {time.strftime('%H:%M:%S', time.gmtime())} UTC", flush=True)
        return None

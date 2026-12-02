"""
Experiment 3 - Data Consistency Test

Resets the stock, fires N purchase requests (each with a unique request_id)
as concurrently as possible, optionally re-sends some request_ids to test
idempotency, then reads /api/stats and checks the success criteria:

  1. successful orders <= initial stock      (no oversell)
  2. remaining stock >= 0                    (no negative stock)
  3. orders + remaining stock == initial     (nothing lost or invented)
  4. no request_id has more than one order   (no duplicate orders)

Usage (Windows cmd, inside the venv):
  set ADMIN_TOKEN=your-admin-token
  python test_consistency.py --url http://127.0.0.1:8080

Options:
  --requests N       number of unique purchase requests   (default 1000)
  --concurrency N    max requests in flight at once        (default 1000)
  --stock N          initial stock after reset             (default 100)
  --duplicates N     re-send N already-used request_ids    (default 100)
  --endpoint PATH    /api/buy (safe) or /api/buy-unsafe     (default /api/buy)

A JSON file with all settings, counts and the final stats is written to
./results/ so every run is recorded for the report.
"""

import argparse
import asyncio
import json
import os
import sys
import time
import uuid
from collections import Counter
from datetime import datetime

import aiohttp


async def post_json(session, url, payload, headers=None):
    """Send one POST; return (http_status, result_label, instance_id, latency_ms)."""
    start = time.perf_counter()
    try:
        async with session.post(url, json=payload, headers=headers) as resp:
            try:
                body = await resp.json(content_type=None)
            except Exception:
                body = {}
            latency = (time.perf_counter() - start) * 1000
            label = body.get("result", "error")
            if label == "error":
                label = "error:" + str(body.get("error", resp.status))
            return resp.status, label, body.get("instance_id", "?"), latency
    except Exception as e:
        latency = (time.perf_counter() - start) * 1000
        return 0, "client_error:" + type(e).__name__, "?", latency


async def run(args):
    base = args.url.rstrip("/")
    admin_token = os.environ.get("ADMIN_TOKEN", "")
    if not admin_token:
        sys.exit("ADMIN_TOKEN environment variable is not set (needed to reset stock).")

    connector = aiohttp.TCPConnector(limit=args.concurrency, force_close=False)
    timeout = aiohttp.ClientTimeout(total=args.timeout)
    async with aiohttp.ClientSession(connector=connector, timeout=timeout) as session:
        # 1. Reset stock and orders
        status, label, _, _ = await post_json(
            session, base + "/admin/reset", {"product_id": 1, "stock": args.stock},
            headers={"X-Admin-Token": admin_token},
        )
        if label != "reset":
            sys.exit(f"Reset failed: HTTP {status} {label}")
        print(f"Reset done: stock = {args.stock}")

        # 2. Build unique requests
        run_tag = uuid.uuid4().hex[:8]
        request_ids = [f"{run_tag}-{i:05d}" for i in range(args.requests)]
        url = base + args.endpoint

        # 3. Fire them all; the barrier makes them start at the same moment
        gate = asyncio.Event()

        async def one(rid):
            await gate.wait()
            return await post_json(session, url, {"request_id": rid, "user_id": "u-" + rid,
                                                  "product_id": 1})

        tasks = [asyncio.create_task(one(rid)) for rid in request_ids]
        await asyncio.sleep(0.2)  # let all tasks reach the gate
        t0 = time.perf_counter()
        gate.set()
        results = await asyncio.gather(*tasks)
        burst_seconds = time.perf_counter() - t0

        # 4. Re-send some request_ids (simulates client retries)
        dup_results = []
        if args.duplicates > 0:
            dup_ids = request_ids[: args.duplicates]
            dup_results = await asyncio.gather(*[
                post_json(session, url, {"request_id": rid, "user_id": "u-" + rid,
                                         "product_id": 1})
                for rid in dup_ids
            ])

        # 5. Read final stats from the database
        async with session.get(base + "/api/stats?product_id=1") as resp:
            stats = await resp.json(content_type=None)

    # ------------------------------------------------------------------ report
    counts = Counter(r[1] for r in results)
    dup_counts = Counter(r[1] for r in dup_results)
    by_instance = Counter(r[2] for r in results if r[1] == "success")
    latencies = sorted(r[3] for r in results)

    def pct(p):
        return round(latencies[min(len(latencies) - 1, int(len(latencies) * p))], 1)

    checks = {
        "orders_le_initial_stock": stats["successful_orders"] <= stats["initial_stock"],
        "no_negative_stock": stats["no_negative_stock"],
        "orders_plus_stock_equals_initial": stats["orders_plus_stock_equals_initial"],
        "no_duplicate_orders": stats["no_duplicate_orders"],
        "client_success_matches_db": counts.get("success", 0) == stats["successful_orders"],
    }
    passed = all(checks.values())

    print()
    print("=" * 60)
    print(f"Endpoint            : {args.endpoint}")
    print(f"Requests / in flight: {args.requests} / {args.concurrency}")
    print(f"Burst duration      : {burst_seconds:.2f} s")
    print(f"Latency ms p50/p95/max: {pct(0.50)} / {pct(0.95)} / {round(latencies[-1], 1)}")
    print(f"Responses           : {dict(counts)}")
    if dup_results:
        print(f"Duplicate re-sends  : {dict(dup_counts)}")
    print(f"Successes by instance: {dict(by_instance)}")
    print("-" * 60)
    print(f"Initial stock       : {stats['initial_stock']}")
    print(f"Successful orders   : {stats['successful_orders']}")
    print(f"Remaining stock     : {stats['remaining_stock']}")
    print(f"Oversold            : {stats['oversold']}")
    print("-" * 60)
    for name, ok in checks.items():
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}")
    print("=" * 60)
    print("RESULT:", "PASS - no oversell, no duplicates" if passed else "FAIL - see checks above")

    os.makedirs("results", exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    name = "unsafe" if "unsafe" in args.endpoint else "safe"
    path = os.path.join("results", f"exp3-{name}-{stamp}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump({
            "timestamp": stamp, "settings": vars(args),
            "burst_seconds": round(burst_seconds, 3),
            "latency_ms": {"p50": pct(0.50), "p95": pct(0.95), "max": round(latencies[-1], 1)},
            "responses": dict(counts), "duplicate_resends": dict(dup_counts),
            "successes_by_instance": dict(by_instance),
            "db_stats": stats, "checks": checks, "passed": passed,
        }, f, indent=2, ensure_ascii=False)
    print(f"Saved: {path}")


def main():
    p = argparse.ArgumentParser(description="Flash sale data consistency test (Exp 3)")
    p.add_argument("--url", default="http://127.0.0.1:8080")
    p.add_argument("--requests", type=int, default=1000)
    p.add_argument("--concurrency", type=int, default=1000)
    p.add_argument("--stock", type=int, default=100)
    p.add_argument("--duplicates", type=int, default=100)
    p.add_argument("--endpoint", default="/api/buy")
    p.add_argument("--timeout", type=float, default=60.0)
    args = p.parse_args()
    asyncio.run(run(args))


if __name__ == "__main__":
    main()

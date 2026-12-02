"""
Cloud Flash Sale System - Flask API

Endpoints
  GET  /health                 ALB health check (does NOT touch the database)
  GET  /api/products/<id>      Product info and current stock (read API)
  POST /api/buy                Safe purchase: conditional UPDATE + INSERT in one transaction
  POST /api/buy-unsafe         Deliberately unsafe purchase (read-then-write), for Exp 3 comparison only
                               Disabled unless ENABLE_UNSAFE=1
  GET  /api/stats              Order count / remaining stock / consistency check
  POST /admin/reset            Reset stock and delete all orders (requires X-Admin-Token header)

Configuration (environment variables)
  DB_HOST, DB_PORT, DB_USER, DB_PASSWORD, DB_NAME
  DB_POOL_SIZE    max DB connections per process (default 10)
  ADMIN_TOKEN     token required by /admin/reset (reset is disabled if empty)
  ENABLE_UNSAFE   "1" to enable /api/buy-unsafe (default off)
  APP_HOST        bind address for the development server (default 127.0.0.1 = this computer only)
  APP_PORT        port for the development server (default 8080)

Compatible with Python 3.9+ (Amazon Linux 2023 ships Python 3.9).
"""

import os
import socket
import time
import urllib.request

import pymysql
from dbutils.pooled_db import PooledDB
from flask import Flask, jsonify, request

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
DB_HOST = os.environ.get("DB_HOST", "127.0.0.1")
DB_PORT = int(os.environ.get("DB_PORT", "3306"))
DB_USER = os.environ.get("DB_USER", "flashapp")
DB_PASSWORD = os.environ.get("DB_PASSWORD", "")
DB_NAME = os.environ.get("DB_NAME", "flashsale")
DB_POOL_SIZE = int(os.environ.get("DB_POOL_SIZE", "10"))
ADMIN_TOKEN = os.environ.get("ADMIN_TOKEN", "")
ENABLE_UNSAFE = os.environ.get("ENABLE_UNSAFE", "0") == "1"
APP_HOST = os.environ.get("APP_HOST", "127.0.0.1")
APP_PORT = int(os.environ.get("APP_PORT", "8080"))

# MySQL error codes we handle explicitly
ER_DUP_ENTRY = 1062          # UNIQUE key violation (duplicate request_id)
ER_LOCK_WAIT_TIMEOUT = 1205  # waited too long for a row lock
ER_LOCK_DEADLOCK = 1213      # deadlock detected, transaction rolled back


# ---------------------------------------------------------------------------
# Instance identity: which EC2 handled this request?
# ---------------------------------------------------------------------------
def get_instance_id():
    """Read the EC2 instance-id via IMDSv2; fall back to the hostname when not on EC2."""
    try:
        token_req = urllib.request.Request(
            "http://169.254.169.254/latest/api/token",
            method="PUT",
            headers={"X-aws-ec2-metadata-token-ttl-seconds": "300"},
        )
        token = urllib.request.urlopen(token_req, timeout=0.5).read().decode()
        id_req = urllib.request.Request(
            "http://169.254.169.254/latest/meta-data/instance-id",
            headers={"X-aws-ec2-metadata-token": token},
        )
        return urllib.request.urlopen(id_req, timeout=0.5).read().decode()
    except Exception:
        return "local-" + socket.gethostname()[:20]


INSTANCE_ID = get_instance_id()

# ---------------------------------------------------------------------------
# Database connection pool
# ---------------------------------------------------------------------------
pool = PooledDB(
    creator=pymysql,
    maxconnections=DB_POOL_SIZE,  # hard cap per process -> protects RDS max_connections
    mincached=0,
    blocking=True,                # wait for a free connection instead of failing
    ping=1,                       # check the connection is alive before use
    host=DB_HOST,
    port=DB_PORT,
    user=DB_USER,
    password=DB_PASSWORD,
    database=DB_NAME,
    charset="utf8mb4",
    autocommit=False,
    connect_timeout=5,
    cursorclass=pymysql.cursors.DictCursor,
)

app = Flask(__name__)


def error(status, code, message):
    return jsonify({"result": "error", "error": code, "message": message,
                    "instance_id": INSTANCE_ID}), status


# ---------------------------------------------------------------------------
# Health check (used by the ALB Target Group)
# ---------------------------------------------------------------------------
@app.get("/health")
def health():
    # Intentionally does not query the database: a brief DB problem should not
    # make the ALB mark every EC2 unhealthy at the same time.
    return jsonify({"status": "ok", "instance_id": INSTANCE_ID})


# ---------------------------------------------------------------------------
# Read API (used by Exp 1 / Exp 4 load tests)
# ---------------------------------------------------------------------------
@app.get("/api/products/<int:product_id>")
def get_product(product_id):
    conn = pool.connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT product_id, name, price, stock, initial_stock "
                "FROM products WHERE product_id = %s",
                (product_id,),
            )
            row = cur.fetchone()
        conn.commit()
    finally:
        conn.close()  # returns the connection to the pool
    if row is None:
        return error(404, "not_found", "product not found")
    row["price"] = float(row["price"])
    row["instance_id"] = INSTANCE_ID
    return jsonify(row)


# ---------------------------------------------------------------------------
# Purchase helpers
# ---------------------------------------------------------------------------
def parse_buy_request():
    data = request.get_json(silent=True) or {}
    request_id = str(data.get("request_id", "")).strip()
    user_id = str(data.get("user_id", "anonymous")).strip() or "anonymous"
    try:
        product_id = int(data.get("product_id", 1))
    except (TypeError, ValueError):
        product_id = None
    if not request_id or len(request_id) > 64 or len(user_id) > 64 or product_id is None:
        return None
    return request_id, user_id, product_id


def find_existing_order(cur, request_id):
    cur.execute(
        "SELECT order_id, instance_id FROM orders WHERE request_id = %s",
        (request_id,),
    )
    return cur.fetchone()


# ---------------------------------------------------------------------------
# SAFE purchase
# ---------------------------------------------------------------------------
@app.post("/api/buy")
def buy():
    parsed = parse_buy_request()
    if parsed is None:
        return error(400, "bad_request", "request_id (<=64 chars) is required")
    request_id, user_id, product_id = parsed

    start = time.perf_counter()
    conn = pool.connection()
    try:
        # IMPORTANT: begin() tells DBUtils a transaction is open, so it will NOT
        # silently reconnect and re-run a single statement after an error
        # (which could commit an order without its stock decrement).
        conn.begin()
        with conn.cursor() as cur:
            # Step 1: conditional decrement. InnoDB locks the product row, so
            # concurrent buyers queue here; stock can never go below zero.
            affected = cur.execute(
                "UPDATE products SET stock = stock - 1 "
                "WHERE product_id = %s AND stock > 0",
                (product_id,),
            )
            if affected == 0:
                conn.rollback()
                # Sold out - but this request may have succeeded earlier (a retry).
                existing = find_existing_order(cur, request_id)
                conn.commit()
                if existing:
                    return jsonify({"result": "duplicate", "order_id": existing["order_id"],
                                    "instance_id": INSTANCE_ID})
                return jsonify({"result": "sold_out", "instance_id": INSTANCE_ID}), 409

            # Step 2: create the order in the SAME transaction.
            try:
                cur.execute(
                    "INSERT INTO orders (request_id, product_id, user_id, instance_id) "
                    "VALUES (%s, %s, %s, %s)",
                    (request_id, product_id, user_id, INSTANCE_ID),
                )
                order_id = cur.lastrowid
            except pymysql.err.IntegrityError as e:
                if e.args and e.args[0] == ER_DUP_ENTRY:
                    # Same request_id already ordered: undo the decrement.
                    conn.rollback()
                    existing = find_existing_order(cur, request_id)
                    conn.commit()
                    return jsonify({"result": "duplicate",
                                    "order_id": existing["order_id"] if existing else None,
                                    "instance_id": INSTANCE_ID})
                raise

            # Step 3: commit both changes together.
            conn.commit()
            elapsed_ms = round((time.perf_counter() - start) * 1000, 2)
            return jsonify({"result": "success", "order_id": order_id,
                            "instance_id": INSTANCE_ID, "elapsed_ms": elapsed_ms})

    except pymysql.err.OperationalError as e:
        conn.rollback()
        if e.args and e.args[0] in (ER_LOCK_WAIT_TIMEOUT, ER_LOCK_DEADLOCK):
            return error(503, "busy", "database busy, please retry")
        return error(500, "db_error", str(e))
    except Exception as e:  # noqa: BLE001 - always roll back and report
        conn.rollback()
        return error(500, "server_error", str(e))
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# UNSAFE purchase - for the Exp 3 comparison group ONLY
# ---------------------------------------------------------------------------
@app.post("/api/buy-unsafe")
def buy_unsafe():
    """Read the stock, check it in Python, then write back stock-1 computed in Python.

    Two requests that read the same stock value both "succeed", so more orders
    are created than items exist (lost update). Stock itself never goes
    negative because the new value is computed from a stale read.
    """
    if not ENABLE_UNSAFE:
        return error(404, "disabled", "unsafe endpoint is disabled")
    parsed = parse_buy_request()
    if parsed is None:
        return error(400, "bad_request", "request_id (<=64 chars) is required")
    request_id, user_id, product_id = parsed

    conn = pool.connection()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT stock FROM products WHERE product_id = %s", (product_id,))
            row = cur.fetchone()
            conn.commit()  # end the read; no lock is held from here on
            if row is None:
                return error(404, "not_found", "product not found")
            stock = row["stock"]
            if stock <= 0:
                return jsonify({"result": "sold_out", "instance_id": INSTANCE_ID}), 409

            conn.begin()  # see note in buy(): prevents silent statement retries
            cur.execute(
                "INSERT INTO orders (request_id, product_id, user_id, instance_id) "
                "VALUES (%s, %s, %s, %s)",
                (request_id, product_id, user_id, INSTANCE_ID),
            )
            order_id = cur.lastrowid
            cur.execute(
                "UPDATE products SET stock = %s WHERE product_id = %s",
                (stock - 1, product_id),
            )
            conn.commit()
            return jsonify({"result": "success", "order_id": order_id,
                            "instance_id": INSTANCE_ID})
    except pymysql.err.IntegrityError as e:
        conn.rollback()
        if e.args and e.args[0] == ER_DUP_ENTRY:
            return jsonify({"result": "duplicate", "instance_id": INSTANCE_ID})
        return error(500, "db_error", str(e))
    except pymysql.err.OperationalError as e:
        conn.rollback()
        if e.args and e.args[0] in (ER_LOCK_WAIT_TIMEOUT, ER_LOCK_DEADLOCK):
            return error(503, "busy", "database busy, please retry")
        return error(500, "db_error", str(e))
    except Exception as e:  # noqa: BLE001
        conn.rollback()
        return error(500, "server_error", str(e))
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Stats (used to verify Exp 3)
# ---------------------------------------------------------------------------
@app.get("/api/stats")
def stats():
    product_id = request.args.get("product_id", 1, type=int)
    conn = pool.connection()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT stock, initial_stock FROM products WHERE product_id = %s",
                        (product_id,))
            p = cur.fetchone()
            cur.execute(
                "SELECT COUNT(*) AS orders, COUNT(DISTINCT request_id) AS distinct_requests "
                "FROM orders WHERE product_id = %s",
                (product_id,),
            )
            o = cur.fetchone()
            cur.execute(
                "SELECT instance_id, COUNT(*) AS orders FROM orders "
                "WHERE product_id = %s GROUP BY instance_id ORDER BY instance_id",
                (product_id,),
            )
            by_instance = cur.fetchall()
        conn.commit()
    finally:
        conn.close()
    if p is None:
        return error(404, "not_found", "product not found")

    orders = int(o["orders"])
    stock = int(p["stock"])
    initial = int(p["initial_stock"])
    return jsonify({
        "product_id": product_id,
        "initial_stock": initial,
        "remaining_stock": stock,
        "successful_orders": orders,
        "distinct_request_ids": int(o["distinct_requests"]),
        "oversold": max(0, orders - initial),
        "orders_plus_stock_equals_initial": orders + stock == initial,
        "no_negative_stock": stock >= 0,
        "no_duplicate_orders": orders == int(o["distinct_requests"]),
        "orders_by_instance": by_instance,
        "instance_id": INSTANCE_ID,
    })


# ---------------------------------------------------------------------------
# Admin reset (used before every experiment run)
# ---------------------------------------------------------------------------
@app.post("/admin/reset")
def admin_reset():
    if not ADMIN_TOKEN or request.headers.get("X-Admin-Token") != ADMIN_TOKEN:
        return error(403, "forbidden", "invalid or missing admin token")
    data = request.get_json(silent=True) or {}
    try:
        product_id = int(data.get("product_id", 1))
        stock = int(data.get("stock", 100))
    except (TypeError, ValueError):
        return error(400, "bad_request", "product_id and stock must be integers")
    if stock < 0:
        return error(400, "bad_request", "stock must be >= 0")

    conn = pool.connection()
    try:
        conn.begin()
        with conn.cursor() as cur:
            cur.execute("DELETE FROM orders WHERE product_id = %s", (product_id,))
            cur.execute(
                "UPDATE products SET stock = %s, initial_stock = %s WHERE product_id = %s",
                (stock, stock, product_id),
            )
        conn.commit()
    except Exception as e:  # noqa: BLE001
        conn.rollback()
        return error(500, "db_error", str(e))
    finally:
        conn.close()
    return jsonify({"result": "reset", "product_id": product_id, "stock": stock,
                    "instance_id": INSTANCE_ID})


if __name__ == "__main__":
    # Development server only. On EC2 the app runs under gunicorn.
    print(f"instance_id={INSTANCE_ID} db={DB_USER}@{DB_HOST}:{DB_PORT}/{DB_NAME} "
          f"pool={DB_POOL_SIZE} unsafe={'on' if ENABLE_UNSAFE else 'off'}")
    # Binds to 127.0.0.1 by default so the dev server is not reachable from other machines.
    app.run(host=APP_HOST, port=APP_PORT, threaded=True)

# Gunicorn settings for the flash-sale API  (installed at /etc/flashsale/gunicorn.conf.py)
bind = "0.0.0.0:8080"
workers = 2            # t3.micro has 2 vCPU
worker_class = "gthread"
threads = 8            # requests handled concurrently per worker
timeout = 30
graceful_timeout = 10
keepalive = 75         # must be longer than the ALB idle timeout (60 s) to avoid 502 errors
backlog = 2048
accesslog = None       # no per-request log during load tests
errorlog = "-"
loglevel = "warning"

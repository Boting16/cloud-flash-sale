#!/bin/bash
# Exp 4 runner. Usage: ./exp4.sh <group label>, e.g. ./exp4.sh B-2ec2
set -u
: "${ADMIN_TOKEN:?ADMIN_TOKEN is not set - run the read -s line first}"
: "${ALB:?ALB is not set}"; : "${BUCKET:?BUCKET is not set}"
ulimit -n 8192
G=$1
cd ~/work
echo "##### Exp 4 group $G started $(date -u +%H:%M:%S) UTC #####"
for API in browse buy; do
  if [ "$API" = browse ]; then U=800; else U=400; fi
  for RUN in 1 2 3; do
    NAME=exp4-${G}-${API}-${U}u-run${RUN}
    # Same starting state for every run: no orders, stock = 1,000,000
    CODE=$(curl -s -o /dev/null -w "%{http_code}" -X POST $ALB/admin/reset \
      -H "X-Admin-Token: $ADMIN_TOKEN" -H 'Content-Type: application/json' -d '{"stock":1000000}')
    if [ "$CODE" != "200" ]; then
      echo "!!! reset failed (HTTP $CODE) - check ADMIN_TOKEN. Stopping."; exit 1
    fi
    echo "===== $NAME  start $(date -u +%H:%M:%S) UTC ====="
    /opt/flashsale/.venv/bin/locust -f /opt/flashsale/locustfile.py --host $ALB \
      --headless -u $U -r 50 -t 3m --tags $API --only-summary --processes 2 \
      --csv results/$NAME --html results/$NAME.html 2>&1 | grep "Aggregated"
    echo "===== $NAME  end   $(date -u +%H:%M:%S) UTC ====="
    sleep 60
  done
done
echo "----- consistency after the last buy run -----"
curl -s $ALB/api/stats | /opt/flashsale/.venv/bin/python -c \
  "import sys,json; d=json.load(sys.stdin); print({k:d[k] for k in ('initial_stock','remaining_stock','successful_orders','oversold','orders_plus_stock_equals_initial','no_duplicate_orders')})"
aws s3 cp results/ $BUCKET/exp4/ --recursive --exclude "*" --include "exp4-${G}-*" --quiet && echo "S3 upload OK: exp4-${G}-*"
echo "##### Exp 4 group $G finished $(date -u +%H:%M:%S) UTC #####"

#!/bin/bash
set -u
: "${ALB:?ALB is not set}"; : "${BUCKET:?BUCKET is not set}"
ulimit -n 8192
cd ~/work
echo "##### Exp 1 started $(date -u +%H:%M:%S) UTC #####"
/opt/flashsale/.venv/bin/locust -f ~/work/exp1_shape.py --host $ALB --headless --tags browse \
  --only-summary --processes 2 --csv results/exp1-step --html results/exp1-step.html 2>&1 \
  | grep --line-buffered -E "STAGE|Aggregated"
aws s3 cp results/ $BUCKET/exp1/ --recursive --exclude "*" --include "exp1-step*" --quiet && echo "S3 upload OK: exp1-step*"
echo "##### Exp 1 finished $(date -u +%H:%M:%S) UTC #####"

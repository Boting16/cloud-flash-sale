#!/bin/bash
# Exp 2 - High availability. Usage: ./exp2.sh <run number>
# Steady browse load (200 users) for DURATION; at FAIL_AT seconds the operator stops one app
# instance in the console. A probe hits /health every 0.5 s and records time, HTTP code and
# which instance answered, so the error window and the replacement time can be measured.
set -u
: "${ALB:?ALB is not set}"; : "${BUCKET:?BUCKET is not set}"
RUN=$1
DURATION=${DURATION:-12m}
FAIL_AT=${FAIL_AT:-180}
PY=${PY:-/opt/flashsale/.venv/bin/python}
LOCUST=${LOCUST:-/opt/flashsale/.venv/bin/locust}
LOCUSTFILE=${LOCUSTFILE:-/opt/flashsale/locustfile.py}
ulimit -n 8192
cd ~/work
mkdir -p results
P=results/exp2-run${RUN}
echo "##### Exp 2 run $RUN started $(date -u +%H:%M:%S) UTC (200 users, $DURATION) #####"

# Probe: one request every 0.5 s; HTTP000 means no response within 2 s
( while true; do
    echo "$(date -u +%H:%M:%S.%3N) $(curl -s -m 2 -w ' HTTP%{http_code}' $ALB/health | tr -d '\n')"
    sleep 0.5
  done ) > ${P}-probe.log 2>&1 &
PROBE=$!

$LOCUST -f $LOCUSTFILE --host $ALB --headless -u 200 -r 50 -t $DURATION --tags browse \
  --only-summary --processes 2 --csv $P --html $P.html > ${P}-locust.out 2>&1 &
LOC=$!

sleep $FAIL_AT
echo "##### >>> t = ${FAIL_AT} s: STOP ONE APP INSTANCE NOW ($(date -u +%H:%M:%S) UTC) <<< #####"
wait $LOC
kill $PROBE 2>/dev/null
echo "----- Locust summary (requests, failures, avg, min, max, med, req/s / percentiles) -----"
grep "Aggregated" ${P}-locust.out
echo "----- Probe summary -----"
$PY - ${P}-probe.log <<'PYEOF'
import re, sys
from collections import Counter, OrderedDict
rows = [l.split() for l in open(sys.argv[1], newline='\n') if l.strip()]
codes = Counter(r[-1] for r in rows)
errors = [r for r in rows if r[-1] != "HTTP200"]
first, last = OrderedDict(), {}
for r in rows:
    m = re.search(r'"instance_id":"([^"]+)"', " ".join(r))
    if m:
        first.setdefault(m.group(1), r[0]); last[m.group(1)] = r[0]
print(f"probes: {len(rows)}  ok: {codes.get('HTTP200', 0)}  errors: {len(errors)}  codes: {dict(codes)}")
if errors:
    print(f"first error: {errors[0][0]} UTC   last error: {errors[-1][0]} UTC")
for iid in first:
    print(f"instance {iid}: answered from {first[iid]} to {last[iid]} UTC")
PYEOF
aws s3 cp results/ $BUCKET/exp2/ --recursive --exclude "*" --include "exp2-run${RUN}*" --quiet && echo "S3 upload OK: exp2-run${RUN}*"
echo "##### Exp 2 run $RUN finished $(date -u +%H:%M:%S) UTC #####"

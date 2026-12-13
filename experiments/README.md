# Experiment scripts

These scripts were run on the load generator (EC2 `flashsale-loadgen`, c5.large, public subnet, Locust 2.48.0).
Raw results (Locust CSV/HTML, probe logs, Exp 3 JSON) are stored in S3 (`flashsale-results-654654409196`), not in this repo.
Results and analysis: see the final report.

| File | Experiment | What it does |
| --- | --- | --- |
| `exp1_shape.py` | Exp 1 – Scalability | Locust load shape: 50 → 200 → 1,000 → 50 users (browse API), 50 minutes in total |
| `exp1.sh` | Exp 1 – Scalability | Runs Locust with `exp1_shape.py` and uploads the results to S3 |
| `exp2.sh` | Exp 2 – High availability | 200 users for 12 minutes plus a `/health` probe every 0.5 s; tells the operator to stop one app instance at t = 180 s; prints a probe summary and uploads the results to S3 |
| `exp4.sh` | Exp 4 – Performance comparison | For one fleet size: 3 runs of the browse API (800 users) and 3 runs of the buy API (400 users), 3 minutes each, with a database reset before every run |

Exp 3 (data consistency) uses `test_consistency.py` in the repository root.

## Environment variables

```sh
export ALB=http://<ALB DNS name>
export BUCKET=s3://<results bucket>
export AWS_DEFAULT_REGION=us-east-1
read -s -p "Admin token: " ADMIN_TOKEN; export ADMIN_TOKEN   # only exp4.sh needs it
```

## Usage

```sh
./exp1.sh            # Exp 1 (ASG 2/2/4 with the target-tracking policy)
./exp2.sh 1a         # Exp 2, run label "1a" (ASG 2/2/2)
./exp4.sh B-2ec2     # Exp 4, group label (ASG fixed at N/N/N)
```

The scripts expect the application repository at `/opt/flashsale` (Locust and Python in `/opt/flashsale/.venv`) and write results to `~/work/results`.

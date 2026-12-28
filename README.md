# Exploring the AWS Emulator

Research project (USC Viterbi): setting up Amazon's AWS Emulator, comparing it with Floci, and building a
healthcare messaging demo that runs entirely on a laptop on top of both.

> All data is synthetic. No real patients, names or medical records appear anywhere in this project.
> This is a research prototype, not medical software.

## The demo application, by stage
| Stage | What it adds | AWS services | Status |
|---|---|---|---|
| 1 | Patient messages are received and stored | S3, DynamoDB | done |
| 2 | Each message is rated for urgency (rule-based and Bedrock backends, scored against hidden labels) | DynamoDB, Bedrock | done |
| 3 | Specialist agents and routing | SQS, SNS | planned |
| 4 | Workflow with human approval for high-risk cases | Step Functions | planned |
| 5 | Audit trail and dashboard | DynamoDB, CloudWatch Logs | planned |
| 6 | Chaos and volume tests, final emulator comparison | all | planned |

The same code runs on both emulators. One word, `floci` or `aws-emulator`, selects which.

## Quick start (Windows, PowerShell)
Requires Docker Desktop (engine running) and Python 3.10 or newer.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

cd docker\floci; docker compose up -d; cd ..\..                      # Floci, see docs/Floci Setup Guide.pdf
cd docker\aws-emulator; docker build -t aws-emulator .; cd ..\..    # AWS Emulator, see docs/AWS Emulator Setup Guide.pdf

.\.venv\Scripts\python.exe src\run_stage1_intake.py floci 50                # or aws-emulator
.\.venv\Scripts\python.exe src\run_stage2_triage.py floci rule 100          # backends: rule | bedrock
.\.venv\Scripts\python.exe src\service_check.py                     # which services work on each emulator
.\.venv\Scripts\python.exe -m pytest                                 # tests run on each emulator that is running
```

## Layout
| Path | Purpose |
|---|---|
| `src/emulator_config.py` | connection settings for each emulator |
| `src/synthetic_patients.py`, `src/challenge_set.py` | synthetic messages with hidden urgency labels |
| `src/message_intake.py`, `src/run_stage1_intake.py` | Stage 1: storage and its runner |
| `src/triage_backends.py`, `src/triage_workflow.py`, `src/run_stage2_triage.py` | Stage 2: triage backends, workflow and runner |
| `src/triage_scoring.py` | scoring, including the under-triage rate |
| `src/service_check.py` | service-by-service check of each emulator |
| `src/run_metadata.py`, `src/structured_logging.py` | result metadata and structured logging |
| `src/s3_example.py` | minimal S3 example |
| `tests/` | pytest suite (`test_stage1_intake.py`, `test_stage2_triage.py`) |
| `docker/` | Floci compose file and the AWS Emulator Dockerfile |
| `docs/` | the two setup guides, as PDF |
| `reports/` | results as JSON (`service-check-results.json`, `triage-results-*.json`, `run-history.jsonl`) and two summary PDFs |

## Design principles
- One code path for both emulators, so comparisons are fair.
- Idempotent: running anything twice gives the same result.
- Ground truth stays hidden: the system never sees the true urgency, which is used only for scoring.
- Measured claims only: every number comes from a recorded run, and limits are stated.
- Safety by design: unsure cases go to the more urgent level, and a failed model call is flagged for human review.

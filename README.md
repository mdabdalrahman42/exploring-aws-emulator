# Exploring the AWS Emulator

Research project (USC Viterbi): setting up Amazon's AWS Emulator, comparing it with Floci, and building a
healthcare messaging demo that runs entirely on a laptop on top of both.

> All data is synthetic. No real patients, names or medical records appear anywhere in this project.
> This is a research prototype, not medical software.

Tested on Windows 11 with Docker Desktop 4.103.0 and Python 3.10.9.

## What I found so far
- Both emulators passed a basic create, use and delete check for 12 services (SQS, SNS, DynamoDB, EventBridge, Step Functions, Lambda, Bedrock, API Gateway, CloudWatch Logs, Secrets Manager and Cognito).
- Neither emulator runs a real AI model. Bedrock calls work, but only return placeholder text.
- The rule-based urgency rating scored 98% on generated messages and 88% on a separate set of 24 messages, where 3 were rated less urgent than they should be.

Details are in [Service Check Summary](reports/Service%20Check%20Summary.pdf) and [Triage Results Summary](reports/Triage%20Results%20Summary.pdf).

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
Requires Docker Desktop (engine running) and Python 3.10 or newer. The setup guides explain each step:
[Floci Setup Guide](docs/Floci%20Setup%20Guide.pdf) and [AWS Emulator Setup Guide](docs/AWS%20Emulator%20Setup%20Guide.pdf).

```powershell
# 1. Python environment
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

# 2. Start Floci
cd docker\floci
docker compose up -d
cd ..\..

# 3. Build and start the AWS Emulator
cd docker\aws-emulator
docker build -t aws-emulator .
cd ..\..
New-Item -ItemType Directory -Force "$env:USERPROFILE\.aws\emulator"
docker run -d --rm --name aws-emulator -e EMULATOR_TELEMETRY=off --memory=2g --memory-swap=2g `
  -p "127.0.0.1:9297:9297" -v "$env:USERPROFILE\.aws\emulator:/home/emulator/.aws/emulator" aws-emulator -p 9297

# 4. Run the stages, the service check and the tests
.\.venv\Scripts\python.exe src\run_stage1_intake.py floci 50          # or aws-emulator
.\.venv\Scripts\python.exe src\run_stage2_triage.py floci rule 100    # backends: rule | bedrock
.\.venv\Scripts\python.exe src\service_check.py                       # which services work on each emulator
.\.venv\Scripts\python.exe -m pytest                                  # runs on each emulator that is running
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

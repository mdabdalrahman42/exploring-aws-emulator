"""Check which AWS services work on each emulator with a short create/use/delete flow per service.

Usage: python src/service_check.py [floci] [aws-emulator]   (default: both)
Writes reports/service-check-results.json.
"""
from __future__ import annotations

import io
import json
import sys
import time
import uuid
import zipfile
from pathlib import Path
from typing import Callable

from botocore.exceptions import ClientError

import run_metadata
from emulator_config import EMULATORS, make_client

REPORT = Path(__file__).resolve().parent.parent / "reports" / "service-check-results.json"
ROLE = "arn:aws:iam::000000000000:role/check-role"
NAME = f"check-{uuid.uuid4().hex[:6]}"
NOTE_KEYS = ("table_active_s", "function_active_s", "reply")

Step = tuple[str, Callable]  # (step name, function(client, state))
Check = tuple[list[Step], Callable | None]  # (steps, cleanup(client, state))


def expect(condition, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def wait_until(check: Callable[[], bool], message: str, state: dict, key: str, timeout: float = 60) -> None:
    """Poll until `check()` is true; real AWS also needs this for new tables and functions."""
    start = time.time()
    while time.time() - start < timeout:
        if check():
            state[key] = round(time.time() - start, 1)
            return
        time.sleep(0.5)
    raise AssertionError(f"{message} after {timeout}s")


def sqs() -> Check:
    def receive(c, s):
        expect(c.receive_message(QueueUrl=s["url"], WaitTimeSeconds=1).get("Messages"), "message not received")

    return [
        ("create queue", lambda c, s: s.update(url=c.create_queue(QueueName=NAME)["QueueUrl"])),
        ("send message", lambda c, s: c.send_message(QueueUrl=s["url"], MessageBody="hi")),
        ("receive message", receive),
    ], lambda c, s: c.delete_queue(QueueUrl=s["url"])


def sns() -> Check:
    return [
        ("create topic", lambda c, s: s.update(arn=c.create_topic(Name=NAME)["TopicArn"])),
        ("publish", lambda c, s: c.publish(TopicArn=s["arn"], Message="hi")),
    ], lambda c, s: c.delete_topic(TopicArn=s["arn"])


def dynamodb() -> Check:
    def create(c, s):
        c.create_table(TableName=NAME, KeySchema=[{"AttributeName": "id", "KeyType": "HASH"}],
                       AttributeDefinitions=[{"AttributeName": "id", "AttributeType": "S"}], BillingMode="PAY_PER_REQUEST")

    def wait_active(c, s):
        wait_until(lambda: c.describe_table(TableName=NAME)["Table"]["TableStatus"] == "ACTIVE",
                   "table never ACTIVE", s, "table_active_s")

    def get(c, s):
        expect(c.get_item(TableName=NAME, Key={"id": {"S": "1"}}).get("Item"), "item not found")

    return [
        ("create table", create),
        ("wait for ACTIVE", wait_active),
        ("put item", lambda c, s: c.put_item(TableName=NAME, Item={"id": {"S": "1"}, "v": {"S": "x"}})),
        ("get item", get),
    ], lambda c, s: c.delete_table(TableName=NAME)


def eventbridge() -> Check:
    def put_events(c, s):
        entry = {"Source": "check", "DetailType": "t", "Detail": "{}", "EventBusName": NAME}
        expect(c.put_events(Entries=[entry])["FailedEntryCount"] == 0, "entry failed")

    def cleanup(c, s):
        c.delete_rule(Name=NAME, EventBusName=NAME)
        c.delete_event_bus(Name=NAME)

    return [
        ("create bus", lambda c, s: c.create_event_bus(Name=NAME)),
        ("put rule", lambda c, s: c.put_rule(Name=NAME, EventBusName=NAME, EventPattern=json.dumps({"source": ["check"]}))),
        ("put events", put_events),
    ], cleanup


def step_functions() -> Check:
    definition = json.dumps({"StartAt": "P", "States": {"P": {"Type": "Pass", "Result": "done", "End": True}}})

    def succeeds(c, s):
        for _ in range(20):
            status = c.describe_execution(executionArn=s["exec"])["status"]
            if status != "RUNNING":
                expect(status == "SUCCEEDED", f"status {status}")
                return
            time.sleep(0.5)
        raise AssertionError("execution still RUNNING after 10 s")

    return [
        ("create state machine", lambda c, s: s.update(sm=c.create_state_machine(name=NAME, definition=definition, roleArn=ROLE)["stateMachineArn"])),
        ("start execution", lambda c, s: s.update(exec=c.start_execution(stateMachineArn=s["sm"])["executionArn"])),
        ("execution succeeds", succeeds),
    ], lambda c, s: c.delete_state_machine(stateMachineArn=s["sm"])


def lambda_function() -> Check:
    def package() -> bytes:
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("h.py", "def handler(event, context):\n    return {'ok': True, 'echo': event}\n")
        return buffer.getvalue()

    def create(c, s):
        c.create_function(FunctionName=NAME, Runtime="python3.12", Role=ROLE, Handler="h.handler", Code={"ZipFile": package()})

    def wait_active(c, s):
        wait_until(lambda: c.get_function_configuration(FunctionName=NAME).get("State", "Active") == "Active",
                   "function never Active", s, "function_active_s")

    def invoke(c, s):
        reply = c.invoke(FunctionName=NAME, Payload=json.dumps({"a": 1}).encode())
        output = json.loads(reply["Payload"].read())
        expect(output.get("ok") is True, f"unexpected output {output}")

    return [("create function", create), ("wait for Active", wait_active), ("invoke function", invoke)], \
        lambda c, s: c.delete_function(FunctionName=NAME)


def bedrock_control() -> Check:
    return [("list foundation models", lambda c, s: c.list_foundation_models())], None


def bedrock_runtime() -> Check:
    def converse(c, s):
        reply = c.converse(modelId="anthropic.claude-3-haiku-20240307-v1:0",
                           messages=[{"role": "user", "content": [{"text": "Say hi"}]}])
        text = reply["output"]["message"]["content"][0].get("text")
        expect(text is not None, "no text in reply")
        s["reply"] = text

    return [("converse", converse)], None


def api_gateway() -> Check:
    return [
        ("create rest api", lambda c, s: s.update(id=c.create_rest_api(name=NAME)["id"])),
        ("get resources", lambda c, s: c.get_resources(restApiId=s["id"])),
    ], lambda c, s: c.delete_rest_api(restApiId=s["id"])


def cloudwatch_logs() -> Check:
    group = f"/check/{NAME}"
    event = lambda: [{"timestamp": int(time.time() * 1000), "message": "hi"}]  # noqa: E731
    return [
        ("create log group", lambda c, s: c.create_log_group(logGroupName=group)),
        ("create stream", lambda c, s: c.create_log_stream(logGroupName=group, logStreamName="s")),
        ("put log events", lambda c, s: c.put_log_events(logGroupName=group, logStreamName="s", logEvents=event())),
    ], lambda c, s: c.delete_log_group(logGroupName=group)


def secrets_manager() -> Check:
    def get(c, s):
        expect(c.get_secret_value(SecretId=NAME)["SecretString"] == "shh", "wrong value")

    return [
        ("create secret", lambda c, s: c.create_secret(Name=NAME, SecretString="shh")),
        ("get secret", get),
    ], lambda c, s: c.delete_secret(SecretId=NAME, ForceDeleteWithoutRecovery=True)


def cognito() -> Check:
    return [
        ("create user pool", lambda c, s: s.update(id=c.create_user_pool(PoolName=NAME)["UserPool"]["Id"])),
        ("create client", lambda c, s: c.create_user_pool_client(UserPoolId=s["id"], ClientName="c")),
    ], lambda c, s: c.delete_user_pool(UserPoolId=s["id"])


# (label shown in reports, boto3 service name, check)
CHECKS = [
    ("SQS", "sqs", sqs), ("SNS", "sns", sns), ("DynamoDB", "dynamodb", dynamodb),
    ("EventBridge", "events", eventbridge), ("Step Functions", "stepfunctions", step_functions),
    ("Lambda", "lambda", lambda_function), ("Bedrock (control)", "bedrock", bedrock_control),
    ("Bedrock Runtime", "bedrock-runtime", bedrock_runtime), ("API Gateway", "apigateway", api_gateway),
    ("CloudWatch Logs", "logs", cloudwatch_logs), ("Secrets Manager", "secretsmanager", secrets_manager),
    ("Cognito", "cognito-idp", cognito),
]


def describe_error(e: Exception) -> str:
    if isinstance(e, ClientError):
        error, status = e.response.get("Error", {}), e.response.get("ResponseMetadata", {}).get("HTTPStatusCode", "?")
        return f"{error.get('Code', '?')} (HTTP {status}) {error.get('Message', '')[:80]}".strip()
    return f"{type(e).__name__}: {str(e)[:100]}"


def run_check(service: str, check: Callable[[], Check], emulator: str) -> tuple[str, str, float]:
    """Run one check. Returns (PASS | PARTIAL | FAIL, detail, seconds)."""
    start = time.time()
    client = make_client(service, emulator, fast_fail=True)
    steps, cleanup = check()
    state, done, failure = {}, [], None
    for name, step in steps:
        try:
            step(client, state)
            done.append(name)
        except Exception as e:  # every failure is recorded, none stops the run
            failure = f"'{name}' -> {describe_error(e)}"
            break
    if cleanup and done:
        try:
            cleanup(client, state)
        except Exception:  # trouble while cleaning up is not a check failure
            pass

    seconds = time.time() - start
    progress = f"{len(done)}/{len(steps)} steps"
    if failure is None:
        notes = "".join(f"; {k}={v}" for k, v in state.items() if k in NOTE_KEYS)
        return "PASS", progress + notes, seconds
    return ("PARTIAL" if done else "FAIL"), f"{progress}; failed at {failure}", seconds


def main() -> None:
    chosen = [a for a in sys.argv[1:] if a in EMULATORS] or list(EMULATORS)
    results: dict[str, dict] = {}
    for emulator in chosen:
        print(f"\n=== Probing {emulator} ===")
        results[emulator] = {}
        for label, service, check in CHECKS:
            status, detail, seconds = run_check(service, check, emulator)
            results[emulator][label] = {"status": status, "detail": detail, "seconds": round(seconds, 2)}
            print(f"  {status:8} {label:18} {seconds:5.1f}s  {detail}")

    document = {
        "kind": "service-check",
        "meta": run_metadata.collect(),
        "legend": "One short create/use/delete flow per service. PASS = all steps worked, PARTIAL = some steps worked, FAIL = first step failed.",
        "services": [label for label, _, _ in CHECKS],
        "emulators": chosen,
        "results": results,
    }
    REPORT.write_text(json.dumps(document, indent=2), encoding="utf-8")
    print(f"\nSaved: {REPORT}")


if __name__ == "__main__":
    main()

"""Stage 1: store each patient message in S3 and index it in DynamoDB with a status field."""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone

from botocore.exceptions import ClientError

from emulator_config import make_client
from structured_logging import get_logger
from synthetic_patients import SyntheticMessage

logger = get_logger("ingest")

DEFAULT_BUCKET = "hospital-intake"
DEFAULT_TABLE = "hospital-messages"
STATUS_RECEIVED = "RECEIVED"


class IntakeStore:
    """Intake storage on one emulator; the same code runs on Floci and the AWS Emulator."""

    def __init__(self, emulator: str, bucket: str = DEFAULT_BUCKET, table: str = DEFAULT_TABLE):
        self.emulator = emulator
        self.bucket = bucket
        self.table = table
        self.s3 = make_client("s3", emulator)
        self.ddb = make_client("dynamodb", emulator)

    def ensure_resources(self, timeout_s: float = 60.0) -> None:
        """Create the bucket and table if missing, then wait until the table is ACTIVE."""
        if self.bucket not in {b["Name"] for b in self.s3.list_buckets()["Buckets"]}:
            self.s3.create_bucket(Bucket=self.bucket)
            logger.info("bucket_created", extra={"emulator": self.emulator, "bucket": self.bucket})

        try:
            self.ddb.create_table(
                TableName=self.table,
                KeySchema=[{"AttributeName": "message_id", "KeyType": "HASH"}],
                AttributeDefinitions=[{"AttributeName": "message_id", "AttributeType": "S"}],
                BillingMode="PAY_PER_REQUEST",
            )
            logger.info("table_created", extra={"emulator": self.emulator, "table": self.table})
        except ClientError as e:
            if e.response["Error"]["Code"] != "ResourceInUseException":
                raise

        start = time.monotonic()
        while self.ddb.describe_table(TableName=self.table)["Table"]["TableStatus"] != "ACTIVE":
            if time.monotonic() - start > timeout_s:
                raise TimeoutError(f"table {self.table} not ACTIVE after {timeout_s}s")
            time.sleep(0.25)

    def delete_resources(self) -> None:
        """Remove the bucket (with its objects) and the table; missing resources are ignored."""
        try:
            for page in self.s3.get_paginator("list_objects_v2").paginate(Bucket=self.bucket):
                for obj in page.get("Contents", []):
                    self.s3.delete_object(Bucket=self.bucket, Key=obj["Key"])
            self.s3.delete_bucket(Bucket=self.bucket)
        except ClientError:
            pass
        try:
            self.ddb.delete_table(TableName=self.table)
        except ClientError:
            pass

    @staticmethod
    def s3_key(message_id: str) -> str:
        return f"messages/{message_id}.json"

    def ingest(self, msg: SyntheticMessage) -> None:
        """Store one message without its ground-truth label; safe to repeat."""
        received_at = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
        key = self.s3_key(msg.message_id)
        document = {**msg.to_public_dict(), "received_at": received_at}

        # S3 first, so the index row never points at a missing document.
        self.s3.put_object(Bucket=self.bucket, Key=key, Body=json.dumps(document).encode(), ContentType="application/json")
        try:
            # Conditional put: an existing row (possibly already triaged) must not be reset.
            self.ddb.put_item(
                TableName=self.table,
                Item={
                    "message_id": {"S": msg.message_id},
                    "patient_id": {"S": msg.patient_id},
                    "received_at": {"S": received_at},
                    "s3_key": {"S": key},
                    "status": {"S": STATUS_RECEIVED},
                },
                ConditionExpression="attribute_not_exists(message_id)",
            )
        except ClientError as e:
            if e.response["Error"]["Code"] != "ConditionalCheckFailedException":
                raise

    def get_document(self, message_id: str) -> dict:
        body = self.s3.get_object(Bucket=self.bucket, Key=self.s3_key(message_id))["Body"].read()
        return json.loads(body)

    def get_index_row(self, message_id: str) -> dict | None:
        item = self.ddb.get_item(TableName=self.table, Key={"message_id": {"S": message_id}}).get("Item")
        # DynamoDB tags every value with its type, e.g. {"S": "text"}; unwrap it.
        return {k: next(iter(v.values())) for k, v in item.items()} if item else None

    def count_indexed(self) -> int:
        total, kwargs = 0, {}
        while True:
            page = self.ddb.scan(TableName=self.table, Select="COUNT", **kwargs)
            total += page["Count"]
            if "LastEvaluatedKey" not in page:
                return total
            kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]

    def verify(self, messages: list[SyntheticMessage]) -> list[str]:
        """Check each message in S3 and DynamoDB. Returns a list of problems (empty if all is well)."""
        problems = []
        for m in messages:
            row = self.get_index_row(m.message_id)
            if row is None:
                problems.append(f"{m.message_id}: missing from DynamoDB")
                continue
            if row["status"] != STATUS_RECEIVED or row["patient_id"] != m.patient_id:
                problems.append(f"{m.message_id}: wrong index row {row}")
            try:
                doc = self.get_document(m.message_id)
            except ClientError as e:
                problems.append(f"{m.message_id}: missing from S3 ({e.response['Error']['Code']})")
                continue
            if doc["text"] != m.text or "true_urgency" in doc:
                problems.append(f"{m.message_id}: S3 document wrong or leaks ground truth")
        return problems

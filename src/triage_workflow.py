"""Stage 2 workflow: triage every RECEIVED message once and record the result in DynamoDB."""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import datetime, timezone

from botocore.exceptions import ClientError

from message_intake import IntakeStore, STATUS_RECEIVED
from structured_logging import get_logger
from triage_backends import TriageBackend, TriageResult

logger = get_logger("triage_workflow")
STATUS_TRIAGED = "TRIAGED"


@dataclass
class StageRun:
    triaged: int = 0
    skipped: int = 0  # already triaged by someone else
    results: dict[str, TriageResult] = field(default_factory=dict)
    latency_ms: list[float] = field(default_factory=list)


class TriageStage:
    def __init__(self, store: IntakeStore, backend: TriageBackend):
        self.store = store
        self.backend = backend

    def pending_ids(self) -> list[str]:
        """IDs of messages whose status is still RECEIVED."""
        ids, kwargs = [], {}
        while True:
            page = self.store.ddb.scan(
                TableName=self.store.table,
                FilterExpression="#s = :recv",
                ExpressionAttributeNames={"#s": "status"},
                ExpressionAttributeValues={":recv": {"S": STATUS_RECEIVED}},
                ProjectionExpression="message_id",
                **kwargs,
            )
            ids += [item["message_id"]["S"] for item in page["Items"]]
            if "LastEvaluatedKey" not in page:
                return sorted(ids)
            kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]

    def run(self) -> StageRun:
        stats = StageRun()
        for message_id in self.pending_ids():
            document = self.store.get_document(message_id)
            public = {k: document[k] for k in ("text", "age", "sex")}

            start = time.perf_counter()
            result = self.backend.classify(public)
            stats.latency_ms.append((time.perf_counter() - start) * 1000)

            try:
                # Conditional update: a message already triaged is never triaged twice.
                self.store.ddb.update_item(
                    TableName=self.store.table,
                    Key={"message_id": {"S": message_id}},
                    UpdateExpression="SET #s = :done, urgency = :u, rationale = :r, triage_backend = :b, "
                                     "fallback = :f, triaged_at = :t",
                    ConditionExpression="#s = :recv",
                    ExpressionAttributeNames={"#s": "status"},
                    ExpressionAttributeValues={
                        ":recv": {"S": STATUS_RECEIVED},
                        ":done": {"S": STATUS_TRIAGED},
                        ":u": {"S": result.urgency},
                        ":r": {"S": result.rationale},
                        ":b": {"S": result.backend},
                        ":f": {"BOOL": result.fallback},
                        ":t": {"S": datetime.now(timezone.utc).isoformat(timespec="milliseconds")},
                    },
                )
            except ClientError as e:
                if e.response["Error"]["Code"] != "ConditionalCheckFailedException":
                    raise
                stats.skipped += 1
                continue

            stats.triaged += 1
            stats.results[message_id] = result
            logger.info("message_triaged", extra={"message_id": message_id, "urgency": result.urgency,
                                                  "backend": result.backend, "fallback": result.fallback})
        return stats

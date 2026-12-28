"""Stage 2 on one emulator with one triage backend, scored on two message sets.

Usage: python src/run_stage2_triage.py <floci|aws-emulator> <rule|bedrock> [count=100]
Writes reports/triage-results-<emulator>-<backend>.json and appends a line to reports/run-history.jsonl.
"""
from __future__ import annotations

import json
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import run_metadata
from challenge_set import challenge_messages
from emulator_config import EMULATORS, make_client
from triage_scoring import evaluate, summary_line
from message_intake import IntakeStore
from synthetic_patients import generate_messages
from triage_backends import BedrockBackend, RuleBasedBackend
from triage_workflow import TriageStage

REPORTS = Path(__file__).resolve().parent.parent / "reports"
SCORE_KEYS = ("accuracy", "under_triage_rate", "over_triage_rate", "fallback_rate", "emergency_recall")


def make_backend(kind: str, emulator: str):
    if kind == "rule":
        return RuleBasedBackend()
    return BedrockBackend(make_client("bedrock-runtime", emulator))


def main(argv: list[str]) -> int:
    if len(argv) < 2 or argv[0] not in EMULATORS or argv[1] not in ("rule", "bedrock"):
        print(f"Usage: run_stage2_triage.py <{'|'.join(EMULATORS)}> <rule|bedrock> [count=100]")
        return 2
    emulator, kind = argv[0], argv[1]
    count = int(argv[2]) if len(argv) > 2 else 100

    backend = make_backend(kind, emulator)
    store = IntakeStore(emulator, bucket=f"hospital-intake-s2-{kind}", table=f"hospital-messages-s2-{kind}")
    store.delete_resources()  # every run starts from empty resources
    store.ensure_resources()

    messages = generate_messages(count)
    truth = {m.message_id: m.true_urgency for m in messages}
    for message in messages:
        store.ingest(message)
    assert not store.verify(messages), "Stage 1 verification failed before triage"

    stage = TriageStage(store, backend)
    start = time.perf_counter()
    first = stage.run()
    total_s = time.perf_counter() - start
    second = stage.run()  # must triage nothing: the stage is idempotent

    generator_metrics = evaluate((truth[mid], result) for mid, result in first.results.items())
    challenge = [(truth_label, backend.classify(msg)) for msg, truth_label in challenge_messages()]
    challenge_metrics = evaluate(challenge)
    store.delete_resources()

    classify_ms = round(statistics.median(first.latency_ms), 2) if first.latency_ms else None
    misses = [
        {"text": msg["text"], "truth": truth_label, "predicted": result.urgency, "rationale": result.rationale, "fallback": result.fallback}
        for (msg, truth_label), (_, result) in zip(challenge_messages(), challenge) if result.urgency != truth_label
    ]

    detail = {
        "kind": "stage2-triage", "meta": run_metadata.collect(), "emulator": emulator, "backend": kind,
        "messages": count, "triaged": first.triaged, "second_run_triaged": second.triaged,
        "pipeline_total_s": round(total_s, 2), "classify_ms_median": classify_ms,
        "generator_messages": generator_metrics, "challenge_set": challenge_metrics, "challenge_misses": misses,
    }
    (REPORTS / f"triage-results-{emulator}-{kind}.json").write_text(json.dumps(detail, indent=2), encoding="utf-8")

    run_line = {
        "stage": 2, "emulator": emulator, "backend": kind, "when": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "messages": count, "triaged": first.triaged, "second_run_triaged": second.triaged,
        "total_s": round(total_s, 2), "classify_ms_median": classify_ms,
        "pipeline": {k: generator_metrics[k] for k in SCORE_KEYS},
        "challenge": {k: challenge_metrics[k] for k in SCORE_KEYS},
    }
    with (REPORTS / "run-history.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(run_line) + "\n")

    print(f"\nStage 2 [{kind}] on {emulator}")
    print(f"  triaged {first.triaged}, second run triaged {second.triaged}, {total_s:.2f}s, median classify {classify_ms} ms")
    print("  generator :", summary_line(generator_metrics))
    print("  challenge :", summary_line(challenge_metrics))
    for miss in misses[:5]:
        print(f"    MISS truth={miss['truth']:9} got={miss['predicted']:9} | {miss['text'][:70]}")
    return 0 if second.triaged == 0 and first.triaged == count else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

"""Stage 1 on one emulator: ingest N synthetic messages, verify them, record timings.

Usage: python src/run_stage1_intake.py <floci|aws-emulator> [count=50]
Appends one JSON line to reports/run-history.jsonl. Exit code 0 means everything verified.
"""
from __future__ import annotations

import json
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from emulator_config import EMULATORS
from message_intake import IntakeStore
from synthetic_patients import generate_messages

RUNS_FILE = Path(__file__).resolve().parent.parent / "reports" / "run-history.jsonl"


def main(argv: list[str]) -> int:
    if not argv or argv[0] not in EMULATORS:
        print(f"Usage: run_stage1_intake.py <{'|'.join(EMULATORS)}> [count=50]")
        return 2
    emulator = argv[0]
    count = int(argv[1]) if len(argv) > 1 else 50

    store = IntakeStore(emulator)
    start = time.perf_counter()
    store.ensure_resources()
    setup_s = time.perf_counter() - start

    messages = generate_messages(count)
    per_message_ms = []
    start = time.perf_counter()
    for message in messages:
        began = time.perf_counter()
        store.ingest(message)
        per_message_ms.append((time.perf_counter() - began) * 1000)
    ingest_s = time.perf_counter() - start

    problems = store.verify(messages)
    indexed = store.count_indexed()
    ok = not problems and indexed >= count

    result = {
        "stage": 1, "emulator": emulator, "when": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "messages": count, "ok": ok, "problems": len(problems), "indexed_rows": indexed,
        "setup_s": round(setup_s, 2), "ingest_total_s": round(ingest_s, 2),
        "per_message_ms_median": round(statistics.median(per_message_ms), 1) if per_message_ms else None,
        "per_message_ms_p95": round(sorted(per_message_ms)[int(0.95 * (len(per_message_ms) - 1))], 1) if per_message_ms else None,
    }
    with RUNS_FILE.open("a", encoding="utf-8") as f:
        f.write(json.dumps(result) + "\n")

    print(f"\nStage 1 on {emulator}: {'PASS' if ok else 'FAIL'}")
    for key in ("messages", "indexed_rows", "problems", "setup_s", "ingest_total_s", "per_message_ms_median", "per_message_ms_p95"):
        print(f"  {key:24} {result[key]}")
    for problem in problems[:10]:
        print("  PROBLEM:", problem)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

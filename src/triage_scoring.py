"""Score triage predictions against the hidden ground truth.

Under-triage (rated less urgent than the truth) is reported separately because it is the dangerous error.
"""
from __future__ import annotations

from typing import Iterable

from synthetic_patients import URGENCY_LEVELS
from triage_backends import RANK, TriageResult


def evaluate(pairs: Iterable[tuple[str, TriageResult]]) -> dict:
    """Metrics for (true_urgency, TriageResult) pairs, including the confusion matrix."""
    pairs = list(pairs)
    n = len(pairs)
    confusion = {t: {p: 0 for p in URGENCY_LEVELS} for t in URGENCY_LEVELS}
    correct = under = over = fallback = 0
    for truth, result in pairs:
        confusion[truth][result.urgency] += 1
        correct += truth == result.urgency
        under += RANK[result.urgency] < RANK[truth]
        over += RANK[result.urgency] > RANK[truth]
        fallback += result.fallback

    emergencies = sum(confusion["emergency"].values())
    return {
        "n": n,
        "accuracy": correct / n if n else 0.0,
        "under_triage_rate": under / n if n else 0.0,
        "over_triage_rate": over / n if n else 0.0,
        "fallback_rate": fallback / n if n else 0.0,
        "emergency_recall": confusion["emergency"]["emergency"] / emergencies if emergencies else None,
        "under_triage_count": under,
        "confusion": confusion,
    }


def summary_line(m: dict) -> str:
    recall = "n/a" if m["emergency_recall"] is None else f"{m['emergency_recall']:.0%}"
    return (f"n={m['n']}  accuracy={m['accuracy']:.0%}  under-triage={m['under_triage_rate']:.0%} "
            f"({m['under_triage_count']})  over-triage={m['over_triage_rate']:.0%}  "
            f"emergency-recall={recall}  fallback={m['fallback_rate']:.0%}")

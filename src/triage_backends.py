"""Stage 2: triage backends that rate how urgent a patient message is.

Backends see only the public message (text, age, sex). Rules are illustrative, not clinical guidance.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Mapping, Protocol

from structured_logging import get_logger
from synthetic_patients import URGENCY_LEVELS

logger = get_logger("triage")
RANK = {level: i for i, level in enumerate(URGENCY_LEVELS)}


@dataclass(frozen=True)
class TriageResult:
    urgency: str
    rationale: str
    backend: str
    fallback: bool = False  # True when the backend could not decide and a human must review


class TriageBackend(Protocol):
    name: str

    def classify(self, message: Mapping[str, Any]) -> TriageResult: ...


def _r(pattern: str) -> re.Pattern:
    return re.compile(pattern, re.IGNORECASE)


_FEVER = r"(?<!hay )(fever|feverish|temperature)"

# (level, label, pattern). The most urgent non-negated match wins.
_RULES: list[tuple[str, str, re.Pattern]] = [
    ("emergency", "chest pain/pressure", _r(r"chest (pain|pressure|tightness|discomfort)")),
    ("emergency", "stroke sign (face droop)", _r(r"(face|facial)( is)? (droop|drooping|sagging)|droop(ing)? (on )?one side")),
    ("emergency", "speech problem", _r(r"slurred|garbled|trouble speaking|can'?t speak|cannot speak")),
    ("emergency", "airway swelling", _r(r"throat (is |was |feels? )?(clos|tight)|(lips?|tongue) (are |is |was |feel )?(swell|swollen)|swelling (of |in )?(my |his |her )?(lips?|tongue|throat)")),
    ("emergency", "severe allergic reaction", _r(r"severe allergic|anaphyla")),
    ("emergency", "cannot breathe", _r(r"can'?t breathe|cannot breathe|not breathing|struggling to breathe|gasping|breathing (very )?slowly")),
    ("emergency", "collapse/unresponsive", _r(r"unresponsive|not responding|collaps|passed out|unconscious")),
    ("emergency", "overdose/poisoning", _r(r"overdos|too many (of my )?(pills|tablets)|(swallowed|took|ate|drank)[^.]{0,20}(bottle|handful) of|poison")),
    ("emergency", "self-harm", _r(r"suicid|kill myself|end(ing)? my (own )?life|want to die")),
    ("emergency", "severe bleeding", _r(r"(severe|heavy|uncontrolled) bleeding|won'?t stop bleeding|(coughing|vomiting|throwing) (up )?blood")),
    ("emergency", "seizure", _r(r"seizure|convuls")),
    ("emergency", "worst headache of life", _r(r"worst headache of my life|thunderclap")),
    ("urgent", "high fever", _r(r"fever of (39|40|41)|(temperature|temp)( of| is| at)? ?(39|40|41)|high fever")),
    ("urgent", "severe pain", _r(r"(severe|terrible|excruciating|unbearable|intense)( \w+){0,3} pain")),
    ("urgent", "cannot keep fluids down", _r(r"(can'?t|cannot|unable to) (even )?keep [\w ]{0,15}down|persistent vomiting|(can'?t|cannot) stop (vomiting|throwing up)")),
    ("urgent", "breathing difficulty", _r(r"short(ness)? of breath|difficulty breathing|trouble breathing|hard (time )?(to breathe|breathing|catching my breath)|catch(ing)? my breath|wheez")),
    ("urgent", "possible fracture", _r(r"\b(broke|broken|fracture[d]?)\b(?! out)|(can'?t|cannot|unable to) (put|bear) (any )?weight")),
    ("urgent", "blood in urine/stool", _r(r"blood in (my |the )?(urine|stool|stools)|bloody (urine|stool)|black stools?")),
    ("urgent", "rapid worsening", _r(r"(sudden|rapid)(ly)? (worsen|worse|deteriorat)|getting (much )?worse (each|every) day")),
    ("urgent", "dehydration/weakness", _r(r"dehydrat|very weak|extremely weak")),
    ("soon", "symptoms reported", _r(_FEVER + r"|sore throat|rash|swollen|swelling|headache|burning|stinging|infection|dizz|vomit|nausea|cough|diarrh|\bpain|aching|\bache\b|sprain|spreading")),
    ("routine", "administrative/mild request", _r(r"refill|renew|prescription|schedule|appointment|\bbook\b|check-?up|physical|lab results|test results|copy of|record|question|vitamin|allerg|hay fever|asking|paperwork|cholesterol|download")),
]

_NEGATION = re.compile(r"\b(no|not|without|denies|denied|never|isn't|aren't|free of)\b[^.;!?]*$", re.IGNORECASE)


def _negated(text: str, start: int) -> bool:
    """True if the match at `start` sits in a clause opened by a negation, e.g. 'no fever'."""
    clause = re.split(r"[.;!?,]", text[max(0, start - 40):start])[-1]
    return bool(_NEGATION.search(clause))


def _has_active_match(text: str, pattern: re.Pattern) -> bool:
    return any(not _negated(text, m.start()) for m in pattern.finditer(text))


class RuleBasedBackend:
    """Keyword rules with negation handling; unsure cases go to the more urgent level."""

    name = "rule-based"

    def classify(self, message: Mapping[str, Any]) -> TriageResult:
        text = str(message.get("text", ""))
        hits: dict[str, list[str]] = {}
        for level, label, pattern in _RULES:
            if _has_active_match(text, pattern):
                hits.setdefault(level, []).append(label)

        if not hits:
            return TriageResult("soon", "no rule matched; defaulting to 'soon' (safe side)", self.name)

        level = max(hits, key=RANK.__getitem__)
        rationale = ", ".join(hits[level])

        # Illustrative extra caution: fever at age 2 or younger, or 75 or older.
        age = message.get("age")
        if level in ("routine", "soon") and isinstance(age, int) and (age <= 2 or age >= 75):
            if _has_active_match(text, re.compile(_FEVER, re.IGNORECASE)):
                level, rationale = "urgent", f"{rationale}; fever at age {age} (escalated)"
        return TriageResult(level, rationale, self.name)


DEFAULT_MODEL_ID = "anthropic.claude-3-haiku-20240307-v1:0"

_SYSTEM_PROMPT = (
    "You are a clinical triage assistant for a research prototype using synthetic data. "
    "Classify the urgency of the patient message as exactly one of: routine, soon, urgent, emergency. "
    "When in doubt, choose the MORE urgent level. "
    'Reply with ONLY a JSON object: {"urgency": "<level>", "rationale": "<one short sentence>"}.'
)


def parse_model_reply(text: str) -> tuple[str, str] | None:
    """Extract (urgency, rationale) from a model reply, or None if the reply cannot be trusted."""
    decoder = json.JSONDecoder()
    for i, ch in enumerate(text or ""):
        if ch != "{":
            continue
        try:
            obj, _ = decoder.raw_decode(text[i:])
        except ValueError:
            continue
        if not isinstance(obj, dict):
            continue
        urgency = str(obj.get("urgency", "")).strip().lower()
        if urgency in RANK:
            return urgency, str(obj.get("rationale", ""))[:300]
    return None


class BedrockBackend:
    """Asks a model through Bedrock Converse; on any failure it flags the message for human review."""

    name = "bedrock"

    def __init__(self, client, model_id: str = DEFAULT_MODEL_ID):
        self.client = client
        self.model_id = model_id

    def _needs_review(self, reason: str) -> TriageResult:
        return TriageResult("urgent", f"{reason}; needs human review", self.name, fallback=True)

    def classify(self, message: Mapping[str, Any]) -> TriageResult:
        prompt = f"Patient age {message.get('age')}, sex {message.get('sex')}.\nMessage: {message.get('text')}"
        try:
            reply = self.client.converse(
                modelId=self.model_id,
                system=[{"text": _SYSTEM_PROMPT}],
                messages=[{"role": "user", "content": [{"text": prompt}]}],
                inferenceConfig={"maxTokens": 200, "temperature": 0},
            )
            text = reply["output"]["message"]["content"][0].get("text", "")
        except Exception as e:  # any failure must fail safe, never crash the pipeline
            logger.warning("bedrock_call_failed", extra={"error": type(e).__name__})
            return self._needs_review(f"model call failed ({type(e).__name__})")

        parsed = parse_model_reply(text)
        if parsed is None:
            return self._needs_review("model reply was not a valid triage answer")
        return TriageResult(parsed[0], parsed[1], self.name)

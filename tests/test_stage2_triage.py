"""Stage 2 tests: triage rules, model-reply parsing, scoring, and the pipeline on each running emulator."""
import uuid

import pytest

from emulator_config import make_client
from triage_scoring import evaluate
from message_intake import IntakeStore
from synthetic_patients import generate_messages
from triage_backends import RANK, BedrockBackend, RuleBasedBackend, TriageResult, parse_model_reply
from triage_workflow import STATUS_TRIAGED, TriageStage

rules = RuleBasedBackend()


def classify(text, age=40):
    return rules.classify({"text": text, "age": age, "sex": "F"})


@pytest.mark.parametrize("text", [
    "Crushing chest pain spreading to my left arm, I am sweating.",
    "My face is drooping on one side and my speech is slurred.",
    "I took too many pills by accident and feel confused.",
    "Severe allergic reaction, my throat is closing.",
    "My father collapsed and is not responding.",
    "I want to kill myself.",
    "She is having a seizure.",
])
def test_red_flags_are_always_emergency(text):
    assert classify(text).urgency == "emergency"


def test_generator_emergencies_are_never_under_triaged():
    for m in generate_messages(40):
        if m.true_urgency == "emergency":
            assert rules.classify(m.to_public_dict()).urgency == "emergency", m.text


@pytest.mark.parametrize("text", [
    "No chest pain, I just have a mild runny nose.",
    "I do not have a fever, just wanted a refill of my prescription.",
])
def test_negation_does_not_trigger_alarm(text):
    assert RANK[classify(text).urgency] <= RANK["soon"]


def test_hay_fever_is_not_a_fever():
    assert classify("My hay fever is back, sneezing a lot.").urgency == "routine"


def test_unknown_text_defaults_to_soon_not_routine():
    result = classify("Hmm, something feels odd.")
    assert result.urgency == "soon" and "defaulting" in result.rationale


def test_fever_in_elderly_is_escalated():
    assert classify("Mild fever since yesterday.", age=82).urgency == "urgent"
    assert classify("Mild fever since yesterday.", age=30).urgency == "soon"


def test_rule_backend_ignores_ground_truth_field():
    message = {"text": "Mild fever since yesterday.", "age": 30, "sex": "F"}
    assert rules.classify(message) == rules.classify({**message, "true_urgency": "emergency"})


def test_parse_clean_json():
    assert parse_model_reply('{"urgency": "urgent", "rationale": "high fever"}') == ("urgent", "high fever")


def test_parse_json_inside_prose():
    reply = 'Sure! Here you go: {"urgency": "Emergency", "rationale": "x"} Hope that helps.'
    assert parse_model_reply(reply)[0] == "emergency"


@pytest.mark.parametrize("bad", ["", "no json here", '{"urgency": "very bad"}', '{"urgency": 5}', "[1, 2]", "{not json"])
def test_parse_rejects_untrustworthy_replies(bad):
    assert parse_model_reply(bad) is None


class FakeClient:
    def __init__(self, text=None, error=None):
        self.text, self.error = text, error

    def converse(self, **kwargs):
        if self.error:
            raise self.error
        return {"output": {"message": {"content": [{"text": self.text}]}}}


MESSAGE = {"text": "anything", "age": 30, "sex": "M"}


def test_bedrock_backend_uses_valid_model_answer():
    result = BedrockBackend(FakeClient('{"urgency": "soon", "rationale": "mild"}')).classify(MESSAGE)
    assert (result.urgency, result.fallback) == ("soon", False)


def test_bedrock_backend_falls_back_on_garbage():
    result = BedrockBackend(FakeClient("I cannot help with that.")).classify(MESSAGE)
    assert result.fallback and result.urgency == "urgent"


def test_bedrock_backend_falls_back_on_exception():
    result = BedrockBackend(FakeClient(error=RuntimeError("boom"))).classify(MESSAGE)
    assert result.fallback and result.urgency == "urgent"


def test_evaluate_counts_under_and_over_triage():
    def result(urgency):
        return TriageResult(urgency, "", "test")

    metrics = evaluate([("emergency", result("urgent")), ("routine", result("soon")),
                        ("soon", result("soon")), ("urgent", result("urgent"))])
    assert metrics["n"] == 4 and metrics["accuracy"] == 0.5
    assert metrics["under_triage_count"] == 1 and metrics["under_triage_rate"] == 0.25
    assert metrics["over_triage_rate"] == 0.25 and metrics["emergency_recall"] == 0.0


def test_evaluate_empty_is_safe():
    assert evaluate([])["n"] == 0


@pytest.fixture
def store(emulator):
    tag = uuid.uuid4().hex[:8]
    s = IntakeStore(emulator, bucket=f"test-intake-{tag}", table=f"test-messages-{tag}")
    s.ensure_resources()
    yield s
    s.delete_resources()


def test_pipeline_triages_everything_once(store):
    messages = generate_messages(12)
    for m in messages:
        store.ingest(m)
    stage = TriageStage(store, RuleBasedBackend())
    first, second = stage.run(), stage.run()
    assert first.triaged == 12 and second.triaged == 0
    row = store.get_index_row(messages[0].message_id)
    assert row["status"] == STATUS_TRIAGED and row["urgency"] in RANK
    assert row["triage_backend"] == "rule-based" and row["fallback"] is False


def test_reingest_does_not_reset_a_triaged_message(store):
    messages = generate_messages(3)
    for m in messages:
        store.ingest(m)
    TriageStage(store, RuleBasedBackend()).run()
    for m in messages:
        store.ingest(m)
    assert all(store.get_index_row(m.message_id)["status"] == STATUS_TRIAGED for m in messages)


def test_pipeline_with_emulator_bedrock_fails_safe(store, emulator):
    messages = generate_messages(4)
    for m in messages:
        store.ingest(m)
    run = TriageStage(store, BedrockBackend(make_client("bedrock-runtime", emulator))).run()
    assert run.triaged == 4
    assert all(r.fallback and r.urgency == "urgent" for r in run.results.values())
    assert store.get_index_row(messages[0].message_id)["fallback"] is True


def test_pending_ids_only_lists_received(store):
    for m in generate_messages(5):
        store.ingest(m)
    stage = TriageStage(store, RuleBasedBackend())
    assert len(stage.pending_ids()) == 5
    stage.run()
    assert stage.pending_ids() == []

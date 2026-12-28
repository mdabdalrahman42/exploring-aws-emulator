"""Stage 1 tests: the message generator (no emulator needed) and storage (once per running emulator)."""
import uuid

import pytest

from message_intake import IntakeStore
from synthetic_patients import URGENCY_LEVELS, generate_messages


def test_generator_is_deterministic():
    assert generate_messages(30, seed=1) == generate_messages(30, seed=1)


def test_generator_seed_changes_output():
    assert generate_messages(30, seed=1) != generate_messages(30, seed=2)


def test_message_ids_are_unique():
    ids = [m.message_id for m in generate_messages(200)]
    assert len(ids) == len(set(ids))


def test_all_urgency_levels_present():
    assert {m.true_urgency for m in generate_messages(40)} == set(URGENCY_LEVELS)


def test_public_view_hides_ground_truth():
    assert "true_urgency" not in generate_messages(1)[0].to_public_dict()


def test_negative_count_rejected():
    with pytest.raises(ValueError):
        generate_messages(-1)


@pytest.fixture
def store(emulator):
    tag = uuid.uuid4().hex[:8]
    s = IntakeStore(emulator, bucket=f"test-intake-{tag}", table=f"test-messages-{tag}")
    s.ensure_resources()
    yield s
    s.delete_resources()


def test_ingest_roundtrip(store):
    messages = generate_messages(10)
    for m in messages:
        store.ingest(m)
    assert store.verify(messages) == []
    assert store.count_indexed() == 10


def test_ingest_is_idempotent(store):
    messages = generate_messages(5)
    for _ in range(2):
        for m in messages:
            store.ingest(m)
    assert store.count_indexed() == 5
    assert store.verify(messages) == []


def test_ground_truth_never_stored(store):
    m = generate_messages(1)[0]
    store.ingest(m)
    assert "true_urgency" not in store.get_document(m.message_id)
    assert "true_urgency" not in store.get_index_row(m.message_id)


def test_new_messages_start_as_received(store):
    m = generate_messages(1)[0]
    store.ingest(m)
    assert store.get_index_row(m.message_id)["status"] == "RECEIVED"


def test_ensure_resources_can_run_twice(store):
    store.ensure_resources()

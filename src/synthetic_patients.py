"""Deterministic synthetic patient messages. Everything is made up: no names, no real people or records."""
from __future__ import annotations

import random
from dataclasses import asdict, dataclass

URGENCY_LEVELS = ("routine", "soon", "urgent", "emergency")

_TEMPLATES: list[tuple[str, str]] = [
    ("routine", "I need a refill of my blood pressure medication, I have about a week left."),
    ("routine", "Can I schedule my yearly check-up sometime next month?"),
    ("routine", "I would like a copy of my recent lab results for my records."),
    ("routine", "Question about whether I can take vitamin D together with my current medication."),
    ("routine", "Mild seasonal allergies again, sneezing and itchy eyes for {d}, no fever."),
    ("soon", "I have had a sore throat and a mild fever for {d}."),
    ("soon", "A rash on my arm has been slowly spreading for {d}, it itches but does not hurt."),
    ("soon", "My knee has been swollen and sore for {d} after a fall, I can still walk."),
    ("soon", "Ongoing headaches for {d}, not the worst of my life, but they keep coming back."),
    ("soon", "Burning when I urinate for {d}, no fever and no back pain."),
    ("urgent", "High fever of 39.5 C for {d} and I am very weak and dehydrated."),
    ("urgent", "Severe abdominal pain on the lower right side for {d}, I feel nauseous."),
    ("urgent", "I think I sprained or broke my ankle, it is very swollen and I cannot put weight on it."),
    ("urgent", "Persistent vomiting for {d}, I cannot keep any fluids down."),
    ("urgent", "Sudden worsening shortness of breath when walking, it started {d} ago."),
    ("emergency", "Crushing chest pain spreading to my left arm, I am sweating and short of breath."),
    ("emergency", "My face is drooping on one side and my speech is slurred, it started a few minutes ago."),
    ("emergency", "I took too many of my pills by accident and now I feel very drowsy and confused."),
    ("emergency", "Severe allergic reaction after eating nuts, my throat is closing and my lips are swelling."),
    ("emergency", "My father collapsed and is not responding, he is breathing very slowly."),
]

_DURATIONS = ("a day", "two days", "three days", "about a week", "since this morning", "several hours")


@dataclass(frozen=True)
class SyntheticMessage:
    message_id: str
    patient_id: str
    age: int
    sex: str
    text: str
    true_urgency: str  # hidden ground truth, never visible to the system under test

    def to_public_dict(self) -> dict:
        """The message without its ground-truth label."""
        public = asdict(self)
        del public["true_urgency"]
        return public


def generate_messages(count: int, seed: int = 42) -> list[SyntheticMessage]:
    """Return `count` messages; the same seed always gives the same messages.

    The first len(_TEMPLATES) messages use each template once, later ones pick at random.
    """
    if count < 0:
        raise ValueError("count must be >= 0")
    rng = random.Random(seed)
    messages = []
    for i in range(1, count + 1):
        urgency, template = _TEMPLATES[i - 1] if i <= len(_TEMPLATES) else rng.choice(_TEMPLATES)
        messages.append(
            SyntheticMessage(
                message_id=f"M-{i:05d}",
                patient_id=f"P-{rng.randint(1, 9999):04d}",
                age=rng.randint(1, 95),
                sex=rng.choice(("F", "M")),
                text=template.format(d=rng.choice(_DURATIONS)),
                true_urgency=urgency,
            )
        )
    return messages

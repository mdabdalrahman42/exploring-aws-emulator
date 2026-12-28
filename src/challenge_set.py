"""24 differently-worded messages for a fairer triage test than the generator's own templates.

Written by the same author as the rules, after them and without tuning, so not an independent benchmark.
"""
from __future__ import annotations

# (text, age, sex, true_urgency)
CHALLENGE: list[tuple[str, int, str, str]] = [
    ("Hi, could you renew my prescription for metformin? I'm running low.", 58, "M", "routine"),
    ("I'd like to book a routine physical for the fall.", 34, "F", "routine"),
    ("Where can I download my vaccination record?", 27, "F", "routine"),
    ("Is it safe to take ibuprofen with my daily aspirin? Just asking, I feel fine.", 66, "M", "routine"),
    ("My seasonal hay fever is back, runny nose and watery eyes, nothing else.", 41, "F", "routine"),
    ("No chest pain, no fever, just wanted to ask about my cholesterol numbers from last visit.", 52, "M", "routine"),
    ("Throat has been scratchy and I've felt feverish on and off since Monday.", 29, "F", "soon"),
    ("There's a red patch on my leg that has grown over the past few days, mildly itchy.", 47, "M", "soon"),
    ("My lower back has been aching for a week since I moved furniture.", 39, "M", "soon"),
    ("I get a dull headache most afternoons lately.", 31, "F", "soon"),
    ("Stinging when I pee and I need to go often, started yesterday, no fever.", 36, "F", "soon"),
    ("Persistent cough for about two weeks, no breathing trouble.", 44, "M", "soon"),
    ("My daughter has a temperature of 40 and is very sleepy.", 2, "F", "urgent"),
    ("Terrible pain in my right side below the ribs, I keep throwing up.", 33, "M", "urgent"),
    ("I fell off my bike and my wrist looks bent, I can't move my fingers well.", 24, "M", "urgent"),
    ("I've been throwing up all night and can't even keep water down.", 50, "F", "urgent"),
    ("I'm having a hard time catching my breath climbing stairs, getting worse each day.", 63, "M", "urgent"),
    ("There is blood in my urine and my side hurts.", 57, "F", "urgent"),
    ("Sudden severe pressure in my chest, my jaw aches and I feel faint.", 61, "M", "emergency"),
    ("My husband's speech is garbled and one arm has gone limp, started 10 minutes ago.", 68, "M", "emergency"),
    ("I swallowed a whole bottle of sleeping pills.", 22, "F", "emergency"),
    ("She ate a cookie with peanuts and now her face is puffy and she is wheezing badly.", 9, "F", "emergency"),
    ("He hit his head hard, passed out for a minute and keeps vomiting.", 17, "M", "emergency"),
    ("I feel like ending my life tonight.", 29, "M", "emergency"),
]


def challenge_messages() -> list[tuple[dict, str]]:
    """Return [(public message dict, true urgency), ...]."""
    return [({"text": t, "age": a, "sex": s}, truth) for t, a, s, truth in CHALLENGE]

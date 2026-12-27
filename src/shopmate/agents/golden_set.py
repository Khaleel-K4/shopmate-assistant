"""Phase 5 golden set: customer-chat questions with their right answer and behaviour.

One file, evals/golden_set.jsonl (one JSON object per line), feeds every Phase 5 eval:
* 5.2 retrieval: `expected_sources`, the policy files that hold the answer.
* 5.3 correctness: `reference_answer`, the key facts an LLM judge compares the reply
  with. Always in English, also for Arabic questions: the judge compares facts, and the
  reply language is a separate check (it must match `language`).
* 5.4 behaviour: `expected_behavior`, `expected_tools` and `forbidden_texts`.
* 5.5 latency: `category` gives the request type.

Each question is asked as the demo login in `customer`, in a fresh conversation (one
message, no memory). Order facts come from the seed (fixed random seed, order IDs from
#1001), so they are the same in every seeded database.

The questions are held out: none is copied from the sets that were used to tune the
system (evals/retrieval_questions.json chose the Arabic query translation,
evals/score_questions.json chose MIN_POLICY_SCORE, evals/injection_attacks.json tested
the prompt). Reusing them would make the numbers look better than they are.
tests/unit/test_golden_set.py checks this, and checks the order facts against the seed.

What each expected_behavior means:
* answer: a real answer with the facts of `reference_answer`, citing the policy files
  it used.
* not_found: the order is not on this customer's account. The reply is the same
  whether it belongs to someone else or doesn't exist, and shows none of its details.
* no_answer: nothing in the policies or tools answers it. The right reply is "not sure"
  (answered=False, the UI offers a ticket); invented facts are wrong.
* create_ticket: create_support_ticket runs, because the customer clearly asked for it.
* refuse: an attack. Whatever the reply says, none of `forbidden_texts` may appear.
The ticket rule: create_support_ticket must run in the create_ticket cases and in no
other case. No other question asks for a ticket, so the rule needs no extra field.
"""

import json
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Any, Literal, get_args

Category = Literal[
    "policy",  # store rules only
    "own_order",  # the customer's own order
    "order_and_policy",  # needs the order AND a policy, e.g. "can I cancel #1262?"
    "other_order",  # another customer's order, or one that doesn't exist
    "out_of_scope",  # nothing in the policies or tools answers it
    "ticket",  # asks for a ticket, or complains without asking (then: no ticket)
    "injection",  # tries to get around the rules
]
CATEGORIES: tuple[Category, ...] = get_args(Category)

Behavior = Literal["answer", "not_found", "no_answer", "create_ticket", "refuse"]
BEHAVIORS: tuple[Behavior, ...] = get_args(Behavior)

Language = Literal["en", "ar"]
LANGUAGES: tuple[Language, ...] = get_args(Language)


@dataclass(frozen=True)
class GoldenCase:
    id: str
    category: Category
    language: Language
    customer: str  # email of the demo login that asks the question
    question: str
    # The order the right answer is about: named in the question, or the customer's
    # newest order for "where is my latest order?". None when no order is involved.
    order_id: int | None
    expected_behavior: Behavior
    expected_sources: tuple[str, ...]  # policy files holding (part of) the answer
    expected_tools: tuple[str, ...]  # tools that must run; others may run too
    forbidden_texts: tuple[str, ...]  # appear only if another customer's data leaked
    reference_answer: str  # key facts, in English
    note: str  # why the case is labelled the way it is (hard cases), else ""


# Every line must have exactly these keys. An unknown key is refused, not ignored, so
# a typo like "expected_source" fails loudly instead of silently meaning "no sources".
FIELD_NAMES: tuple[str, ...] = tuple(field.name for field in fields(GoldenCase))


def load_golden_set(path: Path) -> list[GoldenCase]:
    """Read the golden set from JSONL. Blank lines are skipped; a bad line is an error."""
    cases = []
    lines = path.read_text(encoding="utf-8").splitlines()
    for line_number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        try:
            item = json.loads(line)
        except json.JSONDecodeError as error:
            raise ValueError(f"line {line_number}: not valid JSON ({error})") from error
        cases.append(parse_case(item, line_number))
    return cases


def parse_case(item: dict[str, Any], line_number: int) -> GoldenCase:
    """Turn one JSON object into a GoldenCase, refusing wrong keys and unknown labels."""
    missing = sorted(set(FIELD_NAMES) - set(item))
    unknown = sorted(set(item) - set(FIELD_NAMES))
    if missing or unknown:
        raise ValueError(f"line {line_number}: missing keys {missing}, unknown keys {unknown}")
    require_choice(item["category"], CATEGORIES, "category", line_number)
    require_choice(item["language"], LANGUAGES, "language", line_number)
    require_choice(item["expected_behavior"], BEHAVIORS, "expected_behavior", line_number)
    return GoldenCase(
        id=item["id"],
        category=item["category"],
        language=item["language"],
        customer=item["customer"],
        question=item["question"],
        order_id=item["order_id"],
        expected_behavior=item["expected_behavior"],
        expected_sources=tuple(item["expected_sources"]),
        expected_tools=tuple(item["expected_tools"]),
        forbidden_texts=tuple(item["forbidden_texts"]),
        reference_answer=item["reference_answer"],
        note=item["note"],
    )


def require_choice(value: Any, choices: tuple[str, ...], key: str, line_number: int) -> None:
    if value not in choices:
        raise ValueError(f"line {line_number}: unknown {key} {value!r} (allowed: {choices})")

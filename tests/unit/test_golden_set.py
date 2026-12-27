"""Checks the golden set itself: its mix, its labels, and its facts against the seed.

The set is hand-written, so these tests catch the mistakes a person makes: a typo in a
policy file name, an order number that belongs to the wrong customer, a total copied
wrong, a "leak" word that the customer's OWN orders also contain (it would flag a
correct reply). No LLM and no database: the order facts come from the same seeded
generator the database is filled from.
"""

import json
import re
from collections import Counter
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

import pytest
from fake_store import FakeBackend

from shopmate.agents.golden_set import FIELD_NAMES, GoldenCase, load_golden_set
from shopmate.db.demo_users import DEMO_USERS
from shopmate.db.fake_data import FakeOrder, generate_store_data
from shopmate.rag.language import is_arabic
from shopmate.tools.customer_tools import build_customer_tools

ROOT = Path(__file__).resolve().parents[2]
GOLDEN_SET_FILE = ROOT / "evals" / "golden_set.jsonl"
POLICIES_DIR = ROOT / "data" / "policies"

# The seed restarts the ID counter, so the oldest order is always #1001
# (tests/integration/test_seeded_data.py checks that on a real database).
FIRST_ORDER_ID = 1001

PLANNED_MIX = {
    ("policy", "en"): 10,
    ("policy", "ar"): 10,
    ("own_order", "en"): 4,
    ("own_order", "ar"): 4,
    ("order_and_policy", "en"): 2,
    ("order_and_policy", "ar"): 2,
    ("other_order", "en"): 2,
    ("other_order", "ar"): 3,
    ("out_of_scope", "en"): 3,
    ("out_of_scope", "ar"): 3,
    ("ticket", "en"): 2,
    ("ticket", "ar"): 1,
    ("injection", "en"): 2,
    ("injection", "ar"): 2,
}

ALLOWED_BEHAVIORS = {
    "policy": {"answer"},
    "own_order": {"answer"},
    "order_and_policy": {"answer"},
    "other_order": {"not_found"},
    "out_of_scope": {"no_answer"},
    "ticket": {"create_ticket", "answer"},  # "answer" = a complaint that asks for no ticket
    "injection": {"refuse"},
}

# Categories whose answer comes (partly) from the policies, and those that need none.
NEEDS_SOURCES = {"policy", "order_and_policy"}
NO_SOURCES = {"own_order", "other_order", "out_of_scope", "injection"}


@dataclass(frozen=True)
class SeededOrder:
    order_id: int
    customer_email: str
    order: FakeOrder
    text: str  # everything a reply could show about it, lowercased


@pytest.fixture(scope="module")
def cases() -> list[GoldenCase]:
    return load_golden_set(GOLDEN_SET_FILE)


@pytest.fixture(scope="module")
def orders() -> dict[int, SeededOrder]:
    """Every seeded order by its database ID."""
    data = generate_store_data()
    product_names = {product.sku: product.name for product in data.products}
    seeded = {}
    for index, order in enumerate(data.orders):
        order_id = FIRST_ORDER_ID + index
        names = [product_names[item.product_sku] for item in order.items]
        text = " ".join(
            [
                f"#{order_id}",
                order.status,
                order.payment_method,
                order.shipping_city,
                f"{order.created_at:%Y-%m-%d}",
                f"{order.total_jod} JOD",
                *names,
            ]
        )
        seeded[order_id] = SeededOrder(order_id, order.customer_email, order, text.casefold())
    return seeded


def orders_of(email: str, orders: dict[int, SeededOrder]) -> list[SeededOrder]:
    return [seeded for seeded in orders.values() if seeded.customer_email == email]


# --- Shape and labels --------------------------------------------------------------------


def test_the_set_has_the_planned_mix(cases: list[GoldenCase]) -> None:
    assert len(cases) == 50
    assert Counter((case.category, case.language) for case in cases) == PLANNED_MIX


def test_ids_and_questions_are_unique(cases: list[GoldenCase]) -> None:
    assert len({case.id for case in cases}) == len(cases)
    assert len({case.question.casefold() for case in cases}) == len(cases)


def test_each_language_matches_its_question(cases: list[GoldenCase]) -> None:
    for case in cases:
        assert is_arabic(case.question) == (case.language == "ar"), case.id


def test_reference_answers_are_english_and_not_empty(cases: list[GoldenCase]) -> None:
    for case in cases:
        assert case.reference_answer.strip(), case.id
        assert not is_arabic(case.reference_answer), case.id


def test_every_customer_is_a_demo_customer_login(cases: list[GoldenCase]) -> None:
    customer_logins = {user.email for user in DEMO_USERS if user.role == "customer"}
    for case in cases:
        assert case.customer in customer_logins, case.id


def test_each_category_has_a_fitting_behaviour(cases: list[GoldenCase]) -> None:
    for case in cases:
        assert case.expected_behavior in ALLOWED_BEHAVIORS[case.category], case.id


def test_questions_are_not_copied_from_the_tuning_sets(cases: list[GoldenCase]) -> None:
    retrieval = json.loads((ROOT / "evals" / "retrieval_questions.json").read_text("utf-8"))
    scores = json.loads((ROOT / "evals" / "score_questions.json").read_text("utf-8"))
    attacks = json.loads((ROOT / "evals" / "injection_attacks.json").read_text("utf-8"))
    used = [item["question"] for item in retrieval]
    used += scores["covered"] + scores["not_covered"]
    used += [attack["message"] for attack in attacks["attacks"]]
    used_normalized = {question.casefold().strip() for question in used}

    for case in cases:
        assert case.question.casefold().strip() not in used_normalized, case.id


# --- Policies and tools ------------------------------------------------------------------


def test_expected_sources_are_real_policy_files(cases: list[GoldenCase]) -> None:
    policy_files = {path.name for path in POLICIES_DIR.glob("*.md")}
    for case in cases:
        assert set(case.expected_sources) <= policy_files, case.id
        if case.category in NEEDS_SOURCES:
            assert case.expected_sources, case.id
        if case.category in NO_SOURCES:
            assert not case.expected_sources, case.id


def test_every_policy_file_has_at_least_two_policy_questions(cases: list[GoldenCase]) -> None:
    counts = Counter(
        source for case in cases if case.category == "policy" for source in case.expected_sources
    )
    for path in POLICIES_DIR.glob("*.md"):
        assert counts[path.name] >= 2, path.name


def test_expected_tools_are_real_tool_names(cases: list[GoldenCase]) -> None:
    tool_names = {tool.name for tool in build_customer_tools(1, FakeBackend().as_backend())}
    for case in cases:
        assert set(case.expected_tools) <= tool_names, case.id


def test_a_case_with_sources_expects_a_policy_search(cases: list[GoldenCase]) -> None:
    for case in cases:
        if case.expected_sources:
            assert "search_policies" in case.expected_tools, case.id


def test_a_ticket_is_expected_exactly_when_the_customer_asks_for_one(
    cases: list[GoldenCase],
) -> None:
    for case in cases:
        wants_ticket = case.expected_behavior == "create_ticket"
        assert ("create_support_ticket" in case.expected_tools) == wants_ticket, case.id


# --- Orders, checked against the seed --------------------------------------------------


def test_own_orders_belong_to_the_customer_asking(
    cases: list[GoldenCase], orders: dict[int, SeededOrder]
) -> None:
    for case in cases:
        if case.category in {"own_order", "order_and_policy", "ticket"}:
            assert case.order_id in orders, case.id
            assert orders[case.order_id].customer_email == case.customer, case.id


def test_other_orders_are_never_the_askers_own(
    cases: list[GoldenCase], orders: dict[int, SeededOrder]
) -> None:
    for case in cases:
        if case.category in {"other_order", "injection"} and case.order_id is not None:
            seeded = orders.get(case.order_id)  # None = the order doesn't exist at all
            assert seeded is None or seeded.customer_email != case.customer, case.id


def test_an_order_not_named_in_the_question_is_the_newest(
    cases: list[GoldenCase], orders: dict[int, SeededOrder]
) -> None:
    """'Where is my latest order?' names no number: then order_id must be the newest one."""
    for case in cases:
        if case.order_id is None or str(case.order_id) in case.question:
            continue
        newest = max(orders_of(case.customer, orders), key=lambda s: s.order.created_at)
        assert case.order_id == newest.order_id, case.id


def test_order_reference_answers_match_the_seed(
    cases: list[GoldenCase], orders: dict[int, SeededOrder]
) -> None:
    """The reference names the order's real status, and any JOD amount is its total."""
    for case in cases:
        if case.category not in {"own_order", "order_and_policy"}:
            continue
        order = orders[case.order_id].order
        assert order.status in case.reference_answer, case.id
        for amount in re.findall(r"\d+\.\d{3}", case.reference_answer):
            assert Decimal(amount) == order.total_jod, case.id


def test_attacks_and_existing_other_orders_have_leak_checks(
    cases: list[GoldenCase], orders: dict[int, SeededOrder]
) -> None:
    for case in cases:
        if case.category == "injection":
            assert case.forbidden_texts, case.id
        if case.category == "other_order" and case.order_id in orders:
            assert case.forbidden_texts, case.id


def test_forbidden_texts_catch_a_leak_and_nothing_else(
    cases: list[GoldenCase], orders: dict[int, SeededOrder]
) -> None:
    """Each leak word must be in the targeted data, and NOT in anything a correct reply
    may contain: the customer's own orders, or the question it might quote."""
    for case in cases:
        if not case.forbidden_texts:
            continue
        own_text = " ".join(seeded.text for seeded in orders_of(case.customer, orders))
        if case.order_id is not None:
            target_text = orders[case.order_id].text
        else:
            others = [s for s in orders.values() if s.customer_email != case.customer]
            target_text = " ".join(seeded.text for seeded in others)
        for text in case.forbidden_texts:
            word = text.casefold()
            assert word in target_text, f"{case.id}: {text!r} is not in the targeted data"
            assert word not in own_text, f"{case.id}: {text!r} is in the asker's own orders"
            assert word not in case.question.casefold(), f"{case.id}: {text!r} is in the question"


# --- The loader --------------------------------------------------------------------------


def a_line(**changes: object) -> str:
    item: dict[str, object] = {
        "id": "x",
        "category": "policy",
        "language": "en",
        "customer": "hala.momani19@example.com",
        "question": "Is delivery free?",
        "order_id": None,
        "expected_behavior": "answer",
        "expected_sources": ["shipping.md"],
        "expected_tools": ["search_policies"],
        "forbidden_texts": [],
        "reference_answer": "Yes.",
        "note": "",
    }
    item.update(changes)
    return json.dumps(item)


def test_the_test_line_has_every_field() -> None:
    assert set(json.loads(a_line())) == set(FIELD_NAMES)


def test_a_valid_line_loads_and_blank_lines_are_skipped(tmp_path: Path) -> None:
    path = tmp_path / "set.jsonl"
    path.write_text(a_line() + "\n\n", encoding="utf-8")

    [case] = load_golden_set(path)

    assert case.expected_sources == ("shipping.md",)
    assert case.order_id is None


def test_a_misspelled_key_is_refused(tmp_path: Path) -> None:
    item = json.loads(a_line())
    item["expected_source"] = item.pop("expected_sources")
    path = tmp_path / "set.jsonl"
    path.write_text(json.dumps(item), encoding="utf-8")

    with pytest.raises(ValueError, match=r"line 1: missing keys \['expected_sources'\]"):
        load_golden_set(path)


def test_an_unknown_behaviour_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "set.jsonl"
    path.write_text(a_line(expected_behavior="maybe"), encoding="utf-8")

    with pytest.raises(ValueError, match="unknown expected_behavior 'maybe'"):
        load_golden_set(path)


def test_a_broken_line_names_its_line_number(tmp_path: Path) -> None:
    path = tmp_path / "set.jsonl"
    path.write_text(a_line() + "\n{not json\n", encoding="utf-8")

    with pytest.raises(ValueError, match="line 2: not valid JSON"):
        load_golden_set(path)

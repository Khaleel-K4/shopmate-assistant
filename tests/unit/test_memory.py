"""Unit tests for the conversation thread ids (who may load which memory)."""

import pytest

from shopmate.agents.memory import thread_id_for

CONVERSATION = "6f1c2a3b-0d4e-4f5a-9b8c-7d6e5f4a3b2c"


def test_thread_id_combines_the_token_user_and_the_conversation() -> None:
    assert thread_id_for(1, CONVERSATION) == f"user-1:{CONVERSATION}"


def test_same_conversation_id_gives_different_users_different_threads() -> None:
    """User B sending user A's conversation id lands in B's own (empty) thread."""
    assert thread_id_for(1, CONVERSATION) != thread_id_for(2, CONVERSATION)


def test_uuid_is_normalised() -> None:
    assert thread_id_for(1, CONVERSATION.upper()) == thread_id_for(1, CONVERSATION)


@pytest.mark.parametrize(
    "bad",
    ["", "abc", "1", f"x:user-2:{CONVERSATION}", "../../etc", f"{CONVERSATION}; DROP TABLE"],
)
def test_anything_but_a_uuid_is_rejected(bad: str) -> None:
    with pytest.raises(ValueError):
        thread_id_for(1, bad)

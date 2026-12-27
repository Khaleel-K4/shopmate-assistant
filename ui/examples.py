"""Clickable example questions for an empty page (step 6.4).

An empty question box is the hardest moment for a first-time visitor: they don't know
what the assistant can do. A click on an example works exactly like typing it (same API
call, same rate limits), so the examples don't skip anything.
"""

import streamlit as st

# Customer chat: an order, a policy, and the same two kinds in Arabic.
CHAT_EXAMPLES = (
    "Where is my latest order?",
    "What is your return policy?",
    "ما مدة ضمان الحاسوب المحمول؟",
    "هل يمكنني الدفع عند الاستلام؟",
)

# Ask your data: a bar chart, a ranking, and a line chart asked in Arabic.
ASK_EXAMPLES = (
    "What was our revenue by category last month?",
    "Which city gets the most orders?",
    "كم عدد الطلبات في كل شهر من الأشهر الستة الماضية؟",
)


def example_buttons(examples: tuple[str, ...], key_prefix: str) -> str | None:
    """Draw the examples as round chips; return the one clicked in this run.

    The chips sit in a horizontal container that wraps onto more rows when the screen
    is narrow (phones). Its key "<key_prefix>s" (e.g. "chat_examples") is the CSS hook
    that colours them (ui/style.py).
    """
    st.caption("Not sure what to ask? Try one:")
    clicked = None
    with st.container(horizontal=True, key=f"{key_prefix}s"):
        for index, example in enumerate(examples):
            if st.button(example, key=f"{key_prefix}_{index}"):
                clicked = example
    return clicked

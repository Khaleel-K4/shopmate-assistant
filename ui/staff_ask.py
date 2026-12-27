"""Staff page "Ask your data": a question in plain language -> answer, chart, table, SQL.

Shown by ui/app.py to logged-in staff. It only talks to the API (staff_client.py).

Result cards, newest first, not a chat: the SQL flow has no memory, so each question is
answered on its own. A chat window would suggest that follow-ups like "and in
September?" work.

Untrusted text: answers and table cells can contain supplier names and invoice lines,
which an outside company wrote (whoever made the PDF). So everything that comes from the
data or a model is shown as plain text (st.text, st.dataframe, st.code), never through
markdown: a crafted invoice can't put a link or an image on this page. Only the page's
own fixed sentences go into st.info / st.warning (which render markdown).
"""

from collections.abc import Callable

import streamlit as st

# ui/examples.py, ui/style.py and ui/visitor.py (Streamlit puts this folder on sys.path).
from examples import ASK_EXAMPLES, example_buttons
from style import empty_state, page_header
from visitor import current_visitor_ip

from shopmate.chat_client import BackendError, SessionExpiredError
from shopmate.staff_client import AskResult, DataResult, ask_data, chart_data, table_rows

PLACEHOLDER = "e.g. Which product categories bring in the most revenue?"


def show_ask_page(
    api_url: str,
    log_out: Callable[[str | None], None],
    go_to_invoices: Callable[[], None],
) -> None:
    """The whole page: the question form, then this session's answers."""
    page_header(
        "📈",
        "Ask your data",
        "In plain English or العربية: sales, orders, products, stock, tickets, suppliers "
        "and invoices.",
    )
    st.caption(
        "The AI writes a read-only SQL query; you see the answer, a chart when it helps, "
        "the rows and the SQL. Each question is answered on its own."
    )

    # A form: the question is only sent when the button is pressed. clear_on_submit
    # empties the box for the next question.
    with st.form("ask", clear_on_submit=True):
        question = st.text_input("Question", max_chars=1000, placeholder=PLACEHOLDER)
        submitted = st.form_submit_button("Ask", type="primary", icon="✨")
    if submitted:
        handle_question(question, api_url, log_out)

    # Examples only before the first question; a click counts as asking it.
    if not st.session_state.data_answers:
        clicked_example = example_buttons(ASK_EXAMPLES, key_prefix="ask_example")
        if clicked_example:
            handle_question(clicked_example, api_url, log_out)
            if st.session_state.data_answers:
                # Answered: redraw, so the card shows and the examples go away. Not on an
                # error: a redraw would wipe the message ("Too many requests...") at once.
                st.rerun()

    if not st.session_state.data_answers:
        empty_state(
            "🔍",
            "Your data is ready for questions",
            (
                "Products, orders, cities, support tickets and supplier invoices of a "
                "fake store. Pick an example above or type your own question.",
                "Answers show up here, newest first.",
            ),
        )
    for index, item in enumerate(st.session_state.data_answers):
        show_card(index, item["question"], item["result"], go_to_invoices)


def handle_question(question: str, api_url: str, log_out: Callable[[str | None], None]) -> None:
    """Send the question to the API and keep the result (newest first)."""
    question = question.strip()
    if not question:
        st.warning("Type a question first.")
        return
    try:
        with st.spinner("Writing and running the query... this can take a few seconds."):
            result = ask_data(
                question, st.session_state.token, api_url, visitor_ip=current_visitor_ip()
            )
    except SessionExpiredError as error:
        log_out(str(error))
        st.rerun()
    except BackendError as error:
        st.error(str(error))
    else:
        st.session_state.data_answers.insert(0, {"question": question, "result": result})


def show_card(
    index: int, question: str, result: AskResult, go_to_invoices: Callable[[], None]
) -> None:
    """One question and its answer, drawn according to the route the router chose."""
    with st.container(border=True):
        st.caption("❓ Question")
        st.text(question)

        if result.route == "invoice_task":
            st.info(result.answer)  # fixed text from the backend (staff_router.py)
            st.button(
                "Go to Supplier invoices", key=f"to_invoices_{index}", on_click=go_to_invoices
            )
        elif result.data is None:
            st.info(result.answer)  # route "other": fixed text from the backend
        else:
            show_data_answer(result.answer, result.data)


def show_data_answer(answer: str, data: DataResult) -> None:
    """The answer to a data question: text, chart, table and the SQL behind it."""
    if data.status == "cannot_answer":
        st.warning("The store's data can't answer this question.")
        st.text(answer)  # the model's reason
        return
    if data.status == "failed":
        st.warning("No working query was found for this question.")
        st.text(answer)
        show_sql(data)
        return

    st.text(answer)
    if data.chart_kind == "bar":
        # sort=False keeps the query's ORDER BY ("top 5" stays in rank order);
        # horizontal bars leave room for long product names.
        st.bar_chart(chart_data(data), x=data.chart_x, y=data.chart_y, horizontal=True, sort=False)
    elif data.chart_kind == "line":
        st.line_chart(chart_data(data), x=data.chart_x, y=data.chart_y)

    if data.rows:
        st.dataframe(table_rows(data.columns, data.rows), hide_index=True, width="stretch")
    st.caption(f"{len(data.rows)} row{'s' if len(data.rows) != 1 else ''}")
    show_sql(data)


def show_sql(data: DataResult) -> None:
    """The SQL in an expander, with why earlier drafts failed (transparency)."""
    label = "SQL that ran" if data.status == "answered" else "Last SQL tried"
    attempts = f"{data.attempts} attempt{'s' if data.attempts != 1 else ''}"
    with st.expander(f"{label} ({attempts})"):
        if data.sql:
            st.code(data.sql, language="sql")
        for number, error in enumerate(data.errors, start=1):
            st.text(f"Attempt {number} failed: {error}")

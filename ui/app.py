"""ShopMate web UI (Streamlit): the customer support chat, and the staff pages.

After login, the role in the API's answer decides the page: customers get the chat,
staff get "Ask your data" (ui/staff_ask.py) and "Supplier invoices"
(ui/staff_invoices.py), picked in the sidebar. The API checks the role again on every
request, so this is only about showing the right page, not about security.

Run (from the repository root, with the API already running on port 8000):
    uv run streamlit run ui/app.py

The page only talks to the FastAPI backend over HTTP. Set SHOPMATE_API_URL to point
it at a backend somewhere other than http://localhost:8000.

Where the login token lives: in st.session_state, i.e. in the Streamlit server's
memory for this browser tab. It never reaches the browser's cookies or localStorage,
so no JavaScript on the page can read it. The price: refreshing the page logs you out.
"""

import os
import uuid

import streamlit as st

# Files next to this one (ui/). Streamlit puts this script's folder on sys.path, so a
# file next to it can be imported by its plain name.
from examples import CHAT_EXAMPLES, example_buttons
from staff_ask import show_ask_page
from staff_invoices import show_invoices_page
from style import apply_style, empty_state, login_banner, page_header, sidebar_brand
from visitor import current_visitor_ip, print_visitor_ip_check

from shopmate.chat_client import (
    DEFAULT_API_URL,
    BackendError,
    SessionExpiredError,
    login,
    open_ticket,
    send_chat_message,
)
from shopmate.demo_accounts import ALL_DEMO_LOGINS, DEMO_CUSTOMER, DEMO_STAFF
from shopmate.text_safety import strip_markdown_images

API_URL = os.environ.get("SHOPMATE_API_URL", DEFAULT_API_URL)

# The staff pages, in sidebar order. The first one is shown after login.
ASK_PAGE = "Ask your data"
INVOICES_PAGE = "Supplier invoices"
STAFF_PAGES = (ASK_PAGE, INVOICES_PAGE)
# Shown in the sidebar next to each page's name (the values above stay plain text).
PAGE_ICONS = {ASK_PAGE: "📈", INVOICES_PAGE: "🧾"}

# The chat's avatars: the customer and the assistant.
USER_AVATAR = "🛍️"
ASSISTANT_AVATAR = "🤖"

st.set_page_config(page_title="ShopMate", page_icon="🛒")
apply_style()

# Streamlit re-runs this whole script on every interaction, so everything that must
# survive a click is kept in session_state (one per browser tab).
st.session_state.setdefault("token", None)
st.session_state.setdefault("email", None)
st.session_state.setdefault("role", None)  # "customer" or "staff", from the login answer
st.session_state.setdefault("uploads", [])  # staff: this session's invoice upload results
# staff: the saved invoices from the database (a SavedInvoiceList), None = not loaded yet
st.session_state.setdefault("saved_invoices", None)
st.session_state.setdefault("data_answers", [])  # staff: this session's Ask-your-data results
st.session_state.setdefault("staff_page", ASK_PAGE)  # the sidebar's page choice (a widget key)
st.session_state.setdefault("history", [])
st.session_state.setdefault("notice", None)  # a message to show on the login page
# Which conversation the assistant remembers. New at every login, gone at logout, so
# what the screen shows and what the assistant remembers always match.
st.session_state.setdefault("conversation_id", None)


def log_out(notice: str | None = None) -> None:
    """Forget the token AND everything shown on the page.

    Clearing the history, uploads and data answers matters: otherwise the next person
    to log in on this tab would see the previous user's questions, answers or invoices.
    """
    st.session_state.token = None
    st.session_state.email = None
    st.session_state.role = None
    st.session_state.history = []
    st.session_state.uploads = []
    st.session_state.saved_invoices = None
    st.session_state.data_answers = []
    st.session_state.conversation_id = None
    st.session_state.notice = notice


def show_login_page() -> None:
    """The login page: a banner, two one-click demo logins, then the normal form."""
    login_banner()

    if st.session_state.notice:
        st.info(st.session_state.notice)

    # One click = a real login with a public demo account, through the same API call as
    # the form below (same token, same rate limits): nothing is skipped.
    # The keys are CSS hooks for the cards' colours (ui/style.py).
    customer_column, staff_column = st.columns(2)
    with customer_column, st.container(border=True, key="persona_customer"):
        st.markdown("### 🛍️ Customer")
        st.markdown(
            "Chat with the store's assistant as Hala: track an order, ask about returns "
            "or warranty, in English or العربية."
        )
        try_customer = st.button(
            "Try as a customer", key="try_customer", type="primary", width="stretch"
        )
    with staff_column, st.container(border=True, key="persona_staff"):
        st.markdown("### 📊 Staff")
        st.markdown(
            "Ask the store's data in plain words and get a chart, or let the AI read a "
            "supplier invoice PDF."
        )
        try_staff = st.button("Try as staff", key="try_staff", type="primary", width="stretch")

    # Login errors ("Too many requests...", wrong password) appear here, right under
    # the buttons, instead of at the bottom of the page.
    feedback = st.container()

    # Most visitors use the buttons, so the form is folded away.
    with st.expander("🔑 Log in with email and password"):
        # A form sends both fields together on one button press, instead of re-running
        # the script after every keystroke.
        with st.form("login"):
            email = st.text_input("Email")
            password = st.text_input("Password", type="password")
            submitted = st.form_submit_button("Log in")
        st.caption("Demo accounts")
        st.markdown(demo_accounts_table())

    error = None
    if try_customer:
        error = log_in(DEMO_CUSTOMER.email, DEMO_CUSTOMER.password)
    elif try_staff:
        error = log_in(DEMO_STAFF.email, DEMO_STAFF.password)
    elif submitted:
        error = log_in(email, password)
    if error:
        feedback.error(error)


def demo_accounts_table() -> str:
    """The public demo logins as a markdown table (fixed text from demo_accounts.py)."""
    rows = [
        f"| `{account.email}` | `{account.password}` | {account.role} |"
        for account in ALL_DEMO_LOGINS
    ]
    return "| Email | Password | Role |\n|---|---|---|\n" + "\n".join(rows)


def log_in(email: str, password: str) -> str | None:
    """Log in through the API (the form and the demo buttons alike) and open the app.

    On success the page is redrawn as the logged-in app (st.rerun, which doesn't
    return). On failure (wrong password, too many attempts, API down) the API's message
    is returned for the login page to show.
    """
    try:
        result = login(email, password, API_URL, visitor_ip=current_visitor_ip())
    except BackendError as error:
        return str(error)

    print_visitor_ip_check()
    st.session_state.token = result.access_token
    st.session_state.email = email.strip().lower()
    st.session_state.role = result.role
    st.session_state.conversation_id = str(uuid.uuid4())
    st.session_state.notice = None
    st.rerun()


def show_assistant_turn(answer: str, citations: list[str], tool_activity: list[str]) -> None:
    """Draw one assistant reply: what it looked up, the answer, its sources."""
    if tool_activity:
        # Shows the customer what the assistant actually checked (transparency),
        # e.g. "Checked order #1099".
        st.caption("🔎 " + " · ".join(tool_activity))
    st.markdown(strip_markdown_images(answer))
    if citations:
        # Citations are policy file names the backend checked against what the search
        # actually returned this turn (rag/answer.py clean_citations), e.g. "returns.md".
        with st.container(horizontal=True, vertical_alignment="center"):
            st.caption("Sources:", width="content")
            for citation in citations:
                st.badge(citation, icon="📄", color="orange")


def open_ticket_for_turn(index: int) -> None:
    """Button callback: open a ticket with the question behind history[index].

    Runs before the page is redrawn, so the result (ticket number or error) is
    stored on the turn and shown by the history loop below.
    """
    turn = st.session_state.history[index]
    try:
        turn["ticket_id"] = open_ticket(
            turn["question"], st.session_state.token, API_URL, visitor_ip=current_visitor_ip()
        )
        turn["ticket_error"] = None
    except SessionExpiredError as error:
        log_out(notice=str(error))
    except BackendError as error:
        turn["ticket_error"] = str(error)


def show_ticket_offer(index: int, turn: dict) -> None:
    """Under a reply the assistant wasn't sure about: the button, or its result."""
    if turn.get("ticket_id"):
        st.success(f"Support ticket #{turn['ticket_id']} created. Our team will reply by email.")
        return
    if turn.get("ticket_error"):
        st.error(turn["ticket_error"])
    st.button(
        "Open a support ticket", key=f"ticket_{index}", on_click=open_ticket_for_turn, args=(index,)
    )


def avatar(role: str) -> str:
    """The emoji shown next to a chat message ("user" or "assistant")."""
    return USER_AVATAR if role == "user" else ASSISTANT_AVATAR


def show_chat_page() -> None:
    """The chat itself, for a logged-in customer."""
    with st.sidebar:
        sidebar_brand("customer")
        st.caption("Logged in as")
        # st.text, not markdown: shows the email as plain text (markdown would turn it
        # into a mailto: link).
        st.text(st.session_state.email)
        st.button("Log out", on_click=log_out)

    page_header(
        "💬",
        "Support chat",
        "In English or العربية: orders, returns, warranty, delivery, payment, "
        "installments and branches.",
    )

    for index, turn in enumerate(st.session_state.history):
        with st.chat_message(turn["role"], avatar=avatar(turn["role"])):
            if turn["role"] == "user":
                st.markdown(turn["text"])
            else:
                show_assistant_turn(turn["text"], turn["citations"], turn["tool_activity"])
                if not turn["answered"]:
                    show_ticket_offer(index, turn)

    # A greeting and examples only while the chat is empty; a click on an example
    # counts as typing that question.
    clicked_example = None
    if not st.session_state.history:
        empty_state(
            "👋",
            "How can I help?",
            (
                "I can look up your orders and answer questions about the store's "
                "policies, with the source for every answer.",
                "أهلاً! اسألني عن طلباتك أو عن سياسات المتجر.",
            ),
        )
        clicked_example = example_buttons(CHAT_EXAMPLES, key_prefix="chat_example")

    question = st.chat_input("Ask about an order or a policy...") or clicked_example
    if not question:
        return

    st.session_state.history.append({"role": "user", "text": question})
    with st.chat_message("user", avatar=USER_AVATAR):
        st.markdown(question)

    with st.chat_message("assistant", avatar=ASSISTANT_AVATAR):
        try:
            with st.spinner("Looking that up..."):
                reply = send_chat_message(
                    question,
                    st.session_state.token,
                    st.session_state.conversation_id,
                    API_URL,
                    visitor_ip=current_visitor_ip(),
                )
        except SessionExpiredError as error:
            # Must come before BackendError (it's a subclass): this one means
            # "log in again", so go back to the login page with the reason.
            log_out(notice=str(error))
            st.rerun()
        except BackendError as error:
            # Errors are shown but not saved in the history: on retry, the
            # conversation shouldn't be cluttered with old failures.
            st.error(str(error))
        else:
            st.session_state.history.append(
                {
                    "role": "assistant",
                    "text": reply.answer,
                    "citations": reply.citations,
                    "answered": reply.answered,
                    "tool_activity": reply.tool_activity,
                    # Kept so the ticket button can send the question that wasn't answered.
                    "question": question,
                }
            )
            # Redraw from the history, so this reply gets its ticket button (if any)
            # from the same code as every earlier reply.
            st.rerun()


def go_to_invoices() -> None:
    """Button callback ("Go to Supplier invoices"): switch the sidebar's page choice.

    Runs before the page is redrawn, i.e. before the radio button below exists again,
    which is when Streamlit allows changing a widget's value from code.
    """
    st.session_state.staff_page = INVOICES_PAGE


def page_label(page: str) -> str:
    """How the sidebar shows a page: "📈 Ask your data". The value stays the plain name."""
    return f"{PAGE_ICONS[page]} {page}"


def show_staff_area() -> None:
    """For logged-in staff: the shared sidebar, then the page picked in it."""
    with st.sidebar:
        sidebar_brand("staff")
        st.caption("Logged in as")
        st.text(st.session_state.email)
        page = st.radio("Page", STAFF_PAGES, key="staff_page", format_func=page_label)
        st.button("Log out", on_click=log_out)

    if page == INVOICES_PAGE:
        show_invoices_page(API_URL, log_out)
    else:
        show_ask_page(API_URL, log_out, go_to_invoices)


if st.session_state.token is None:
    show_login_page()
elif st.session_state.role == "staff":
    show_staff_area()
else:
    show_chat_page()

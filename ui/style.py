"""ShopMate's sunset theme, custom CSS and fixed HTML components.

Most of the look is Streamlit's own theme in .streamlit/config.toml (colours for light
and dark mode, the Rubik font, round buttons). This file adds what the theme can't:
the login banner, coloured cards, example-question chips, page headers, friendly empty
states, and right-to-left alignment for Arabic paragraphs.

Safety rule: only FIXED text written in this repository goes into HTML here. Model
answers, supplier and invoice text, file names and table cells never do; the pages show
those with st.text / st.dataframe / st.code (docs/security.md). The helpers still
escape their arguments, so a future caller can't break the page by accident.

How the CSS finds our elements: Streamlit gives every element created with `key="x"`
the CSS class "st-key-x" (documented for st.container, st.button and st.tabs). The
rules below target those classes and our own "sm-" classes, not Streamlit's internal
markup, so a Streamlit update is unlikely to break them. Two exceptions, marked below,
use Streamlit's data-testid names for text elements.

Colours: the banner and icons use solid colours with white text, which read the same in
light and dark mode. Card and chip backgrounds are see-through tints, so they work on
either background.
"""

from html import escape

import streamlit as st

CSS = """
/* --- Arabic next to English ---------------------------------------------------------
   Each paragraph takes its direction from its first letter (unicode-bidi: plaintext),
   so an Arabic reply aligns right and its punctuation lands on the correct side, while
   English stays left. Uses Streamlit's data-testid names for markdown, plain text and
   the two text boxes. */
[data-testid="stMarkdownContainer"] :is(p, li, h1, h2, h3),
[data-testid="stText"],
[data-testid="stChatInput"] textarea,
[data-testid="stTextInput"] input {
    unicode-bidi: plaintext;
    text-align: start;
}

/* --- Login banner ----------------------------------------------------------------- */
.sm-hero {
    position: relative;
    overflow: hidden;
    background: linear-gradient(135deg, #9E2B1A 0%, #C8402A 50%, #D9622F 100%);
    color: #FFFFFF;
    border-radius: 1.5rem;
    padding: 1.75rem 1.75rem 1.5rem;
    margin-bottom: 0.5rem;
}
/* A setting sun in the corner: decoration only, no text sits on it. */
.sm-hero::after {
    content: "";
    position: absolute;
    right: -3rem;
    top: -3rem;
    width: 11rem;
    height: 11rem;
    border-radius: 50%;
    background: radial-gradient(circle, #F7C25C 0%, #E8962E 60%, rgba(232, 150, 46, 0) 72%);
    opacity: 0.85;
}
.sm-hero > * { position: relative; z-index: 1; }
.sm-hero h1 { color: #FFFFFF; font-size: 2.6rem; line-height: 1.1; margin: 0; padding: 0; }
.sm-hero p { color: #FFF1E8; margin: 0.5rem 0 0; max-width: 34rem; }
.sm-hero .sm-ar { text-align: start; }
.sm-pills { display: flex; flex-wrap: wrap; gap: 0.4rem; margin-top: 1.1rem; }
.sm-pill {
    background: rgba(255, 255, 255, 0.16);
    border: 1px solid rgba(255, 255, 255, 0.38);
    border-radius: 999px;
    padding: 0.2rem 0.75rem;
    font-size: 0.85rem;
    color: #FFFFFF;
    white-space: nowrap;
}

/* --- The two "Try as ..." cards on the login page ------------------------------------- */
.st-key-persona_customer, .st-key-persona_staff {
    background: rgba(200, 64, 42, 0.06);
    border-color: rgba(200, 64, 42, 0.35);
    padding: 1rem 1.1rem;
}
.st-key-persona_staff {
    background: rgba(232, 150, 46, 0.09);
    border-color: rgba(232, 150, 46, 0.5);
}
/* The staff button in amber with dark text, so the two choices look different. */
.st-key-try_staff button {
    background: #E8962E;
    border-color: #E8962E;
    color: #3A1F05;
}
.st-key-try_staff button:hover { background: #F2A947; border-color: #F2A947; color: #3A1F05; }

/* --- Example questions as chips ------------------------------------------------------ */
.st-key-chat_examples button, .st-key-ask_examples button {
    background: rgba(232, 150, 46, 0.14);
    border: 1px solid rgba(232, 150, 46, 0.55);
}
.st-key-chat_examples button:hover, .st-key-ask_examples button:hover {
    background: rgba(232, 150, 46, 0.28);
    border-color: #E8962E;
}

/* --- Page headers, empty states, sidebar brand ---------------------------------------- */
.sm-header { display: flex; align-items: center; gap: 0.9rem; margin: 0 0 0.5rem; }
.sm-icon {
    flex: none;
    width: 3.2rem;
    height: 3.2rem;
    border-radius: 1rem;
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 1.7rem;
    background: linear-gradient(135deg, #C8402A, #E8962E);
}
.sm-header h1 { font-size: 1.9rem; line-height: 1.15; margin: 0; padding: 0; }
.sm-header p { margin: 0.15rem 0 0; opacity: 0.8; }

.sm-empty {
    text-align: center;
    border: 2px dashed rgba(200, 64, 42, 0.35);
    background: rgba(232, 150, 46, 0.07);
    border-radius: 1.25rem;
    padding: 1.4rem 1.25rem;
    margin: 0.5rem 0;
}
.sm-empty .sm-big { font-size: 2.6rem; line-height: 1; }
.sm-empty h3 { margin: 0.5rem 0 0.25rem; padding: 0; font-size: 1.25rem; }
.sm-empty p { margin: 0.2rem auto 0; max-width: 32rem; opacity: 0.85; }

.sm-brand { display: flex; align-items: center; gap: 0.5rem; font-size: 1.4rem; font-weight: 700; }
.sm-role {
    font-size: 0.75rem;
    font-weight: 500;
    background: #C8402A;
    color: #FFFFFF;
    border-radius: 999px;
    padding: 0.1rem 0.6rem;
}

/* --- Phone width ---------------------------------------------------------------------- */
@media (max-width: 640px) {
    .sm-hero { padding: 1.25rem 1.1rem 1.1rem; border-radius: 1.1rem; }
    .sm-hero h1 { font-size: 2rem; }
    .sm-hero::after { width: 8rem; height: 8rem; }
    .sm-header h1 { font-size: 1.5rem; }
    .sm-icon { width: 2.6rem; height: 2.6rem; font-size: 1.35rem; }
}
"""

# The skills the demo shows off, as pills on the login banner.
SKILL_PILLS = (
    "📚 Answers with sources (RAG)",
    "🛠️ Order look-ups (tool calling)",
    "📈 Ask your data (text-to-SQL)",
    "🧾 Invoice reading",
    "🌍 English + العربية",
)


def apply_style() -> None:
    """Add the CSS to the page. Call once per run, right after st.set_page_config.

    st.html with only a <style> tag adds no visible element and takes no space.
    """
    st.html(f"<style>{CSS}</style>")


def login_banner() -> None:
    """The big banner at the top of the login page (fixed text only)."""
    pills = "".join(f'<span class="sm-pill">{escape(pill)}</span>' for pill in SKILL_PILLS)
    st.html(
        '<div class="sm-hero">'
        "<h1>🛒 ShopMate</h1>"
        "<p>Track an order, explore sales or check an invoice. All demo data is fictional.</p>"
        '<p class="sm-ar" dir="rtl">تتبّع طلبك أو استعرض المبيعات أو راجع فاتورة. '
        "جميع البيانات تجريبية.</p>"
        f'<div class="sm-pills">{pills}</div>'
        "</div>"
    )


def page_header(icon: str, title: str, subtitle: str) -> None:
    """An inner page's title: a coloured icon tile, the title and one line under it."""
    st.html(
        '<div class="sm-header">'
        f'<div class="sm-icon">{escape(icon)}</div>'
        f"<div><h1>{escape(title)}</h1><p>{escape(subtitle)}</p></div>"
        "</div>"
    )


def empty_state(icon: str, title: str, lines: tuple[str, ...]) -> None:
    """A friendly box for an empty page. Each line is its own paragraph, so an Arabic
    line gets its own direction (see the CSS above)."""
    paragraphs = "".join(f'<p dir="auto">{escape(line)}</p>' for line in lines)
    st.html(
        '<div class="sm-empty">'
        f'<div class="sm-big">{escape(icon)}</div>'
        f"<h3>{escape(title)}</h3>{paragraphs}"
        "</div>"
    )


def sidebar_brand(role: str) -> None:
    """The ShopMate name at the top of the sidebar, with the role as a small pill."""
    st.html(f'<div class="sm-brand">🛒 ShopMate <span class="sm-role">{escape(role)}</span></div>')

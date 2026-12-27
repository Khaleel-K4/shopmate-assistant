"""The visitor's IP address as the UI sees it, for the API's rate limits (step 6.3).

Streamlit is the only part of the app that talks to the visitor's browser, so it is the
only part that can tell who the visitor is. It passes the address to the API on every
request (chat_client.visitor_header); the rules are in src/shopmate/visitor_ip.py.
"""

import os

import streamlit as st

from shopmate.visitor_ip import address_kind, find_visitor_ip, forwarded_for_shape

# How many proxies in front of the UI append to X-Forwarded-For. 0 (the default, e.g. on
# the laptop) = believe no X-Forwarded-For header at all, since the sender could have
# written all of it. On the AWS server it is 1 (Caddy), set in /etc/shopmate/app.env.
# Read from the environment, not from .env: the UI doesn't load the backend's settings.
TRUSTED_PROXY_HOPS = int(os.environ.get("TRUSTED_PROXY_HOPS", "0"))


def forwarded_for_header() -> str | None:
    """The X-Forwarded-For header Streamlit received, or None."""
    # Several X-Forwarded-For lines mean the same as one line with commas between them.
    return ", ".join(st.context.headers.get_all("X-Forwarded-For")) or None


def current_visitor_ip() -> str | None:
    """This browser tab's visitor address, or None when unknown (e.g. on localhost)."""
    return find_visitor_ip(forwarded_for_header(), st.context.ip_address, TRUSTED_PROXY_HOPS)


def print_visitor_ip_check() -> None:
    """Print what the proxy headers look like, never the addresses (once per login).

    With Caddy as the only trusted proxy, the last entry should be "public".
    Print to the container log because Streamlit hides INFO messages.
    """
    connection = st.context.ip_address
    connection_kind = address_kind(connection) if connection else "none (localhost)"
    print(
        f"[visitor-ip check] X-Forwarded-For: {forwarded_for_shape(forwarded_for_header())}; "
        f"connection: {connection_kind}; TRUSTED_PROXY_HOPS={TRUSTED_PROXY_HOPS}",
        flush=True,
    )

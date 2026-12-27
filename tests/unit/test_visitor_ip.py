"""Unit tests for shopmate.visitor_ip: who the visitor is, for the rate limits (step 6.3)."""

import pytest

from shopmate.visitor_ip import (
    address_kind,
    find_visitor_ip,
    forwarded_for_shape,
    ip_from_forwarded_for,
    parse_ip,
    rate_limit_key,
)

# A visitor who typed a fake address into the header before sending the request.
SPOOFED_THEN_REAL = "6.6.6.6, 203.0.113.7"


def test_one_trusted_proxy_means_the_last_entry_is_the_visitor() -> None:
    assert ip_from_forwarded_for("203.0.113.7", trusted_proxies=1) == "203.0.113.7"


def test_entries_written_by_the_visitor_are_ignored() -> None:
    # Only the last entry was written by the proxy; "6.6.6.6" came from the sender.
    assert ip_from_forwarded_for(SPOOFED_THEN_REAL, trusted_proxies=1) == "203.0.113.7"


def test_two_trusted_proxies_mean_the_second_entry_from_the_end() -> None:
    header = "6.6.6.6, 203.0.113.7, 10.0.0.5"  # 10.0.0.5 = the outer proxy itself

    assert ip_from_forwarded_for(header, trusted_proxies=2) == "203.0.113.7"


def test_no_trusted_proxy_means_the_header_is_ignored() -> None:
    # Without a proxy in front of us, the sender wrote the whole header.
    assert ip_from_forwarded_for("203.0.113.7", trusted_proxies=0) is None


def test_fewer_entries_than_trusted_proxies_is_not_trusted() -> None:
    assert ip_from_forwarded_for("203.0.113.7", trusted_proxies=2) is None


@pytest.mark.parametrize("header", [None, "", "not-an-ip", " , "])
def test_a_missing_or_broken_header_gives_no_address(header: str | None) -> None:
    assert ip_from_forwarded_for(header, trusted_proxies=1) is None


def test_the_trusted_entry_wins_over_the_connection() -> None:
    assert find_visitor_ip("203.0.113.7", "10.0.0.5", trusted_proxies=1) == "203.0.113.7"


def test_without_a_usable_header_the_connection_address_is_used() -> None:
    assert find_visitor_ip(None, "198.51.100.4", trusted_proxies=1) == "198.51.100.4"
    assert find_visitor_ip("garbage", "198.51.100.4", trusted_proxies=1) == "198.51.100.4"


def test_no_address_at_all_on_localhost() -> None:
    # Streamlit reports no address for a visitor on localhost.
    assert find_visitor_ip(None, None, trusted_proxies=0) is None


def test_ipv4_addresses_are_counted_one_by_one() -> None:
    assert rate_limit_key("203.0.113.7") == "203.0.113.7"
    assert rate_limit_key("203.0.113.8") != rate_limit_key("203.0.113.7")


def test_ipv6_addresses_in_the_same_64_block_count_as_one_visitor() -> None:
    first = rate_limit_key("2001:db8:1:2::1")
    other_address_same_home = rate_limit_key("2001:db8:1:2:ffff:ffff:ffff:ffff")
    another_home = rate_limit_key("2001:db8:1:3::1")

    assert first == other_address_same_home == "2001:db8:1:2::/64"
    assert another_home != first


def test_ipv4_written_as_ipv6_counts_as_that_ipv4_address() -> None:
    # Otherwise every IPv4 visitor would land in the same IPv6 /64 block (::ffff:0:0/96).
    assert parse_ip("::ffff:203.0.113.7") == parse_ip("203.0.113.7")
    assert rate_limit_key("::ffff:203.0.113.7") == "203.0.113.7"
    assert rate_limit_key("::ffff:203.0.113.8") != rate_limit_key("::ffff:203.0.113.7")


def test_a_name_that_is_not_an_address_is_counted_as_is() -> None:
    # FastAPI's TestClient connects as "testclient".
    assert rate_limit_key("testclient") == "testclient"


# --- the shape check printed at login (step 6.5): kinds of addresses, never the addresses --


def test_the_shape_says_how_many_entries_and_which_kind() -> None:
    # 8.8.8.8 = a real public address; 10.0.0.5 = a private (internal network) one.
    assert forwarded_for_shape("8.8.8.8, 10.0.0.5") == "2 entries: public, private"
    assert forwarded_for_shape("8.8.8.8") == "1 entry: public"


def test_the_shape_never_contains_an_address() -> None:
    shape = forwarded_for_shape("8.8.8.8, 2001:4860:4860::8888, 10.0.0.5, junk")

    assert shape == "4 entries: public, public, private, not an address"
    for address in ("8.8.8.8", "2001:4860", "10.0.0.5"):
        assert address not in shape


def test_no_header_is_said_plainly() -> None:
    assert forwarded_for_shape(None) == "no X-Forwarded-For header"
    assert address_kind(None) == "not an address"

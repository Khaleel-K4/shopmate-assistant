"""Who is the visitor? Their IP address, for the public demo's rate limits (step 6.3).

A request on the AWS server (deploy/aws) travels like this:
    browser -> Caddy (HTTPS proxy) -> Streamlit (UI) -> FastAPI (API, inside the container)
The API only ever sees Streamlit (127.0.0.1), and Streamlit only sees the proxy. The
visitor's address travels in the X-Forwarded-For header, where each proxy APPENDS the
address it got the connection from. So the entries at the END were written by proxies we
trust; everything before them came from the browser, which means from whoever sent the
request, and can be fake. With N trusted proxies, the visitor is the N-th entry from the end.

The UI reads it (ui/visitor.py) and passes it on in the X-Visitor-IP header. The API
trusts that header only from 127.0.0.1, i.e. from our own UI (api/limits.py).
"""

import ipaddress

VISITOR_IP_HEADER = "X-Visitor-IP"

# A home internet line usually gets a whole /64 block of IPv6 addresses. Counting single
# IPv6 addresses would let one visitor switch to a fresh address whenever they like.
IPV6_PREFIX_LENGTH = 64

IpAddress = ipaddress.IPv4Address | ipaddress.IPv6Address


def parse_ip(text: str | None) -> IpAddress | None:
    """The address in `text`, or None if it isn't one."""
    if not text:
        return None
    try:
        ip = ipaddress.ip_address(text.strip())
    except ValueError:
        return None
    # "::ffff:1.2.3.4" is an IPv4 address written as IPv6 (dual-stack servers do this).
    # Treated as IPv4: otherwise every IPv4 visitor would fall into ONE IPv6 /64 block.
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        return ip.ipv4_mapped
    return ip


def ip_from_forwarded_for(header: str | None, trusted_proxies: int) -> str | None:
    """The visitor's address from an X-Forwarded-For header, or None if it can't be trusted.

    `trusted_proxies` = how many proxies in front of us append to the header. 0 means
    none, and then the header is ignored completely, because the sender wrote all of it.
    """
    if trusted_proxies < 1 or not header:
        return None
    entries = [entry.strip() for entry in header.split(",")]
    if len(entries) < trusted_proxies:
        # Fewer entries than proxies we expect: the request didn't come the way we think.
        return None
    ip = parse_ip(entries[-trusted_proxies])
    return str(ip) if ip is not None else None


def find_visitor_ip(
    forwarded_for: str | None, connection_ip: str | None, trusted_proxies: int
) -> str | None:
    """The visitor's address: from the trusted proxy's entry if there is one, else from
    the connection itself. None when neither is a valid address (e.g. on localhost)."""
    from_header = ip_from_forwarded_for(forwarded_for, trusted_proxies)
    if from_header is not None:
        return from_header
    ip = parse_ip(connection_ip)
    return str(ip) if ip is not None else None


def address_kind(text: str | None) -> str:
    """'public', 'private' or 'not an address': what kind of address, never which one."""
    ip = parse_ip(text)
    if ip is None:
        return "not an address"
    return "public" if ip.is_global else "private"


def forwarded_for_shape(header: str | None) -> str:
    """What an X-Forwarded-For header looks like, WITHOUT the addresses in it.

    E.g. "2 entries: public, private". The UI prints this once per login so the owner
    can check TRUSTED_PROXY_HOPS on the live site. The visitor is the entry
    the trusted proxies wrote, which should be the last PUBLIC one. No address is shown.
    """
    if not header:
        return "no X-Forwarded-For header"
    kinds = [address_kind(entry) for entry in header.split(",")]
    noun = "entry" if len(kinds) == 1 else "entries"
    return f"{len(kinds)} {noun}: {', '.join(kinds)}"


def rate_limit_key(ip_text: str) -> str:
    """What the limits count per: the IPv4 address, or the IPv6 /64 block it belongs to."""
    ip = parse_ip(ip_text)
    if ip is None:
        # Not an address (FastAPI's test client calls itself "testclient"): count it as is.
        return ip_text
    if isinstance(ip, ipaddress.IPv6Address):
        return str(ipaddress.ip_network(f"{ip}/{IPV6_PREFIX_LENGTH}", strict=False))
    return str(ip)

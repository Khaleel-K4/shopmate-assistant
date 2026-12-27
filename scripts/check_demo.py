"""Check the public demo using only its fictional customer account."""

import json
import re
import time
from urllib.request import Request, urlopen

BASE = "https://shopmate-ai.duckdns.org"


def get(path: str, **kwargs) -> bytes:
    with urlopen(Request(BASE + path, **kwargs), timeout=20) as response:
        return response.read()


def check() -> None:
    html = get("/")
    # During migration the previous deployment still has its own monitor.
    if b"Streamlit" in html and get("/_stcore/health").strip() == b"ok":
        print("Legacy Streamlit demo healthy. React rollout pending.")
        return
    script = re.search(rb'src="(/assets/[a-zA-Z0-9_.-]+\.js)"', html)
    if not script or not get(script[1].decode()):
        raise ValueError("React bundle unavailable")
    if json.loads(get("/api/health"))["status"] != "ok":
        raise ValueError("API unhealthy")
    # Exercise the database without putting a production connection string in GitHub.
    login = get(
        "/api/auth/login",
        data=b'{"email":"hala.momani19@example.com","password":"demo1234"}',
        headers={"Content-Type": "application/json"},
    )
    token = json.loads(login)["access_token"]
    orders = json.loads(get("/api/orders", headers={"Authorization": f"Bearer {token}"}))
    if not isinstance(orders, list) or not orders:
        raise ValueError("Expected demo orders")
    print("React, API and demo orders healthy.")


if __name__ == "__main__":
    for attempt in range(3):
        try:
            check()
            break
        except (OSError, ValueError, KeyError):
            if attempt == 2:
                raise
            time.sleep(20)

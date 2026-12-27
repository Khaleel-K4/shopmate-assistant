"""Public logins for the fictional store, shared by the seed script and Streamlit.

Keep these accounts separate from real data and credentials.
"""

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class DemoLogin:
    email: str
    password: str
    role: Literal["customer", "staff"]


# Hala has orders in every status, making her the default customer for the demo.
_CUSTOMER_PASSWORD = "demo1234"
DEMO_CUSTOMER = DemoLogin("hala.momani19@example.com", _CUSTOMER_PASSWORD, "customer")
DEMO_STAFF = DemoLogin("staff@example.com", "staff1234", "staff")

# Every demo login, for the "Demo accounts" list under the email + password form.
ALL_DEMO_LOGINS: tuple[DemoLogin, ...] = (
    DEMO_CUSTOMER,
    DemoLogin("ibrahim.haddad30@example.com", _CUSTOMER_PASSWORD, "customer"),
    DemoLogin("leen.majali05@example.com", _CUSTOMER_PASSWORD, "customer"),
    DEMO_STAFF,
)

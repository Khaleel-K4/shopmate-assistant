"""Bind public demo logins to the generated customers by email before seeding."""

from dataclasses import dataclass

from shopmate.db.users import Role
from shopmate.demo_accounts import ALL_DEMO_LOGINS


@dataclass(frozen=True)
class DemoUser:
    email: str
    password: str
    role: Role
    # The seeded customer this login belongs to (same email); None for staff.
    customer_email: str | None


DEMO_USERS = tuple(
    DemoUser(
        email=login.email,
        password=login.password,
        role=login.role,
        customer_email=login.email if login.role == "customer" else None,
    )
    for login in ALL_DEMO_LOGINS
)

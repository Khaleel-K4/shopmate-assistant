"""The demo accounts must fit the generated data and the users table's rules."""

from shopmate.db.demo_users import DEMO_USERS
from shopmate.db.fake_data import generate_store_data


def test_every_demo_customer_exists_in_the_generated_data() -> None:
    """Otherwise seeding fails (KeyError) and rolls everything back."""
    customer_emails = {customer.email for customer in generate_store_data().customers}

    for user in DEMO_USERS:
        if user.role == "customer":
            assert user.customer_email in customer_emails


def test_roles_match_the_customer_link() -> None:
    """Mirrors the users_customer_id_matches_role CHECK in 003_users.sql."""
    for user in DEMO_USERS:
        if user.role == "customer":
            assert user.customer_email is not None
        else:
            assert user.customer_email is None


def test_emails_are_unique_and_lower_case() -> None:
    emails = [user.email for user in DEMO_USERS]

    assert len(emails) == len(set(emails))
    assert all(email == email.lower() for email in emails)


def test_there_are_at_least_two_customers_and_one_staff() -> None:
    """Two customers for the "A can't see B's orders" demo, one staff for Phases 3-4."""
    roles = [user.role for user in DEMO_USERS]

    assert roles.count("customer") >= 2
    assert roles.count("staff") >= 1

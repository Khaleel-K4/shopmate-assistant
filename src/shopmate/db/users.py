"""Queries on the `users` table (login accounts).

Only the login flow reads password hashes, and only through this module. Every
query uses %s parameters, never string formatting, so an email like
"x' OR '1'='1" is just a strange email, not SQL.
"""

from dataclasses import dataclass, field
from typing import Literal

import psycopg

Role = Literal["customer", "staff"]


@dataclass(frozen=True)
class UserRecord:
    """One row of `users`, as the login endpoint needs it."""

    id: int
    email: str
    password_hash: str = field(repr=False)
    role: Role
    customer_id: int | None  # None for staff


def normalize_email(email: str) -> str:
    """Emails are stored in lower case (a CHECK in 003_users.sql), so compare that way."""
    return email.strip().lower()


def get_user_by_email(conn: psycopg.Connection, email: str) -> UserRecord | None:
    """Return the user with this email, or None if there is none."""
    row = conn.execute(
        "SELECT id, email, password_hash, role, customer_id FROM users WHERE email = %s",
        (normalize_email(email),),
    ).fetchone()
    if row is None:
        return None
    user_id, stored_email, password_hash, role, customer_id = row
    return UserRecord(
        id=user_id,
        email=stored_email,
        password_hash=password_hash,
        role=role,
        customer_id=customer_id,
    )


def insert_user(
    conn: psycopg.Connection,
    email: str,
    password_hash: str,
    role: Role,
    customer_id: int | None,
) -> int:
    """Insert one user and return its new id. Takes a hash: callers hash first."""
    row = conn.execute(
        "INSERT INTO users (email, password_hash, role, customer_id)"
        " VALUES (%s, %s, %s, %s) RETURNING id",
        (normalize_email(email), password_hash, role, customer_id),
    ).fetchone()
    return row[0]

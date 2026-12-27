"""Fill the database in DATABASE_URL with the fake store data.

Usage (from the repository root, after scripts/migrate.py):
    uv run python scripts/seed.py           # refuses if the store tables already have data
    uv run python scripts/seed.py --reset   # DESTRUCTIVE: deletes all store rows, then seeds

The data is the same on every run (fixed random seed and fixed reference date).
"""

import argparse
import sys

import psycopg

from shopmate.config import get_settings
from shopmate.db.connection import describe_database, get_connection
from shopmate.db.demo_users import DEMO_USERS
from shopmate.db.fake_data import generate_store_data
from shopmate.db.seed import DatabaseNotEmptyError, seed_database
from shopmate.invoices.fake_invoices import SUPPLIERS


def main() -> int:
    """Generate the data, write it, print a summary. Returns the process exit code."""
    parser = argparse.ArgumentParser(description="Seed the database with fake store data.")
    parser.add_argument(
        "--reset",
        action="store_true",
        help="delete ALL existing store rows first (customers, orders, users, invoices, ...)",
    )
    args = parser.parse_args()
    print(f"Database: {describe_database(get_settings().database_url)}")

    data = generate_store_data()
    item_count = sum(len(order.items) for order in data.orders)

    try:
        with get_connection() as conn:
            seed_database(conn, data, DEMO_USERS, SUPPLIERS, reset=args.reset)
    except DatabaseNotEmptyError as error:
        print(error, file=sys.stderr)
        return 1
    except psycopg.errors.UndefinedTable:
        print("The tables don't exist yet. Run scripts/migrate.py first.", file=sys.stderr)
        return 1
    except psycopg.OperationalError as error:
        print(f"Could not connect to the database: {error}", file=sys.stderr)
        print("Check DATABASE_URL in .env and that the Supabase project isn't paused.")
        return 1

    print(
        f"Seeded {len(data.customers)} customers, {len(data.products)} products, "
        f"{len(data.orders)} orders, {item_count} order items, {len(DEMO_USERS)} demo logins "
        f"and {len(SUPPLIERS)} suppliers."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())

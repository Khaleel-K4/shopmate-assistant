"""Conversation memory for the customer agent (step 2.6).

LangGraph's checkpointer saves the graph's state (the message list) after every step,
under a "thread id". Running the agent again with the same thread id continues from
the saved messages, so a follow-up like "and when will it arrive?" has its context.

Who may load a thread (architecture rule 2):
    thread_id = "user-<user_id from the token>:<conversation_id from the UI>"
The UI only chooses the conversation part, a random UUID. The user part always comes
from the verified token. So if user B sends user A's conversation id, B lands in
"user-B:<that id>", a different, empty thread. No thread starting with "user-A" can
ever be reached with B's token, and no ownership lookup is needed.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from uuid import UUID

from langgraph.checkpoint.postgres import PostgresSaver
from psycopg import sql
from psycopg.rows import dict_row

from shopmate.db.connection import get_connection

# The tables PostgresSaver.setup() creates (its own schema, versioned by the library).
CHECKPOINTER_TABLES = (
    "checkpoints",
    "checkpoint_blobs",
    "checkpoint_writes",
    "checkpoint_migrations",
)


def thread_id_for(user_id: int, conversation_id: str) -> str:
    """Build the checkpointer thread id for this user's conversation.

    Raises ValueError unless conversation_id is a UUID: it becomes part of a key, so
    only a known, harmless shape is accepted.
    """
    conversation = UUID(conversation_id)
    return f"user-{user_id}:{conversation}"


@contextmanager
def postgres_checkpointer() -> Iterator[PostgresSaver]:
    """A checkpointer on its own short-lived connection (one per chat request).

    PostgresSaver needs autocommit (each saved step is committed on its own) and rows
    as dicts (it reads columns by name).
    """
    with get_connection(autocommit=True) as conn:
        conn.row_factory = dict_row
        yield PostgresSaver(conn)


def setup_checkpointer_tables() -> None:
    """Create or upgrade the checkpointer's tables, then turn on Row Level Security.

    setup() is the library's own migration runner (safe to re-run). It creates the
    tables WITHOUT RLS, and on Supabase that would expose every saved conversation
    through the public REST API. Same fix as in 001_init.sql: RLS on, no policies.
    Our backend connects as the table owner, which RLS doesn't apply to.
    """
    with get_connection(autocommit=True) as conn:
        conn.row_factory = dict_row
        PostgresSaver(conn).setup()
        for table in CHECKPOINTER_TABLES:
            conn.execute(
                sql.SQL("ALTER TABLE {} ENABLE ROW LEVEL SECURITY").format(sql.Identifier(table))
            )

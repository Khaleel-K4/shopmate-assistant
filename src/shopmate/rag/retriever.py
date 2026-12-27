"""Retrieval: find the policy chunks most relevant to a customer's question.

The question is embedded as an E5 *query* and compared with the stored *passage*
embeddings. Because the model is multilingual, an Arabic question finds the English
policy text that answers it.
"""

import psycopg
from langchain_core.embeddings import Embeddings

from shopmate.rag.store import RetrievedChunk, find_nearest_chunks

# How many chunks to hand the LLM. 4 sections is ~1,500 words at most: enough to
# cover questions that touch two policies, small enough to keep the prompt focused.
DEFAULT_TOP_K = 4


def retrieve(
    conn: psycopg.Connection, embeddings: Embeddings, question: str, k: int = DEFAULT_TOP_K
) -> list[RetrievedChunk]:
    """Return the k chunks closest in meaning to `question`, best first."""
    return find_nearest_chunks(conn, embeddings.embed_query(question), k)

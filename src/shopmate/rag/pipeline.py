"""The full policy Q&A pipeline:
question -> (Arabic? translate to English) -> retrieve chunks -> LLM answer with citations.

This is where the real pieces (database, embedding model, LLMs) are plugged together.
The parts it calls are tested on their own with fakes; this function is what the API
calls, and what API tests replace with a mock.
"""

from functools import lru_cache

from langchain_core.language_models import BaseChatModel

from shopmate.db.connection import get_connection
from shopmate.llm import get_chat_model
from shopmate.rag.answer import RagAnswer, answer_question
from shopmate.rag.embeddings import get_embeddings
from shopmate.rag.query_translation import to_english_search_query
from shopmate.rag.retriever import retrieve
from shopmate.rag.store import RetrievedChunk


@lru_cache
def get_answer_model() -> BaseChatModel:
    """One chat model object for the whole process (it holds an HTTP client)."""
    return get_chat_model("main")


@lru_cache
def get_translation_model() -> BaseChatModel:
    """Translating a question is an easy job: the cheaper lite model is enough."""
    return get_chat_model("lite")


def answer_policy_question(question: str) -> RagAnswer:
    """Answer a customer question from the store policies."""
    # The DB connection inside search_policies is closed before the answer call: no
    # reason to hold it for the seconds the model takes to reply.
    chunks = search_policies(question)

    # The ORIGINAL question goes to the answer step, so Arabic gets an Arabic reply.
    return answer_question(question, chunks, get_answer_model())


def search_policies(query: str) -> list[RetrievedChunk]:
    """Find the policy chunks for `query`, translating Arabic to English first.

    Used by the pipeline above and by the agent's search_policies tool. The agent is
    asked to search in English, but we don't rely on it: an Arabic query still gets
    translated here because the policy documents are in English.
    """
    search_query = to_english_search_query(query, get_translation_model())
    with get_connection() as conn:
        return retrieve(conn, get_embeddings(), search_query)

"""POST /chat: the customer support agent (step 2.8).

Each request: who is asking comes from the token (never from the body), the tools
are built for that customer, and the conversation continues from the Postgres
checkpointer under a thread id that starts with the token's user id. So a customer
can only ever see their own orders and their own conversation.
"""

import logging
from collections.abc import Callable
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status

from shopmate.agents.customer_agent import AgentReply, run_customer_agent
from shopmate.agents.memory import postgres_checkpointer, thread_id_for
from shopmate.api.limits import RequestLimits, get_request_limits
from shopmate.api.schemas import ChatRequest, ChatResponse
from shopmate.auth.dependencies import require_customer
from shopmate.auth.tokens import TokenUser
from shopmate.observability import trace_request
from shopmate.rag.pipeline import get_answer_model
from shopmate.tools.customer_tools import build_customer_tools

logger = logging.getLogger(__name__)

router = APIRouter(tags=["chat"])

# (message, user from the token, conversation id) -> the agent's reply
AnswerFunction = Callable[[str, TokenUser, str], AgentReply]

UNAVAILABLE_MESSAGE = "The assistant is temporarily unavailable. Please try again in a minute."


def answer_with_agent(message: str, user: TokenUser, conversation_id: str) -> AgentReply:
    """Run the real agent for this customer, continuing their saved conversation."""
    if user.customer_id is None:
        # require_customer already guarantees this; checked so the type is clear.
        raise ValueError("The customer agent needs a customer token")

    tools = build_customer_tools(user.customer_id)
    thread_id = thread_id_for(user.user_id, conversation_id)
    # One short-lived DB connection for this request's memory, closed when done.
    with postgres_checkpointer() as checkpointer:
        return run_customer_agent(message, get_answer_model(), tools, checkpointer, thread_id)


def get_answer_function() -> AnswerFunction:
    """FastAPI dependency: what answers messages. Tests replace it with a fake."""
    return answer_with_agent


@router.post("/chat")
def chat(
    request: ChatRequest,
    user: Annotated[TokenUser, Depends(require_customer)],
    answer: Annotated[AnswerFunction, Depends(get_answer_function)],
    limits: Annotated[RequestLimits, Depends(get_request_limits)],
) -> ChatResponse:
    """Answer the customer's message, using tools when needed.

    `user` comes from the verified token (401 without one, 403 for staff). Over a rate
    limit: 429 before anything runs (api/limits.py).

    A plain `def` (not `async def`): the agent blocks on the DB and the LLM, and
    FastAPI runs plain functions in a thread pool so other requests aren't stuck.
    """
    conversation_id = str(request.conversation_id)
    with limits.ai_request(user.user_id):
        try:
            # One Langfuse trace per message (a no-op without Langfuse keys); the
            # conversation id groups the messages of one chat into a session.
            with trace_request(
                "chat", user.user_id, session_id=conversation_id, request_input=request.message
            ) as trace:
                reply = answer(request.message, user, conversation_id)
                trace.set_output(reply.answer)
        except Exception as error:
            logger.error("Answering a chat message failed (%s)", type(error).__name__)
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, UNAVAILABLE_MESSAGE) from None

    return ChatResponse(
        answer=reply.answer,
        citations=reply.citations,
        answered=reply.answered,
        tool_activity=reply.tool_activity,
    )

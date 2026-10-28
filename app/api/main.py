"""FastAPI application: authentication routes, conversation history and the chat endpoints.

Layer: API entry point. Run with ``uvicorn app.api.main:app``. At import it builds the app, sets
CORS (origins from ``CORS_ALLOWED_ORIGINS``; only in development may it fall back to any origin;
credentials are off because tokens travel in the ``Authorization`` header), then fails fast if
the JWT settings are unsafe or Redis has no password outside development, and creates the
conversation log repository, the history service and the LangGraph graph.

Routes:
    - ``POST /api/auth/login``: client, username, password, optional branch. Errors: 401 invalid
      credentials, 429 locked (with ``Retry-After``), 403 branch not permitted, 503 control
      database or Redis unavailable.
    - ``POST /api/auth/refresh``: rotates the refresh token (401 when expired, used or no longer
      permitted; 503 when a store is down).
    - ``POST /api/auth/logout``: revokes the session, answers 204 (503 if Redis is down).
    - ``GET /api/chat/quick-questions``, ``POST /api/chat/quick``: fixed questions, no LLM.
    - ``GET /api/conversations``, ``GET /api/conversations/{id}``: the caller's own history only.
      A missing conversation and another user's conversation give the same 404.
    - ``POST /api/chat/stream``: runs the agent graph and streams server-sent events.

Every route except the three auth routes depends on ``get_current_user``. The user id, client
id and branch scope for a chat turn come only from the verified token; the request supplies the
message and an optional conversation id. Errors inside a stream are logged and the client gets a
generic message, never the exception text. Blocking work runs in a threadpool.

Depends on:
    - ``app.agent``: graph, turn config and the turn-start config key.
    - ``app.api.auth``, ``app.api.models``, ``app.api.quick_questions_handler``: same package.
    - ``app.auth``: error types, ``AuthService`` and the cached service factories.
    - ``app.config``, ``app.logger``, ``app.memory.redis_client``: settings, logging, Redis check.
    - ``app.models.conversation_turn``: ``TurnStatus``.
    - ``app.repositories``, ``app.services``: history and turn-log persistence.
    - ``app.usage.callback``: token and cost collection per turn.
    - ``fastapi``, ``sse_starlette``, ``langchain_core``: web framework, streaming, messages.

Used by:
    - Entry point: ``scripts/run_api.sh``, ``scripts/launch_main.sh`` and ``python -m
      app.api.main`` start it with uvicorn.
    - ``tests.test_auth_api``, ``tests.test_conversation_history``: import it and override
      dependencies.

Notes:
    - Importing this module has side effects (graph and repository construction).
    - A quick-question failure other than an unknown id is logged to the turn log and re-raised
      (HTTP 500).
"""

import json
from datetime import datetime, timezone
from uuid import UUID, uuid4

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from langchain_core.messages import AIMessage, ToolMessage
from sse_starlette.sse import EventSourceResponse

from app.agent.config_keys import TURN_STARTED_AT_KEY
from app.agent.graph import build_graph
from app.agent.turn_config import build_turn_config
from app.api.auth import get_current_user
from app.api.health import router as health_router
from app.api.middleware import RequestContextMiddleware
from app.api.models import (
    ChatRequest,
    ConversationListResponse,
    ConversationResponse,
    LoginRequest,
    QuickQuestionRequest,
    RefreshRequest,
    TokenResponse,
)
from app.api.quick_questions_handler import QUICK_QUESTIONS, execute_quick_question
from app.api.rate_limit import enforce_rate_limit
from app.auth.errors import (
    BranchNotPermittedError,
    DirectoryUnavailableError,
    InvalidCredentialsError,
    InvalidRefreshTokenError,
    SessionStoreUnavailableError,
    TooManyAttemptsError,
    TooManyBranchesError,
)
from app.auth.factory import get_auth_service, get_token_service
from app.auth.login_service import AuthService, LoginResult
from app.config import get_settings
from app.logger.console import ConsoleLogger
from app.memory.redis_client import validate_redis_settings
from app.models.conversation_history import ConversationOwner
from app.models.conversation_turn import TurnStatus
from app.repositories.conversation_history_repository import ConversationHistoryReadError
from app.repositories.factory import (
    create_conversation_history_repository,
    create_conversation_log_repository,
)
from app.services.conversation_history_service import (
    DEFAULT_PAGE_SIZE,
    MAX_PAGE_SIZE,
    ConversationHistoryService,
    ConversationNotFoundError,
)
from app.services.direct_turn_log_service import DirectTurnLogService
from app.services.user_service import UserContext
from app.startup_checks import enforce_production_settings
from app.usage.callback import UsageCallbackHandler

logger = ConsoleLogger(name="API")
DEVELOPMENT_ENV = "development"
ANY_ORIGIN = "*"
GENERIC_STREAM_ERROR = "The request could not be completed."


def allowed_cors_origins() -> list[str]:
    """Configured origins; development alone may fall back to any origin."""
    settings = get_settings()
    origins = [o.strip() for o in settings.CORS_ALLOWED_ORIGINS.split(",") if o.strip()]
    if not origins and settings.APP_ENV.lower() == DEVELOPMENT_ENV:
        return [ANY_ORIGIN]
    return origins


settings = get_settings()
enforce_production_settings(settings)  # production: refuse to start with unsafe settings
_docs_enabled = (
    settings.ENABLE_API_DOCS
    if settings.ENABLE_API_DOCS is not None
    else settings.APP_ENV.lower() == DEVELOPMENT_ENV
)

app = FastAPI(
    title="COPOMIS AI Backend",
    docs_url="/docs" if _docs_enabled else None,
    redoc_url="/redoc" if _docs_enabled else None,
    openapi_url="/openapi.json" if _docs_enabled else None,
)

# Tokens travel in the Authorization header, so cookies (credentialed CORS) stay off.
app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_cors_origins(),
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.add_middleware(RequestContextMiddleware, hsts=settings.APP_ENV.lower() == "production")
app.include_router(health_router)

get_token_service()  # fail fast at startup if the signing key is missing or unsafe
validate_redis_settings(settings)  # outside development Redis must require a password
conversation_log_repository = create_conversation_log_repository()
direct_turn_log = DirectTurnLogService(conversation_log_repository)
conversation_history_service = ConversationHistoryService(create_conversation_history_repository())
graph = build_graph(conversation_repository=conversation_log_repository)
QUICK_QUESTION_TEXT_BY_ID = {q["id"]: q["question"] for q in QUICK_QUESTIONS}


@app.post("/api/auth/login", response_model=TokenResponse)
async def login(req: LoginRequest, auth: AuthService = Depends(get_auth_service)):
    """
    Authenticate a user of one client and issue a signed access token.
    The client is named here only; afterwards it comes from the token.
    """
    try:
        result = await run_in_threadpool(
            auth.login, req.client_id, req.username, req.password.get_secret_value(), req.branch_id
        )
    except InvalidCredentialsError:
        raise HTTPException(
            status_code=401, detail="Invalid credentials", headers={"WWW-Authenticate": "Bearer"}
        )
    except TooManyAttemptsError as exc:
        raise HTTPException(
            status_code=429,
            detail="Too many failed attempts. Try again later.",
            headers={"Retry-After": str(exc.retry_after_seconds)},
        )
    except (BranchNotPermittedError, TooManyBranchesError) as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except (DirectoryUnavailableError, SessionStoreUnavailableError):
        logger.error("Login unavailable: control database or session store unreachable")
        raise HTTPException(status_code=503, detail="Sign-in is temporarily unavailable")
    return _token_response(result)


@app.post("/api/auth/refresh", response_model=TokenResponse)
async def refresh_session(req: RefreshRequest, auth: AuthService = Depends(get_auth_service)):
    """
    Exchange a refresh token for a new access token and a new refresh token.
    The old refresh token stops working; presenting it again ends the whole session.
    """
    try:
        result = await run_in_threadpool(auth.refresh, req.refresh_token.get_secret_value())
    except InvalidRefreshTokenError:
        raise HTTPException(
            status_code=401, detail="Session expired", headers={"WWW-Authenticate": "Bearer"}
        )
    except (DirectoryUnavailableError, SessionStoreUnavailableError):
        logger.error("Refresh unavailable: control database or session store unreachable")
        raise HTTPException(status_code=503, detail="Sign-in is temporarily unavailable")
    return _token_response(result)


@app.post("/api/auth/logout", status_code=204)
async def logout(req: RefreshRequest, auth: AuthService = Depends(get_auth_service)):
    """End the login session: the refresh token can no longer be used. Always answers 204."""
    try:
        await run_in_threadpool(auth.logout, req.refresh_token.get_secret_value())
    except SessionStoreUnavailableError:
        raise HTTPException(status_code=503, detail="Sign-out is temporarily unavailable")


def _owner_of(user: UserContext) -> ConversationOwner:
    """The (client, user) pair that owns this caller's conversations, from the verified token."""
    return ConversationOwner(client_id=user.client_id, user_id=user.user_id)


def _token_response(result: LoginResult) -> TokenResponse:
    principal = result.principal
    return TokenResponse(
        access_token=result.token.access_token,
        token_type="bearer",
        expires_in=result.token.expires_in,
        refresh_token=result.refresh.token,
        refresh_expires_in=result.refresh.expires_in,
        client_id=principal.client_id,
        user_id=principal.user_id,
        full_name=principal.full_name,
        scope=principal.scope.value,
        allowed_branches=list(principal.branches),
    )


@app.get("/api/chat/quick-questions")
async def get_quick_questions(user: UserContext = Depends(get_current_user)):
    """Return the list of quick questions for the frontend UI."""
    return [{"id": q["id"], "question": q["question"]} for q in QUICK_QUESTIONS]


@app.post("/api/chat/quick")
async def quick_chat(req: QuickQuestionRequest, user: UserContext = Depends(enforce_rate_limit)):
    """Return the immediate response for a quick question using pre-optimized SQL queries."""
    started_at = datetime.now(timezone.utc)
    question_text = QUICK_QUESTION_TEXT_BY_ID.get(req.question_id, req.question_id)

    async def log_turn(response: str, status: TurnStatus) -> None:
        await run_in_threadpool(
            direct_turn_log.log_quick_question,
            user.client_id,
            user.user_id,
            user.full_name,
            question_text,
            response,
            started_at,
            req.question_id,
            status,
        )

    try:
        # Defaults to '2025-07-15' internally as requested by the data context
        response_md = await run_in_threadpool(execute_quick_question, req.question_id, user)
    except ValueError as e:
        await log_turn(str(e), TurnStatus.ERROR)
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        await log_turn(f"Quick question failed: {type(e).__name__}", TurnStatus.ERROR)
        raise
    await log_turn(response_md, TurnStatus.OK)
    return {"response": response_md}


@app.get("/api/conversations", response_model=ConversationListResponse)
async def list_conversations(
    limit: int = Query(DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
    before: datetime | None = Query(
        None, description="Cursor: the `next_before` of the previous page"
    ),
    user: UserContext = Depends(get_current_user),
):
    """The authenticated user's previous chats, newest activity first."""
    if before is not None and before.tzinfo is None:
        before = before.replace(tzinfo=timezone.utc)
    try:
        page = await run_in_threadpool(
            conversation_history_service.list_conversations, _owner_of(user), limit, before
        )
    except ConversationHistoryReadError:
        raise HTTPException(
            status_code=503, detail="Conversation history is temporarily unavailable"
        )
    return ConversationListResponse.from_page(page)


@app.get("/api/conversations/{conversation_id}", response_model=ConversationResponse)
async def get_conversation(conversation_id: UUID, user: UserContext = Depends(get_current_user)):
    """All turns of one of the authenticated user's chats, oldest first."""
    try:
        turns = await run_in_threadpool(
            conversation_history_service.get_conversation, _owner_of(user), conversation_id
        )
    except ConversationNotFoundError:
        # Same answer for "missing" and "someone else's": existence is never leaked.
        raise HTTPException(status_code=404, detail="Conversation not found")
    except ConversationHistoryReadError:
        raise HTTPException(
            status_code=503, detail="Conversation history is temporarily unavailable"
        )
    return ConversationResponse.from_turns(str(conversation_id), turns)


@app.post("/api/chat/stream")
async def chat_stream(req: ChatRequest, user: UserContext = Depends(enforce_rate_limit)):
    """
    Stream the LLM response.
    Uses Server-Sent Events (SSE) to push tokens to the frontend in real-time.
    """
    conversation_id = str(req.conversation_id or uuid4())
    usage_collector = UsageCallbackHandler()

    async def event_generator():
        # Configuration enforces branch access and memory isolation per user.
        # The thread id embeds the user id, so a conversation id can never reach
        # another user's memory or log rows.
        config = build_turn_config(
            user.user_id,
            user.full_name,
            user.allowed_branches,
            conversation_id,
            usage_collector,
            client_id=user.client_id,
            all_branches=user.all_branches,
        )

        try:
            # We use astream with stream_mode="messages" because the graph nodes
            # are currently synchronous and don't natively stream LLM tokens.
            # This captures the node outputs as they are generated.
            async for msg, metadata in graph.astream(
                {"user_input": req.message}, config=config, stream_mode="messages"
            ):
                node_name = metadata.get("langgraph_node")

                # If a tool was called, we can optionally notify the frontend
                if isinstance(msg, ToolMessage):
                    yield {
                        "event": "tool_start",
                        "data": json.dumps({"tool": msg.name or "database_query"}),
                    }

                # The list of nodes that generate the final AI response intended for the user
                FINAL_OUTPUT_NODES = {
                    "conversational_node",
                    "scope_guard_node",
                    "balance_executor_node",
                    "ratio_executor_node",
                    "trend_executor_node",
                    "anomaly_executor_node",
                    "comparison_executor_node",
                    "report_orchestrator_node",
                    "graceful_fallback_node",
                    "security_fallback_node",
                }

                if isinstance(msg, AIMessage) and msg.content and node_name in FINAL_OUTPUT_NODES:
                    content = msg.content
                    # If it returns a chart SVG, send it as a special chart event
                    if isinstance(content, str) and content.startswith("CHART_SVG:"):
                        svg = content[len("CHART_SVG:") :]
                        yield {
                            "event": "chart",
                            "data": json.dumps({"svg": svg, "title": "Generated Chart"}),
                        }
                    else:
                        # Stream the text back. We yield it all at once since it's already generated.
                        yield {"event": "token", "data": json.dumps({"text": content})}

        except Exception as e:
            logger.error(
                "Chat stream failed",
                metadata={"client_id": user.client_id, "user_id": user.user_id, "error": repr(e)},
            )
            await run_in_threadpool(
                direct_turn_log.log_failed_turn,
                user.client_id,
                user.user_id,
                user.full_name,
                config["configurable"][TURN_STARTED_AT_KEY],
                conversation_id,
            )
            yield {"event": "error", "data": json.dumps({"detail": GENERIC_STREAM_ERROR})}

        yield {"event": "done", "data": json.dumps({"conversation_id": conversation_id})}

    return EventSourceResponse(event_generator())


if __name__ == "__main__":
    import uvicorn

    # Auto-reload only for local development; production runs through the launch scripts.
    uvicorn.run(
        "app.api.main:app",
        host=settings.API_HOST,
        port=settings.API_PORT,
        reload=settings.APP_ENV.lower() == DEVELOPMENT_ENV,
    )

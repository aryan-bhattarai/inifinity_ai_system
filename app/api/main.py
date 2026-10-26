import json
import asyncio
from datetime import datetime, timezone
from uuid import UUID, uuid4

from fastapi import FastAPI, Depends, HTTPException, Query
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from sse_starlette.sse import EventSourceResponse
from langchain_core.messages import HumanMessage, AIMessage, ToolMessage

from app.api.auth import create_access_token, get_current_user
from app.api.models import (
    ChatRequest,
    ConversationListResponse,
    ConversationResponse,
    LoginRequest,
    QuickQuestionRequest,
    TokenResponse,
)
from app.api.quick_questions_handler import QUICK_QUESTIONS, execute_quick_question
from app.services.user_service import UserService, UserContext
from app.agent.config_keys import TURN_STARTED_AT_KEY
from app.agent.graph import build_graph
from app.agent.turn_config import build_turn_config
from app.models.conversation_turn import TurnStatus
from app.repositories.conversation_history_repository import ConversationHistoryReadError
from app.repositories.factory import (
    create_conversation_history_repository,
    create_conversation_log_repository,
)
from app.services.conversation_history_service import (
    ConversationHistoryService,
    ConversationNotFoundError,
    DEFAULT_PAGE_SIZE,
    MAX_PAGE_SIZE,
)
from app.services.direct_turn_log_service import DirectTurnLogService
from app.usage.callback import UsageCallbackHandler

app = FastAPI(title="COPOMIS AI Backend")

# Enable CORS for frontend clients
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

user_service = UserService()
conversation_log_repository = create_conversation_log_repository()
direct_turn_log = DirectTurnLogService(conversation_log_repository)
conversation_history_service = ConversationHistoryService(create_conversation_history_repository())
graph = build_graph(conversation_repository=conversation_log_repository)
QUICK_QUESTION_TEXT_BY_ID = {q["id"]: q["question"] for q in QUICK_QUESTIONS}

@app.post("/api/auth/login", response_model=TokenResponse)
async def login(req: LoginRequest):
    """
    Authenticate a user. 
    Currently uses existing database users and bypasses strict password 
    validation for demo purposes.
    """
    try:
        ctx = user_service.get_user_context(req.user_id)
        
        token = create_access_token(data={"sub": ctx.user_id})
        return TokenResponse(
            access_token=token,
            token_type="bearer",
            user_id=ctx.user_id,
            full_name=ctx.full_name,
            allowed_branches=list(ctx.allowed_branches)
        )
    except ValueError:
        raise HTTPException(status_code=401, detail="User not found or inactive")

@app.get("/api/chat/quick-questions")
async def get_quick_questions(user: UserContext = Depends(get_current_user)):
    """Return the list of quick questions for the frontend UI."""
    return [{"id": q["id"], "question": q["question"]} for q in QUICK_QUESTIONS]

@app.post("/api/chat/quick")
async def quick_chat(req: QuickQuestionRequest, user: UserContext = Depends(get_current_user)):
    """Return the immediate response for a quick question using pre-optimized SQL queries."""
    started_at = datetime.now(timezone.utc)
    question_text = QUICK_QUESTION_TEXT_BY_ID.get(req.question_id, req.question_id)

    def log_turn(response: str, status: TurnStatus) -> None:
        direct_turn_log.log_quick_question(
            user.user_id, user.full_name, question_text, response,
            started_at, req.question_id, status,
        )

    try:
        # Defaults to '2025-07-15' internally as requested by the data context
        response_md = execute_quick_question(req.question_id, user)
    except ValueError as e:
        log_turn(str(e), TurnStatus.ERROR)
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        log_turn(f"Quick question failed: {type(e).__name__}", TurnStatus.ERROR)
        raise
    log_turn(response_md, TurnStatus.OK)
    return {"response": response_md}

@app.get("/api/conversations", response_model=ConversationListResponse)
async def list_conversations(
    limit: int = Query(DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
    before: datetime | None = Query(None, description="Cursor: the `next_before` of the previous page"),
    user: UserContext = Depends(get_current_user),
):
    """The authenticated user's previous chats, newest activity first."""
    if before is not None and before.tzinfo is None:
        before = before.replace(tzinfo=timezone.utc)
    try:
        page = await run_in_threadpool(
            conversation_history_service.list_conversations, user.user_id, limit, before
        )
    except ConversationHistoryReadError:
        raise HTTPException(status_code=503, detail="Conversation history is temporarily unavailable")
    return ConversationListResponse.from_page(page)

@app.get("/api/conversations/{conversation_id}", response_model=ConversationResponse)
async def get_conversation(conversation_id: UUID, user: UserContext = Depends(get_current_user)):
    """All turns of one of the authenticated user's chats, oldest first."""
    try:
        turns = await run_in_threadpool(
            conversation_history_service.get_conversation, user.user_id, conversation_id
        )
    except ConversationNotFoundError:
        # Same answer for "missing" and "someone else's": existence is never leaked.
        raise HTTPException(status_code=404, detail="Conversation not found")
    except ConversationHistoryReadError:
        raise HTTPException(status_code=503, detail="Conversation history is temporarily unavailable")
    return ConversationResponse.from_turns(str(conversation_id), turns)

@app.post("/api/chat/stream")
async def chat_stream(req: ChatRequest, user: UserContext = Depends(get_current_user)):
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
            user.user_id, user.full_name, user.allowed_branches,
            conversation_id, usage_collector,
        )

        try:
            # We use astream with stream_mode="messages" because the graph nodes
            # are currently synchronous and don't natively stream LLM tokens.
            # This captures the node outputs as they are generated.
            async for msg, metadata in graph.astream({"user_input": req.message}, config=config, stream_mode="messages"):
                node_name = metadata.get("langgraph_node")
                
                # If a tool was called, we can optionally notify the frontend
                if isinstance(msg, ToolMessage):
                    yield {
                        "event": "tool_start",
                        "data": json.dumps({"tool": msg.name or "database_query"})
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
                    "security_fallback_node"
                }

                if isinstance(msg, AIMessage) and msg.content and node_name in FINAL_OUTPUT_NODES:
                    content = msg.content
                    # If it returns a chart SVG, send it as a special chart event
                    if isinstance(content, str) and content.startswith("CHART_SVG:"):
                        svg = content[len("CHART_SVG:"):]
                        yield {
                            "event": "chart",
                            "data": json.dumps({"svg": svg, "title": "Generated Chart"})
                        }
                    else:
                        # Stream the text back. We yield it all at once since it's already generated.
                        yield {
                            "event": "token",
                            "data": json.dumps({"text": content})
                        }
                    
        except Exception as e:
            direct_turn_log.log_failed_turn(
                user.user_id, user.full_name,
                config["configurable"][TURN_STARTED_AT_KEY], conversation_id,
            )
            yield {
                "event": "error",
                "data": json.dumps({"detail": str(e)})
            }
            
        yield {
            "event": "done",
            "data": json.dumps({"conversation_id": conversation_id})
        }

    return EventSourceResponse(event_generator())

if __name__ == "__main__":
    import uvicorn
    from app.config import get_settings
    settings = get_settings()
    uvicorn.run("app.api.main:app", host=settings.API_HOST, port=settings.API_PORT, reload=True)

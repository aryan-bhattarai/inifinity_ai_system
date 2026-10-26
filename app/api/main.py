import json
import asyncio
from fastapi import FastAPI, Depends, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from sse_starlette.sse import EventSourceResponse
from langchain_core.messages import HumanMessage, AIMessage, ToolMessage

from app.api.auth import create_access_token, get_current_user
from app.api.models import LoginRequest, TokenResponse, ChatRequest, QuickQuestionRequest
from app.api.quick_questions_handler import QUICK_QUESTIONS, execute_quick_question
from app.services.user_service import UserService, UserContext
from app.agent.graph import build_graph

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
graph = build_graph()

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
    try:
        # Defaults to '2025-07-15' internally as requested by the data context
        response_md = execute_quick_question(req.question_id, user)
        return {"response": response_md}
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))

@app.post("/api/chat/stream")
async def chat_stream(req: ChatRequest, user: UserContext = Depends(get_current_user)):
    """
    Stream the LLM response.
    Uses Server-Sent Events (SSE) to push tokens to the frontend in real-time.
    """
    async def event_generator():
        # Configuration enforces branch access and memory isolation per user
        config = {
            "configurable": {
                "thread_id": f"user_{user.user_id}",
                "user_context": {
                    "user_id": user.user_id,
                    "full_name": user.full_name,
                    "allowed_branches": list(user.allowed_branches)
                }
            }
        }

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
            yield {
                "event": "error",
                "data": json.dumps({"detail": str(e)})
            }
            
        yield {
            "event": "done",
            "data": "{}"
        }

    return EventSourceResponse(event_generator())

if __name__ == "__main__":
    import uvicorn
    from app.config import get_settings
    settings = get_settings()
    uvicorn.run("app.api.main:app", host=settings.API_HOST, port=settings.API_PORT, reload=True)

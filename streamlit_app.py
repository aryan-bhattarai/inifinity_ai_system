"""Streamlit demo frontend: chat with the LangGraph agent and browse past conversations.

Entry-point script run by Streamlit (re-executed top to bottom on every user interaction). It keeps
the compiled graph, chat history, conversation id, user service and history service in
``st.session_state``. The sidebar "Login (Demo)" is the LEGACY user picker: the operator selects a
user from ``UserService.list_users`` and the app builds that user's context (user id, full name,
allowed branches) directly, with NO password, NO JWT and NO client id. It therefore runs the
single-tenant legacy path and must never be exposed outside a trusted demo environment.

For each question it builds the per-turn config with ``build_turn_config`` (including a
``UsageCallbackHandler`` and a ``StreamlitTokenHandler`` as ``presenter_callback`` so tokens stream
into a placeholder), invokes the graph synchronously and renders the new messages: AI text, tool
calls, tool results (JSON), SVG charts (tool messages starting with ``CHART_SVG:``) and the query
tag (category, intent, complexity). Charts and tags are stored as dicts in the chat history so they
re-render on the next run. Past chats come from ``ConversationHistoryService`` (scoped to the
selected user); opening one reloads its text turns and continues under the same conversation id.
Switching profile starts a new chat so one user's chat is never shown to another.

Depends on:
    - ``app.agent.graph``: ``build_graph`` compiles the agent.
    - ``app.agent.turn_config``: ``build_turn_config`` builds the LangGraph config for a turn.
    - ``app.repositories.factory``: ``create_conversation_history_repository`` for past chats.
    - ``app.services.conversation_history_service``: ``ConversationHistoryService`` listing/loading.
    - ``app.services.user_service``: ``UserService`` lists demo users and builds their context.
    - ``app.usage.callback``: ``UsageCallbackHandler`` collects token usage for the turn.
    - ``streamlit``, ``dotenv``, ``langchain_core``: UI, ``.env`` loading, message types.

Used by:
    - ``run_streamlit.bat`` and ``scripts/run_streamlit.sh`` start it with ``streamlit run``.
    - Not imported by any other module.

Notes:
    - This talks to the LIVE database, LLM provider and Guard server configured in ``.env``.
    - The streaming handler only updates the UI; the final answer is rendered from graph state.
"""

import base64
import json
from uuid import uuid4

import streamlit as st
from dotenv import load_dotenv
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from app.agent.graph import build_graph
from app.agent.turn_config import build_turn_config
from app.models.conversation_history import ConversationOwner
from app.repositories.factory import create_conversation_history_repository
from app.services.conversation_history_service import ConversationHistoryService
from app.services.user_service import UserService
from app.usage.callback import UsageCallbackHandler

# Ensure environment variables are loaded
load_dotenv()

HISTORY_PAGE_SIZE = 15


class StreamlitTokenHandler(BaseCallbackHandler):
    """LangChain callback that streams LLM tokens into a Streamlit placeholder."""

    def __init__(self, placeholder):
        """Keep the Streamlit placeholder to write into and start with empty text."""
        self.placeholder = placeholder
        self.text = ""

    def on_llm_new_token(self, token: str, **kwargs) -> None:
        """Append the token and redraw the text with a cursor mark."""
        self.text += token
        self.placeholder.markdown(self.text + "▌")

    def on_llm_end(self, response, **kwargs) -> None:
        """Redraw the final text without the cursor mark."""
        self.placeholder.markdown(self.text)


st.set_page_config(page_title="COPOMIS AI", page_icon="🏦", layout="wide")
st.title("🏦 COPOMIS AI — Enterprise Analytics")
st.markdown("---")

# Initialize graph and state
if "graph_app" not in st.session_state:
    st.session_state.graph_app = build_graph()

if "chat_history" not in st.session_state:
    st.session_state.chat_history = []


if "conversation_id" not in st.session_state:
    st.session_state.conversation_id = str(uuid4())

if "active_user_id" not in st.session_state:
    st.session_state.active_user_id = None


# Initialize UserService
if "user_service" not in st.session_state:
    st.session_state.user_service = UserService()

if "history_service" not in st.session_state:
    st.session_state.history_service = ConversationHistoryService(
        create_conversation_history_repository()
    )


def start_new_chat() -> None:
    """Begin a fresh conversation: new conversation id and empty chat history."""
    st.session_state.conversation_id = str(uuid4())
    st.session_state.chat_history = []


def open_past_chat(conversation_id: str) -> None:
    """Loads a stored conversation (text only) and continues it under the same id."""
    user_id = st.session_state.current_user_context["user_id"]
    owner = ConversationOwner(client_id="", user_id=user_id)  # the demo has no client
    turns = st.session_state.history_service.get_conversation(owner, conversation_id)
    history = []
    for turn in turns:
        history.append(HumanMessage(content=turn.user_message))
        history.append(AIMessage(content=turn.assistant_response))
    st.session_state.chat_history = history
    st.session_state.conversation_id = conversation_id


def render_past_chats(user_id: str) -> None:
    """Render the sidebar list of the user's past chats (newest first) and a new-chat button."""
    st.header("💬 Your chats")
    st.button("➕ New chat", on_click=start_new_chat, use_container_width=True)
    try:
        owner = ConversationOwner(client_id="", user_id=user_id)  # the demo has no client
        page = st.session_state.history_service.list_conversations(owner, limit=HISTORY_PAGE_SIZE)
    except Exception as e:
        st.warning(f"Could not load previous chats: {e}")
        return
    if not page.items:
        st.caption("No previous chats yet.")
    for item in page.items:
        is_current = item.conversation_id == st.session_state.conversation_id
        st.button(
            f"{'▶ ' if is_current else ''}{item.title}",
            key=f"chat_{item.conversation_id}",
            help=f"{item.turn_count} message(s) · {item.last_activity_at:%Y-%m-%d %H:%M} UTC",
            on_click=open_past_chat,
            args=(item.conversation_id,),
            use_container_width=True,
        )


with st.sidebar:
    st.header("🔑 Login (Demo)")
    try:
        users = st.session_state.user_service.list_users()
        user_options = {f"{u['user_id']} - {u['full_name']}": u["user_id"] for u in users}

        selected_label = st.selectbox("Select User Profile", options=list(user_options.keys()))

        if selected_label:
            user_id = user_options[selected_label]
            ctx = st.session_state.user_service.get_user_context(user_id)

            st.session_state.current_user_context = {
                "user_id": ctx.user_id,
                "full_name": ctx.full_name,
                "allowed_branches": list(ctx.allowed_branches),
            }

            st.success(f"Logged in as: {ctx.full_name}")
            st.info(f"Authorized Branches: {', '.join(ctx.allowed_branches)}")

            # Never show one user's chat to another after switching profiles.
            if st.session_state.active_user_id != ctx.user_id:
                st.session_state.active_user_id = ctx.user_id
                start_new_chat()

            st.markdown("---")
            render_past_chats(ctx.user_id)

    except Exception as e:
        st.error(f"Failed to load users: {e}")

# Render Chat History
for msg in st.session_state.chat_history:
    if isinstance(msg, HumanMessage):
        with st.chat_message("user"):
            st.write(msg.content)

    elif isinstance(msg, AIMessage):
        if msg.content:
            with st.chat_message("assistant"):
                st.write(msg.content)
        if hasattr(msg, "tool_calls") and msg.tool_calls:
            for tool in msg.tool_calls:
                with st.expander(f"⚙️ Action Triggered: {tool['name']}"):
                    st.json(tool["args"])

    elif isinstance(msg, ToolMessage):
        with st.expander(f"✅ Data Fetched: {msg.name}"):
            try:
                parsed = json.loads(msg.content)
                st.json(parsed)
            except (json.JSONDecodeError, TypeError):
                st.write(msg.content)

    elif isinstance(msg, dict):
        if msg.get("type") == "chart":
            try:
                if "svg" in msg:
                    st.components.v1.html(msg["svg"], height=550)
                elif "base64" in msg:
                    # Legacy support
                    image_bytes = base64.b64decode(msg["base64"])
                    st.image(image_bytes, caption=msg.get("title", "Chart"))
            except Exception:
                st.warning("Failed to render chart.")
        elif msg.get("type") == "tag":
            tag = msg["tag"]
            with st.chat_message("assistant"):
                st.markdown("---")
                cols = st.columns(3)
                cols[0].caption(f"**Category:** 📂 {tag.get('category', '')}")
                cols[1].caption(f"**Intent:** 🎯 {tag.get('intent', '')}")
                cols[2].caption(f"**Complexity:** 📊 {tag.get('complexity', '')}")

# Handle New User Input
if prompt := st.chat_input("Ask a question about the cooperative's finances..."):
    with st.chat_message("user"):
        st.write(prompt)

    st.session_state.chat_history.append(HumanMessage(content=prompt))

    # Placeholder for streaming the final response
    with st.chat_message("assistant"):
        stream_placeholder = st.empty()
        stream_handler = StreamlitTokenHandler(stream_placeholder)

    # Execute Graph
    with st.spinner("Analyzing data..."):
        try:
            # Get current user context
            user_ctx = st.session_state.get("current_user_context", None)
            if not user_ctx:
                raise RuntimeError("Select a user profile before chatting.")

            config = build_turn_config(
                user_ctx["user_id"],
                user_ctx["full_name"],
                user_ctx["allowed_branches"],
                st.session_state.conversation_id,
                UsageCallbackHandler(),
                extra_configurable={"presenter_callback": stream_handler},
            )
            final_state = st.session_state.graph_app.invoke({"user_input": prompt}, config=config)

            # Clear streaming placeholder
            stream_placeholder.empty()

            # Extract new messages from this turn
            messages = final_state.get("messages", [])
            human_indices = [i for i, m in enumerate(messages) if isinstance(m, HumanMessage)]
            if human_indices:
                new_messages = messages[human_indices[-1] + 1 :]
            else:
                new_messages = []

            for msg in new_messages:
                st.session_state.chat_history.append(msg)

                if isinstance(msg, AIMessage):
                    if msg.content:
                        with st.chat_message("assistant"):
                            st.write(msg.content)
                    if hasattr(msg, "tool_calls") and msg.tool_calls:
                        for tool in msg.tool_calls:
                            with st.expander(f"⚙️ Action Triggered: {tool['name']}"):
                                st.json(tool["args"])

                elif isinstance(msg, ToolMessage):
                    # Check for chart in tool response
                    if msg.content and msg.content.startswith("CHART_SVG:"):
                        svg_data = msg.content[len("CHART_SVG:") :]
                        st.components.v1.html(svg_data, height=550)
                        # Store in history for re-rendering
                        st.session_state.chat_history.append(
                            {"type": "chart", "svg": svg_data, "title": "Chart"}
                        )
                    else:
                        with st.expander(f"✅ Data Fetched: {msg.name}"):
                            try:
                                parsed = json.loads(msg.content)
                                st.json(parsed)
                            except (json.JSONDecodeError, TypeError):
                                st.write(msg.content)

            # Display query tag if available
            query_tag = final_state.get("query_tag")
            if query_tag:
                st.session_state.chat_history.append({"type": "tag", "tag": query_tag})
                with st.chat_message("assistant"):
                    st.markdown("---")
                    cols = st.columns(3)
                    cols[0].caption(f"**Category:** 📂 {query_tag.get('category', '')}")
                    cols[1].caption(f"**Intent:** 🎯 {query_tag.get('intent', '')}")
                    cols[2].caption(f"**Complexity:** 📊 {query_tag.get('complexity', '')}")

            # Refresh the sidebar so a new chat appears in the list immediately.
            st.rerun()

        except Exception as e:
            st.error(f"Execution Error: {e}")

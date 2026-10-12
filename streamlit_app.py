import base64
import json

import streamlit as st
from dotenv import load_dotenv

# Ensure environment variables are loaded
load_dotenv()

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from app.agent.graph import build_graph
from app.services.user_service import UserService


class StreamlitTokenHandler(BaseCallbackHandler):
    def __init__(self, placeholder):
        self.placeholder = placeholder
        self.text = ""

    def on_llm_new_token(self, token: str, **kwargs) -> None:
        self.text += token
        self.placeholder.markdown(self.text + "▌")

    def on_llm_end(self, response, **kwargs) -> None:
        self.placeholder.markdown(self.text)


st.set_page_config(page_title="COPOMIS AI", page_icon="🏦", layout="wide")
st.title("🏦 COPOMIS AI — Enterprise Analytics")
st.markdown("---")

# Initialize graph and state
if "graph_app" not in st.session_state:
    st.session_state.graph_app = build_graph()

if "chat_history" not in st.session_state:
    st.session_state.chat_history = []


# Initialize UserService
if "user_service" not in st.session_state:
    st.session_state.user_service = UserService()

with st.sidebar:
    st.header("🔑 Login (Demo)")
    try:
        users = st.session_state.user_service.list_users()
        user_options = {f"{u['user_id']} - {u['full_name']}": u['user_id'] for u in users}
        
        selected_label = st.selectbox(
            "Select User Profile",
            options=list(user_options.keys())
        )
        
        if selected_label:
            user_id = user_options[selected_label]
            ctx = st.session_state.user_service.get_user_context(user_id)
            
            st.session_state.current_user_context = {
                "user_id": ctx.user_id,
                "full_name": ctx.full_name,
                "allowed_branches": list(ctx.allowed_branches)
            }
            
            st.success(f"Logged in as: {ctx.full_name}")
            st.info(f"Authorized Branches: {', '.join(ctx.allowed_branches)}")
            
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
            thread_id = f"user_{user_ctx['user_id']}" if user_ctx else "streamlit_user"
            
            config = {
                "configurable": {
                    "thread_id": thread_id,
                    "presenter_callback": stream_handler,
                    "user_context": user_ctx,
                }
            }
            final_state = st.session_state.graph_app.invoke(
                {"user_input": prompt}, config=config
            )

            # Clear streaming placeholder
            stream_placeholder.empty()

            # Extract new messages from this turn
            messages = final_state.get("messages", [])
            human_indices = [
                i for i, m in enumerate(messages) if isinstance(m, HumanMessage)
            ]
            if human_indices:
                new_messages = messages[human_indices[-1] + 1:]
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
                        svg_data = msg.content[len("CHART_SVG:"):]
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
                st.session_state.chat_history.append(
                    {"type": "tag", "tag": query_tag}
                )
                with st.chat_message("assistant"):
                    st.markdown("---")
                    cols = st.columns(3)
                    cols[0].caption(f"**Category:** 📂 {query_tag.get('category', '')}")
                    cols[1].caption(f"**Intent:** 🎯 {query_tag.get('intent', '')}")
                    cols[2].caption(f"**Complexity:** 📊 {query_tag.get('complexity', '')}")

        except Exception as e:
            st.error(f"Execution Error: {e}")

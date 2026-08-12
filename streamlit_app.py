import streamlit as st
import json
import redis
import plotly.io as pio
from dotenv import load_dotenv

# Ensure environment variables are loaded
load_dotenv()

from langchain_core.messages import HumanMessage, AIMessage, ToolMessage
from langchain_core.callbacks import BaseCallbackHandler
from app.agent.graph import build_graph

class StreamlitTokenHandler(BaseCallbackHandler):
    def __init__(self, placeholder):
        self.placeholder = placeholder
        self.text = ""

    def on_llm_new_token(self, token: str, **kwargs) -> None:
        self.text += token
        self.placeholder.markdown(self.text + "▌")
        
    def on_llm_end(self, response, **kwargs) -> None:
        self.placeholder.markdown(self.text)


st.set_page_config(page_title="INFINITY AI", page_icon="🚀", layout="wide")
st.title("🚀 INFINITY AI - Enterprise Orchestrator")
st.markdown("---")

# Initialize graph and state
if "graph_app" not in st.session_state:
    st.session_state.graph_app = build_graph()
    
if "chat_history" not in st.session_state:
    st.session_state.chat_history = []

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
                # Pretty print JSON if possible
                parsed = json.loads(msg.content)
                st.json(parsed)
            except:
                st.write(msg.content)
                
    elif isinstance(msg, dict) and msg.get("type") == "chart":
        fig = pio.from_json(msg["json"])
        st.plotly_chart(fig, width='stretch')

# Handle New User Input
if prompt := st.chat_input("Ask a question about the branches or dashboard..."):
    # Display user input
    with st.chat_message("user"):
        st.write(prompt)
        
    st.session_state.chat_history.append(HumanMessage(content=prompt))
    
    # Placeholder for streaming the final response
    with st.chat_message("assistant"):
        stream_placeholder = st.empty()
        stream_handler = StreamlitTokenHandler(stream_placeholder)
        
    # Execute Graph
    with st.spinner("Analyzing data and generating SQL..."):
        try:
            config = {
                "configurable": {
                    "thread_id": "streamlit_user",
                    "presenter_callback": stream_handler
                }
            }
            final_state = st.session_state.graph_app.invoke({"user_input": prompt}, config=config)
            
            # Clear the temporary streaming placeholder to avoid duplication 
            # since the new_messages loop will render the final text permanently.
            stream_placeholder.empty()
            
            # The backend state returns the *pruned* memory array. 
            # We just need to extract the newly generated AI/Tool messages to show in the UI.
            # Since the user input was exactly 1 message, everything after the user input in the final state is new for this turn.
            # Actually, the safest way is to find the LAST HumanMessage in final_state and take everything after it.
            messages = final_state.get("messages", [])
            human_indices = [i for i, m in enumerate(messages) if isinstance(m, HumanMessage)]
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
                    with st.expander(f"✅ Data Fetched: {msg.name}"):
                        try:
                            parsed = json.loads(msg.content)
                            st.json(parsed)
                        except:
                            st.write(msg.content)
                            
            # Check for generated chart in Redis
            from app.config import get_settings
            try:
                settings = get_settings()
                r = redis.Redis.from_url(settings.REDIS_URL, decode_responses=True)
                chart_key = "chart_output:streamlit_user"
                chart_json = r.get(chart_key)
                if chart_json:
                    r.delete(chart_key) # Clean up immediately
                    
                    # Store it in session state history so it persists across rerenders
                    st.session_state.chat_history.append({"type": "chart", "json": chart_json})
                    
                    # Render it immediately
                    fig = pio.from_json(chart_json)
                    st.plotly_chart(fig, width='stretch')
            except Exception as e:
                st.error(f"Failed to load chart from Redis: {e}")
                            
        except Exception as e:
            st.error(f"Execution Error: {e}")

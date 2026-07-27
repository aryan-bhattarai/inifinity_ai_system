import streamlit as st
import json
from dotenv import load_dotenv

# Ensure environment variables are loaded
load_dotenv()

from langchain_core.messages import HumanMessage, AIMessage, ToolMessage
from app.agent.graph import build_graph

st.set_page_config(page_title="INFINITY AI", page_icon="🚀", layout="wide")
st.title("🚀 INFINITY AI - Enterprise Orchestrator")
st.markdown("---")

# Initialize graph and state
if "graph_app" not in st.session_state:
    st.session_state.graph_app = build_graph()
    
if "thread_state" not in st.session_state:
    st.session_state.thread_state = {"messages": []}

# Render Chat History
for msg in st.session_state.thread_state["messages"]:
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

# Handle New User Input
if prompt := st.chat_input("Ask a question about the branches or dashboard..."):
    # Display user input
    with st.chat_message("user"):
        st.write(prompt)
        
    st.session_state.thread_state["messages"].append(HumanMessage(content=prompt))
    
    # Execute Graph
    with st.spinner("Analyzing data and generating SQL..."):
        try:
            final_state = st.session_state.graph_app.invoke(st.session_state.thread_state)
            
            # Find and render ONLY the new messages
            new_messages = final_state["messages"][len(st.session_state.thread_state["messages"]):]
            
            for msg in new_messages:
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
                            
            # Save state
            st.session_state.thread_state = final_state
            
        except Exception as e:
            st.error(f"Execution Error: {e}")

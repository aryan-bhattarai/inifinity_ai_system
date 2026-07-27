import os
import json
from dotenv import load_dotenv

load_dotenv()

from langchain_core.messages import HumanMessage, AIMessage, ToolMessage
from app.agent.graph import build_graph

def print_messages(messages):
    for msg in messages:
        if isinstance(msg, HumanMessage):
            print(f"\n👤 USER: {msg.content}")
        elif isinstance(msg, AIMessage):
            if msg.content:
                print(f"\n🤖 AI: {msg.content}")
            if hasattr(msg, "tool_calls") and msg.tool_calls:
                for tool in msg.tool_calls:
                    print(f"\n🛠️  [TOOL CALLED]: {tool['name']} | Args: {tool['args']}")
        elif isinstance(msg, ToolMessage):
            content_str = str(msg.content)
            try:
                parsed = json.loads(content_str)
                formatted = json.dumps(parsed, indent=2)
                snippet = formatted[:500] + ("\n... [TRUNCATED]" if len(formatted) > 500 else "")
            except:
                snippet = content_str[:500] + ("... [TRUNCATED]" if len(content_str) > 500 else "")
            print(f"\n✅ [API RESPONSE from {msg.name}]:\n{snippet}")

def main():
    print("=" * 60)
    print("🚀 INFINITY AI - ENTERPRISE LANGGRAPH ORCHESTRATOR 🚀")
    print("=" * 60)
    
    app = build_graph()
    thread_state = {"messages": []}
    
    user_input = "Use the get_dashboard_bulk_count tool to fetch the massive historical bulk dataset, and tell me the highest number of borrowers we have ever had on a single day."
    print(f"\n> Ask a question: {user_input}")
    
    thread_state["messages"].append(HumanMessage(content=user_input))
    print("\nThinking...")
    
    try:
        final_state = app.invoke(thread_state)
        new_messages = final_state["messages"][1:]
        print_messages(new_messages)
    except Exception as e:
        print(f"\n❌ [ERROR]: {e}")

if __name__ == "__main__":
    main()

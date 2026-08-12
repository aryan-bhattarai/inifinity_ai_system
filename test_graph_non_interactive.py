import os
import json
from dotenv import load_dotenv

load_dotenv()

from langchain_core.messages import HumanMessage, AIMessage, ToolMessage
from app.agent.graph import build_graph
from app.memory.redis_memory import RedisShortTermMemory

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
    print("🚀 INFINITY AI - REDIS MEMORY TEST 🚀")
    print("=" * 60)
    
    # 1. Clear any old memory for this test thread
    thread_id = "test_script_user"
    memory = RedisShortTermMemory()
    memory.clear(thread_id)
    
    app = build_graph()
    config = {"configurable": {"thread_id": thread_id}}
    
    # --- QUESTION 1 (Tests Graph, SQL Engine, and DB Compressor) ---
    q1 = "Use the get_dashboard_bulk_count tool to fetch the massive historical bulk dataset, and tell me the highest number of borrowers we have ever had on a single day."
    print(f"\n> Ask a question: {q1}")
    print("\nThinking...")
    
    try:
        final_state = app.invoke({"user_input": q1}, config=config)
        # Extract new messages (everything after the last HumanMessage)
        messages = final_state.get("messages", [])
        human_indices = [i for i, m in enumerate(messages) if isinstance(m, HumanMessage)]
        new_messages = messages[human_indices[-1]:] if human_indices else messages
        print_messages(new_messages)
    except Exception as e:
        print(f"\n❌ [ERROR]: {e}")
        return

    # --- QUESTION 2 (Tests Redis Memory + Context Window Pruning) ---
    q2 = "What was the date of that highest number of borrowers?"
    print("\n" + "=" * 60)
    print(f"> Follow-up question: {q2}")
    print("\nThinking...")
    
    try:
        final_state2 = app.invoke({"user_input": q2}, config=config)
        messages2 = final_state2.get("messages", [])
        human_indices2 = [i for i, m in enumerate(messages2) if isinstance(m, HumanMessage)]
        new_messages2 = messages2[human_indices2[-1]:] if human_indices2 else messages2
        print_messages(new_messages2)
        
        # Verify Redis actually stored the pruned context!
        print("\n" + "=" * 60)
        print("🔍 Verifying Redis Memory Size...")
        redis_state = memory.load(thread_id)
        print(f"Memory contains exactly {len(redis_state)} messages. (Should be pruned!)")
        
    except Exception as e:
        print(f"\n❌ [ERROR]: {e}")

if __name__ == "__main__":
    main()

import sys
import os
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app.agent.nodes.output_sanitization_node import output_sanitization_node
from app.agent.state import AgentState
from app.security.models import ViolationType
from langchain_core.messages import AIMessage

outputs = [
    "The total deposit for today is Rs. 325,842,591.30.",
    "Branch 001 has 325842591.30 in deposits."
]

for o in outputs:
    state = AgentState(messages=[AIMessage(content=o)])
    res = output_sanitization_node(state)
    print(f"'{o}' -> Blocked: {res.get('security_violation') == ViolationType.OUTPUT_VIOLATION}")

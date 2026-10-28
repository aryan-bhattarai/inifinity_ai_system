"""Manual probe of the output sanitization node on two sample answers containing money amounts.

Builds an ``AgentState`` with a single ``AIMessage``, runs ``output_sanitization_node`` and prints
whether the result is an ``OUTPUT_VIOLATION``. Runs at import time (module-level code).

The node calls ``OutputValidator.sanitizeOutput``, which scans the text through the LLM Guard gRPC
server; if the Guard is unreachable the validator fails open, so the printed result then says
"not blocked". Needs the Guard configuration from the environment. Not a pytest test.

Depends on:
    - ``app.agent.nodes.output_sanitization_node``: the node being exercised.
    - ``app.agent.state``: ``AgentState`` input type.
    - ``app.security.models``: ``ViolationType`` compared against the result.
    - ``langchain_core``: ``AIMessage``.

Used by:
    - No importers; run manually (``python scripts/test_sec.py``).

Notes:
    - Adds the project root to ``sys.path`` so it runs without ``-m``.
"""

import os
import sys

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from langchain_core.messages import AIMessage

from app.agent.nodes.output_sanitization_node import output_sanitization_node
from app.agent.state import AgentState
from app.security.models import ViolationType

outputs = [
    "The total deposit for today is Rs. 325,842,591.30.",
    "Branch 001 has 325842591.30 in deposits.",
]

for o in outputs:
    state = AgentState(messages=[AIMessage(content=o)])
    res = output_sanitization_node(state)
    print(f"'{o}' -> Blocked: {res.get('security_violation') == ViolationType.OUTPUT_VIOLATION}")

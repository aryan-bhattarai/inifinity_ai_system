"""Builders for the tenant-, user- and branch-scoped short-term memory thread id.

Provides ``scope_fingerprint`` (a short stable hash of a user's branch scope: either "all
branches" or the sorted set of allowed branch codes) and ``build_thread_id`` (client, user,
scope fingerprint and conversation id joined into one id). Each part is percent-encoded so the
separator cannot occur inside a part, which means two different tuples can never collide, no
matter what a user id or conversation id contains.

Tenancy and isolation: memory saved under one scope is never loaded under another. A user whose
rights narrow or are revoked gets a different scope fingerprint, so they cannot read answers
produced for a wider scope. The client part is the tenant boundary; it may be empty only for
the legacy single-client demo. User id, scope and conversation id must be non-empty
(``ValueError`` otherwise).

Depends on:
    - ``hashlib`` and ``urllib.parse``: SHA-256 hashing and percent-encoding.

Used by:
    - ``app.agent.turn_config``: builds the thread id for every turn.
    - ``tests/test_memory_isolation.py``: collision and isolation tests.
"""

import hashlib
from collections.abc import Iterable
from urllib.parse import quote

FINGERPRINT_CHARS = 16
_ALL_BRANCHES_MARKER = "ALL"
_BRANCH_LIST_MARKER = "BRANCHES"


def scope_fingerprint(all_branches: bool, branches: Iterable[str]) -> str:
    """Short, stable hash of a user's branch scope.

    Memory recorded under one scope is never loaded under another, so a narrower
    login (or revoked rights) cannot read answers produced for a wider scope.
    """
    if all_branches:
        canonical = _ALL_BRANCHES_MARKER
    else:
        canonical = f"{_BRANCH_LIST_MARKER}:{','.join(sorted(set(branches)))}"
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:FINGERPRINT_CHARS]


def build_thread_id(client_id: str, user_id: str, scope: str, conversation_id: str) -> str:
    """Memory thread id: client, user, scope and conversation, each percent-encoded.

    Encoding removes the separator from every part, so two different tuples can never
    produce the same id (no matter what characters a user id or conversation id holds).
    The client may be empty only for the legacy single-client demo.
    """
    if not user_id or not scope or not conversation_id:
        raise ValueError("user id, scope and conversation id are required for a memory thread")
    return ":".join(
        [
            f"client_{quote(client_id, safe='')}",
            f"user_{quote(user_id, safe='')}",
            f"scope_{quote(scope, safe='')}",
            f"conv_{quote(conversation_id, safe='')}",
        ]
    )

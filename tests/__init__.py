"""Test package marker for the INFINITY AI test suite.

Makes ``tests`` an importable package so test modules can share helpers with absolute imports such
as ``from tests.auth_support import ...``. The package holds pytest/unittest modules (one per area:
authentication, tenancy, memory, security, usage and cost, conversation log and history, LLM
service, metrics, quick questions) and the shared fake/builder module ``tests/auth_support.py``.

Used by:
    - pytest and ``unittest`` discovery; the test modules import ``tests.auth_support``.
"""

# Tests package marker

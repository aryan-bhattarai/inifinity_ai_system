"""Refuses to start the service in production with an unsafe or incomplete configuration.

Operations layer. ``production_problems`` inspects a ``Settings`` object and returns one plain
sentence per problem; ``enforce_production_settings`` raises ``StartupConfigurationError`` listing
ALL of them at once (so an operator fixes the file in one pass, not one error at a time). Nothing
is checked unless ``APP_ENV`` is ``production``: development and test environments keep their
relaxed defaults. The checks encode the security rules of ``AGENTS.md``: no wildcard CORS, the LLM
Guard fails closed, neither the data connection nor the audit connection is the ``sa`` administrator, the
conversation log is on with its own write-only login, the control database is configured, at least one client is served,
and the interactive API docs are not exposed. Secret values are never put into messages.

Depends on:
    - ``app.api.rate_limit``: ``parse_rate_limit`` validates the ``RATE_LIMIT`` setting.
    - ``app.config``: ``Settings``.

Used by:
    - ``app.api.main``: calls ``enforce_production_settings`` at import (service start).
    - ``tests/test_startup_checks.py``.

Notes:
    - JWT key strength and the Redis password are enforced separately, at the point of use
      (``app.auth.token_service.build_token_settings`` and ``app.memory.redis_client``).
"""

from app.api.rate_limit import parse_rate_limit
from app.config import Settings

PRODUCTION_ENV = "production"
ADMIN_LOGIN_NAMES = frozenset({"sa"})
ANY_ORIGIN = "*"


class StartupConfigurationError(Exception):
    """The configuration is unsafe or incomplete for the environment; the service must not start."""


def production_problems(settings: Settings) -> list[str]:
    """One sentence per production-readiness problem; empty when the settings are acceptable."""
    if settings.APP_ENV.lower() != PRODUCTION_ENV:
        return []
    problems: list[str] = []

    origins = [o.strip() for o in settings.CORS_ALLOWED_ORIGINS.split(",") if o.strip()]
    if not origins or ANY_ORIGIN in origins:
        problems.append(
            "CORS_ALLOWED_ORIGINS must list the real frontend origins (no '*', not empty)"
        )
    if settings.LLM_GUARD_FAIL_OPEN:
        problems.append("LLM_GUARD_FAIL_OPEN must be false: unscanned text must not reach users")
    if settings.SQL_USER and settings.SQL_USER.strip().lower() in ADMIN_LOGIN_NAMES:
        problems.append("SQL_USER must be a least-privilege login, not the 'sa' administrator")
    if not (
        settings.CONTROL_SQL_DB and settings.CONTROL_SQL_USER and settings.CONTROL_SQL_PASSWORD
    ):
        problems.append("CONTROL_SQL_DB, CONTROL_SQL_USER and CONTROL_SQL_PASSWORD must be set")
    if not [c for c in settings.DATA_SOURCE_CLIENT_IDS.split(",") if c.strip()]:
        problems.append("DATA_SOURCE_CLIENT_IDS must list the clients served by this data source")
    if not settings.CONVERSATION_LOG_ENABLED:
        problems.append("CONVERSATION_LOG_ENABLED must be true: every turn must be audited")
    elif not (settings.SQL_AUDIT_USER and settings.SQL_AUDIT_PASSWORD):
        problems.append("SQL_AUDIT_USER and SQL_AUDIT_PASSWORD must be set for the audit log")
    elif settings.SQL_AUDIT_USER.strip().lower() in ADMIN_LOGIN_NAMES:
        problems.append("SQL_AUDIT_USER must be a write-only login, not the 'sa' administrator")
    if settings.ENABLE_API_DOCS:
        problems.append("ENABLE_API_DOCS must not be true: the interactive docs list every route")
    if settings.API_WORKERS < 1:
        problems.append("API_WORKERS must be at least 1")
    if settings.RATE_LIMIT_ENABLED:
        try:
            parse_rate_limit(settings.RATE_LIMIT)
        except ValueError as exc:
            problems.append(f"RATE_LIMIT is invalid: {exc}")
    return problems


def enforce_production_settings(settings: Settings) -> None:
    """Raises ``StartupConfigurationError`` listing every production problem, if there are any."""
    problems = production_problems(settings)
    if problems:
        listing = "\n".join(f"  - {problem}" for problem in problems)
        raise StartupConfigurationError(
            f"Refusing to start in production with unsafe settings:\n{listing}"
        )

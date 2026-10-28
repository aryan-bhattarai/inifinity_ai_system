"""Liveness and readiness endpoints for load balancers, orchestrators and operators.

API layer. ``GET /healthz`` answers 200 as long as the process is up (liveness: restart it if
this fails). ``GET /readyz`` checks the dependencies a request needs: Redis (sessions, memory,
rate limit), the control database (login) and the data database (answers). It answers 200 with
``status: ready`` only if all three respond, otherwise 503 with ``status: not_ready``; load
balancers should route traffic only to ready instances. The LLM Guard is reported separately
(``llm_guard`` and ``chat_available``) because without it the service still serves login and
history but refuses chat questions (it fails closed). Responses contain only ``ok``/``unavailable``
words, never error text, hostnames or credentials, so the endpoints are safe to leave open.

Depends on:
    - ``app.auth.factory``: ``get_user_directory`` (its ``ping`` checks the control database).
    - ``app.config``: ``LLM_GUARD_FAIL_OPEN`` decides whether chat can run without the guard.
    - ``app.memory.redis_client``: shared Redis client.
    - ``app.security.guard_client``: ``AnalyticsGuardClient`` channel for the guard probe.
    - ``app.services.database_service``: ``DatabaseService`` (data database engine).

Used by:
    - ``app.api.main``: includes the router.
    - ``scripts/launch_main.sh``: waits for ``/readyz`` after starting.
    - ``tests/test_middleware_and_health.py``.

Notes:
    - Each probe has a short timeout so a hung dependency cannot hang the health endpoint, and the
      probes run in parallel so the endpoint answers within the slowest one.
"""

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache

import grpc
from fastapi import APIRouter, Depends
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.auth.factory import get_user_directory
from app.config import get_settings
from app.logger.console import ConsoleLogger
from app.memory.redis_client import get_redis_client
from app.services.database_service import DatabaseService

GUARD_PROBE_TIMEOUT_SECONDS = 1.5
OK = "ok"
UNAVAILABLE = "unavailable"

logger = ConsoleLogger(name="HEALTH")
router = APIRouter(tags=["health"])


class ReadinessProbes:
    """The dependency checks behind ``/readyz``; each probe raises if its dependency is down."""

    def __init__(
        self,
        required: dict[str, Callable[[], None]],
        guard: Callable[[], bool],
        guard_required: bool,
    ) -> None:
        self.required = required
        self.guard = guard
        self.guard_required = guard_required

    def run(self) -> tuple[dict[str, str], bool]:
        """Returns ``({name: ok|unavailable}, all_required_ok)``.

        The probes run in parallel, so /readyz takes as long as the slowest dependency (at most
        the database login timeout), not the sum of them.
        """
        results: dict[str, str] = {}
        with ThreadPoolExecutor(max_workers=max(1, len(self.required))) as pool:
            futures = {name: pool.submit(probe) for name, probe in self.required.items()}
            for name, future in futures.items():
                try:
                    future.result()
                    results[name] = OK
                except (
                    Exception
                ) as exc:  # any failure means "not ready"; the reason stays in the log
                    logger.warning(
                        "Readiness probe failed", metadata={"probe": name, "error": repr(exc)}
                    )
                    results[name] = UNAVAILABLE
        return results, all(value == OK for value in results.values())


def _probe_redis() -> None:
    get_redis_client().ping()


def _probe_data_database() -> None:
    with DatabaseService().engine.connect() as connection:
        connection.execute(text("SELECT 1"))


def _probe_guard() -> bool:
    """True if the LLM Guard channel becomes ready within a short timeout."""
    from app.security.guard_client import AnalyticsGuardClient

    try:
        grpc.channel_ready_future(AnalyticsGuardClient().channel).result(
            timeout=GUARD_PROBE_TIMEOUT_SECONDS
        )
        return True
    except Exception:
        return False


@lru_cache
def get_readiness_probes() -> ReadinessProbes:
    """The real probes, built once per process (tests override this dependency)."""
    return ReadinessProbes(
        required={
            "redis": _probe_redis,
            "control_db": lambda: get_user_directory().ping(),
            "data_db": _probe_data_database,
        },
        guard=_probe_guard,
        guard_required=not get_settings().LLM_GUARD_FAIL_OPEN,
    )


@router.get("/healthz")
async def liveness() -> dict[str, str]:
    """Liveness: the process is running and serving requests."""
    return {"status": OK}


@router.get("/readyz")
async def readiness(probes: ReadinessProbes = Depends(get_readiness_probes)) -> JSONResponse:
    """Readiness: 200 only when Redis, the control database and the data database all respond."""
    checks, ready = await run_in_threadpool(probes.run)
    guard_up = await run_in_threadpool(probes.guard)
    body = {
        "status": "ready" if ready else "not_ready",
        "checks": checks,
        "llm_guard": "up" if guard_up else "down",
        "chat_available": ready and (guard_up or not probes.guard_required),
    }
    return JSONResponse(body, status_code=200 if ready else 503)

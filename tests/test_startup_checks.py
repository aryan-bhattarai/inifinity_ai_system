"""Tests for the production start-up checks (``app.startup_checks``).

Covers: nothing is enforced outside production; a fully safe production configuration passes; each
unsafe setting is reported (wildcard or empty CORS, fail-open guard, the ``sa`` login, missing
control database or served clients, audit log off or without its login, exposed API docs, an
invalid rate limit, no workers); all problems are listed together in one error; and the error text
never contains secret values.

Production module under test: ``app.startup_checks``.

Depends on:
    - ``app.config``: ``Settings`` built without a ``.env`` file; every checked field is set
      explicitly because ``app.config`` also loads the real ``.env`` into the environment.

Used by:
    - pytest / ``unittest`` discovery.
"""

import unittest

from app.config import Settings
from app.startup_checks import (
    StartupConfigurationError,
    enforce_production_settings,
    production_problems,
)

SECRET = "super-secret-value-123"


def good_settings(**overrides) -> Settings:
    """A production configuration that passes every check; override single fields to break it."""
    values = dict(
        LANGCHAIN_PROJECT="t",
        APP_ENV="production",
        CORS_ALLOWED_ORIGINS="https://app.example-bank.com",
        LLM_GUARD_FAIL_OPEN=False,
        SQL_USER="infinity_app_reader",
        SQL_PASSWORD=SECRET,
        CONTROL_SQL_DB="ctl",
        CONTROL_SQL_USER="reader",
        CONTROL_SQL_PASSWORD=SECRET,
        DATA_SOURCE_CLIENT_IDS="bank-a",
        CONVERSATION_LOG_ENABLED=True,
        SQL_AUDIT_USER="audit",
        SQL_AUDIT_PASSWORD=SECRET,
        ENABLE_API_DOCS=False,
        API_WORKERS=2,
        RATE_LIMIT_ENABLED=True,
        RATE_LIMIT="20/minute",
    )
    values.update(overrides)
    return Settings(_env_file=None, **values)


class ProductionChecksTests(unittest.TestCase):
    def test_a_safe_production_configuration_has_no_problems(self) -> None:
        self.assertEqual(production_problems(good_settings()), [])
        enforce_production_settings(good_settings())

    def test_nothing_is_enforced_outside_production(self) -> None:
        unsafe = good_settings(
            APP_ENV="development", LLM_GUARD_FAIL_OPEN=True, SQL_USER="sa", CORS_ALLOWED_ORIGINS=""
        )
        self.assertEqual(production_problems(unsafe), [])

    def test_each_unsafe_setting_is_reported(self) -> None:
        cases = {
            "CORS": dict(CORS_ALLOWED_ORIGINS=""),
            "CORS wildcard": dict(CORS_ALLOWED_ORIGINS="https://a.example,*"),
            "GUARD": dict(LLM_GUARD_FAIL_OPEN=True),
            "sa": dict(SQL_USER="sa"),
            "SA uppercase": dict(SQL_USER=" SA "),
            "CONTROL_SQL_DB": dict(CONTROL_SQL_DB=""),
            "CONTROL_SQL_PASSWORD": dict(CONTROL_SQL_PASSWORD=""),
            "DATA_SOURCE_CLIENT_IDS": dict(DATA_SOURCE_CLIENT_IDS=" , "),
            "CONVERSATION_LOG_ENABLED": dict(CONVERSATION_LOG_ENABLED=False),
            "SQL_AUDIT_USER": dict(SQL_AUDIT_USER=""),
            "audit login is sa": dict(SQL_AUDIT_USER=" SA "),
            "ENABLE_API_DOCS": dict(ENABLE_API_DOCS=True),
            "API_WORKERS": dict(API_WORKERS=0),
            "RATE_LIMIT": dict(RATE_LIMIT="lots"),
        }
        for label, override in cases.items():
            key = next(iter(override)).split("_")[0]
            problems = production_problems(good_settings(**override))
            self.assertEqual(len(problems), 1, f"{label}: {problems}")
            self.assertIn(key.upper(), problems[0].upper(), label)

    def test_a_disabled_rate_limit_is_not_validated(self) -> None:
        self.assertEqual(
            production_problems(good_settings(RATE_LIMIT_ENABLED=False, RATE_LIMIT="nonsense")), []
        )

    def test_all_problems_are_listed_in_one_error(self) -> None:
        bad = good_settings(SQL_USER="sa", LLM_GUARD_FAIL_OPEN=True, CORS_ALLOWED_ORIGINS="*")
        with self.assertRaises(StartupConfigurationError) as raised:
            enforce_production_settings(bad)
        message = str(raised.exception)
        self.assertIn("sa", message)
        self.assertIn("LLM_GUARD_FAIL_OPEN", message)
        self.assertIn("CORS_ALLOWED_ORIGINS", message)
        self.assertEqual(message.count("\n  - "), 3)

    def test_the_error_never_contains_secret_values(self) -> None:
        bad = good_settings(SQL_USER="sa", CONTROL_SQL_DB="")
        with self.assertRaises(StartupConfigurationError) as raised:
            enforce_production_settings(bad)
        self.assertNotIn(SECRET, str(raised.exception))


if __name__ == "__main__":
    unittest.main()

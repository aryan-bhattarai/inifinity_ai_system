# AGENTS.md

## Project Identity

This project is an enterprise AI middleware platform.

It is NOT a chatbot.

It is NOT a demo application.

Every design decision must prioritize production readiness.

---

## Architecture Rules

Never violate the UML architecture.

Never merge responsibilities between modules.

Each module must have a single responsibility.

Respect interface boundaries.

Always prefer composition over inheritance.

Never introduce circular dependencies.

Never bypass abstraction layers.

---

## Security Rules

Security takes priority over convenience.

Never generate code that bypasses SQL validation.

Never execute SQL before validation.

Never trust LLM output.

Always validate.

Always sanitize.

Never expose credentials.

Never hardcode secrets.

Use least privilege database access.

Never assume database permissions.

---

## Database Rules

Database implementation must remain abstract.

Never tightly couple business logic to SQL Server.

Use repository interfaces.

Support future database replacement.

Never assume vendor-specific SQL unless isolated.

---

## LLM Rules

LLMs are replaceable.

Never couple business logic to a specific provider.

Prompt construction must remain modular.

Model configuration must be external.

---

## Caching Rules

Redis is the caching layer.

Semantic caching must remain independent.

Caching logic should never leak into business logic.

---

## Memory Rules

Separate

- Short-term memory
- Long-term memory

Memory implementation should be replaceable.

---

## Code Style

Small classes.

Small functions.

Meaningful names.

Type hints everywhere.

Meaningful exceptions.

Structured logging.

No magic numbers.

No duplicated code.

Prefer dependency injection.

Prefer interfaces.

---

## Testing

Every business module should be testable.

Business logic should not depend on infrastructure.

Avoid hidden dependencies.

---

## Before Implementing

Always explain:

- affected modules
- files to change
- architectural impact
- potential risks

Wait for approval before implementation.

---

## Never

Never redesign the architecture without approval.

Never invent new patterns.

Never simplify enterprise requirements.

Never remove validation.

Never bypass security.

Never assume missing requirements.

Ask if uncertain.
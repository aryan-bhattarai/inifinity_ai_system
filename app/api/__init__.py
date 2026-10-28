# API package
"""HTTP API package: FastAPI application, request/response models and request authentication.

Modules in this package:
    - ``main``: builds the FastAPI app, wires the auth, history and chat routes.
    - ``auth``: the ``get_current_user`` dependency that verifies the bearer access token.
    - ``models``: pydantic request and response bodies with input length/pattern limits.
    - ``quick_questions_handler``: fixed, pre-written SQL answers for the quick-question buttons.

Notes:
    - This package is the outermost layer. It maps domain errors from ``app.auth`` to HTTP
      statuses and never lets a caller choose its own client or branch scope.
"""

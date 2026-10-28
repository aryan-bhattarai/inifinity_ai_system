"""Authentication package: login, access tokens, refresh sessions and the control-database directory.

Modules in this package:
    - ``errors``: exception hierarchy; the API maps each error to one HTTP status.
    - ``models``: ``AccessScope`` and ``Principal`` (the verified identity inside a token).
    - ``directory``: ``UserDirectory`` interface and the ``ClientRecord`` / ``UserRecord`` rows.
    - ``sqlserver_directory``: read-only SQL Server implementation of the directory, plus a
      fail-closed stand-in used when the control database is not configured.
    - ``password``: scrypt password hashing and constant-time verification.
    - ``scope``: branch scope rules (a requested branch can only narrow the user's rights).
    - ``throttle``: Redis-backed login lockout per client and username.
    - ``token_service``: JWT creation and verification, and validation of the JWT settings.
    - ``refresh_store``: Redis store of hashed single-use refresh tokens with reuse detection.
    - ``refresh_service``: starts, renews (rotates) and ends login sessions.
    - ``login_service``: ``AuthService``, the entry point for login, refresh and logout.
    - ``factory``: builds and caches the configured services from settings.

Notes:
    - After login the client id comes only from the signed token, never from the request.
"""

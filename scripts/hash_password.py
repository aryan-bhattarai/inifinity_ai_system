"""Print a password hash suitable for ``control.app_user.password_hash``.

Operator tool for seeding users. It prompts twice for a password with ``getpass`` (hidden input),
refuses mismatching or empty input, and prints the scrypt hash produced by
``ScryptPasswordHasher``. The password itself is never printed, logged or stored. The script does
not touch the database, the network or any server: it only computes a hash locally.

Run from the project root::

    python -m scripts.hash_password

Depends on:
    - ``app.auth.password``: ``ScryptPasswordHasher``, the same hasher the login service uses to
      verify, so the printed value is guaranteed to be verifiable.
    - ``getpass``: hidden password prompt.

Used by:
    - ``docs/auth_and_tenancy.md``: documented as the way to create a hash before inserting a user.
    - Entry point; run manually.

Notes:
    - Exit code 1 on mismatching or empty passwords, 0 on success.
"""

import getpass
import sys

from app.auth.password import ScryptPasswordHasher


def main() -> int:
    """Prompt for a password twice and print its hash; return the process exit code."""
    password = getpass.getpass("Password to hash: ")
    if getpass.getpass("Repeat password: ") != password:
        print("Passwords do not match.", file=sys.stderr)
        return 1
    if not password:
        print("Password must not be empty.", file=sys.stderr)
        return 1
    print(ScryptPasswordHasher().hash(password))
    return 0


if __name__ == "__main__":
    sys.exit(main())

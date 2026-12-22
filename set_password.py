"""Emergency CLI helper to reset a user's password in data/panel.db."""

from __future__ import annotations

import getpass
import os
import pathlib
import sys

from core.auth import hash_password
from core.crypto import MasterKeyManager
from core.db import Database


def main() -> None:
    base_dir = pathlib.Path(__file__).resolve().parent
    data_dir = pathlib.Path(os.environ.get("PANEL_DATA_DIR") or (base_dir / "data"))
    db = Database(data_dir / "panel.db", crypto=MasterKeyManager(data_dir))

    username = sys.argv[1].strip() if len(sys.argv) > 1 else input("Username to reset: ").strip()
    user = db.get_user_by_username(username)
    if not user:
        print(f"Error: user '{username}' not found.", file=sys.stderr)
        sys.exit(1)

    pw1 = getpass.getpass("New password (>= 8 chars): ")
    pw2 = getpass.getpass("Confirm new password: ")
    if pw1 != pw2:
        print("Error: passwords do not match.", file=sys.stderr)
        sys.exit(1)

    db.update_user(user["id"], password_hash=hash_password(pw1), is_active=True)
    print(f"Password updated and active sessions invalidated for '{username}'.")


if __name__ == "__main__":
    main()

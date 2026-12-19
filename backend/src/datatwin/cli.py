from __future__ import annotations

import argparse
import getpass
import sys

from sqlalchemy import func, select

from .config import Settings
from .db import make_engine, make_session_factory, upgrade_database
from .errors import DataTwinError
from .jobs import cleanup_expired
from .models import User
from .security import create_user
from .storage import Storage


def main() -> int:
    parser = argparse.ArgumentParser(prog="datatwin", description="DataTwin local administration")
    parser.add_argument("command", choices=["bootstrap-admin", "create-user", "cleanup"])
    parser.add_argument("username", nargs="?", help="Hosted account username")
    args = parser.parse_args()
    settings = Settings.from_env()
    storage = Storage(settings.data_dir)
    engine = make_engine(settings)
    sessions = make_session_factory(engine)
    upgrade_database(engine)
    try:
        if args.command in {"bootstrap-admin", "create-user"}:
            if settings.mode != "hosted":
                raise DataTwinError(
                    "HOSTED_MODE_REQUIRED", "Account management is only available in hosted mode."
                )
            username = args.username or input("Account username: ")
            password = getpass.getpass("Account password (14+ characters): ")
            repeated = getpass.getpass("Repeat password: ")
            if password != repeated:
                raise DataTwinError("PASSWORD_MISMATCH", "The passwords did not match.")
            with sessions() as db:
                admin_count = (
                    db.scalar(select(func.count()).select_from(User).where(User.role == "admin"))
                    or 0
                )
                if args.command == "bootstrap-admin" and admin_count:
                    raise DataTwinError(
                        "ADMIN_ALREADY_EXISTS",
                        "An administrator already exists. Public admin bootstrap is disabled.",
                        status_code=409,
                    )
                if args.command == "create-user" and not admin_count:
                    raise DataTwinError(
                        "ADMIN_REQUIRED",
                        "Bootstrap the hosted administrator before creating user accounts.",
                        status_code=409,
                    )
                role = "admin" if args.command == "bootstrap-admin" else "user"
                user = create_user(db, username, password, role=role)
                print(
                    f"Created hosted {role} {user.username!r}. Store the credentials in your password manager."
                )
        else:
            with sessions() as db:
                result = cleanup_expired(sessions, storage)
                print("Retention cleanup complete:")
                for resource, count in result.items():
                    print(f"  {resource}: {count}")
    except DataTwinError as exc:
        print(f"{exc.code}: {exc.message}", file=sys.stderr)
        return 2
    finally:
        engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Manage sign-in accounts (storage/users.db). There is no sign-up page: accounts are made here.

    uv run python -m scripts.manage_users add EMAIL --role admin|user   # asks for the password (twice)
    uv run python -m scripts.manage_users list
    uv run python -m scripts.manage_users remove EMAIL

`add` on an existing email resets its password and role and signs it out everywhere. When stdin is not a
terminal, the password is read from the first line of stdin.
"""
from __future__ import annotations

import argparse
import getpass
import sys

from app.core import auth


def _password() -> str:
    if not sys.stdin.isatty():
        return sys.stdin.readline().rstrip("\n")
    first = getpass.getpass("Password: ")
    if first != getpass.getpass("Repeat password: "):
        raise SystemExit("Passwords do not match.")
    return first


def main() -> int:
    parser = argparse.ArgumentParser(description="Manage sign-in accounts")
    sub = parser.add_subparsers(dest="command", required=True)
    add = sub.add_parser("add", help="create an account or reset its password")
    add.add_argument("email")
    add.add_argument("--role", choices=auth.ROLES, required=True)
    sub.add_parser("list", help="list accounts")
    remove = sub.add_parser("remove", help="delete an account")
    remove.add_argument("email")
    args = parser.parse_args()

    if args.command == "add":
        try:
            user = auth.save_user(args.email, _password(), args.role)
        except ValueError as exc:
            raise SystemExit(f"Not saved: {exc}") from None
        print(f"Saved {user['email']} ({user['role']}).")
    elif args.command == "list":
        for u in auth.list_users():
            print(f"{u['email']:<40} {u['role']:<6} {u['created_at']}")
    else:
        print("Removed." if auth.remove_user(args.email) else "No such account.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

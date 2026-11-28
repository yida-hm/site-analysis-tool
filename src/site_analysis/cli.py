"""python -m site_analysis: runs the tool, or manages the accounts people sign in with (ADR 0003)."""
import argparse
import getpass
import sys

from . import auth


def main(argv=None):
    p = argparse.ArgumentParser(prog="python -m site_analysis",
                                description="Runs the Site Analysis Tool, or manages its accounts.")
    p.add_argument("--no-browser", action="store_true", help="don't open the browser")
    p.add_argument("--host", default="127.0.0.1",
                   help="address to listen on; 0.0.0.0 opens the tool to other machines (needs an account)")
    p.add_argument("--port", type=int, default=8765)
    sub = p.add_subparsers(dest="command", metavar="command")
    add = sub.add_parser("add-user", help="add an account, or set a new password for one")
    add.add_argument("name")
    rm = sub.add_parser("remove-user", help="remove an account")
    rm.add_argument("name")
    sub.add_parser("users", help="list the accounts")
    args = p.parse_args(argv)

    try:
        if args.command == "add-user":
            return _add(args.name)
        if args.command == "remove-user":
            auth.remove_user(args.name)
            left = auth.users()
            print(f"Removed {args.name.strip().lower()}." +
                  ("" if left else " No accounts are left, so the tool answers only to this PC again."))
            return 0
        if args.command == "users":
            names = auth.users()
            print("\n".join(names) if names else "No accounts. The tool answers only to this PC.")
            return 0
    except auth.AccountProblem as exc:
        print(exc, file=sys.stderr)
        return 1

    from .server import main as serve
    serve(open_browser=not args.no_browser, host=args.host, port=args.port)
    return 0


def _add(name):
    print(f"Password for {name.strip().lower()} (at least {auth.MIN_PASSWORD} characters; nothing shows as you type)")
    first = getpass.getpass("Password: ")
    if getpass.getpass("Again: ") != first:
        print("The two passwords don't match. Nothing was changed.", file=sys.stderr)
        return 1
    first_account = not auth.users()
    new = auth.add_user(name, first)
    print(("Added" if new else "New password set for") + f" {name.strip().lower()}. Accounts are kept in {auth.USERS_FILE}")
    if first_account:
        print("Sign-in is now on: everyone signs in, on this PC too.")
    return 0

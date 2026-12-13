import argparse
import json
import os
import secrets
import sys
from pathlib import Path

from post_bot_v2.backup import backup, restore
from post_bot_v2.db import migrate


def main():
    parser = argparse.ArgumentParser(description="Offline storage operations; no publishing commands.")
    sub = parser.add_subparsers(dest="command", required=True)
    key = sub.add_parser("create-api-key")
    key.add_argument("--output", type=Path, required=True)
    migration = sub.add_parser("migrate")
    migration.add_argument("--data-root", type=Path, required=True)
    save = sub.add_parser("backup")
    save.add_argument("--data-root", type=Path, required=True)
    save.add_argument("--output", type=Path, required=True)
    load = sub.add_parser("restore")
    load.add_argument("--archive", type=Path, required=True)
    load.add_argument("--destination", type=Path, required=True)
    load.add_argument("--sha256", required=True)
    args = parser.parse_args()
    os.umask(0o077)
    try:
        if args.command == "create-api-key":
            args.output.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            with args.output.open("x", encoding="ascii") as f:
                f.write(secrets.token_urlsafe(48) + "\n")
            args.output.chmod(0o600)
            result = {"created": True, "value_displayed": False}
        elif args.command == "migrate":
            migrate(args.data_root / "content.sqlite3")
            result = {"migrated": True}
        elif args.command == "backup":
            result = backup(args.data_root, args.output)
        else:
            result = restore(args.archive, args.destination, args.sha256)
    except Exception:
        # CLI exceptions can contain private filenames or database contents.
        print(json.dumps({"error": "operation_failed_check_inputs_and_private_storage"}), file=sys.stderr)
        return 1
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())

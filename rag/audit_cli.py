"""Print audit log rows, or delete old ones. The person running this needs access to the database file."""
from __future__ import annotations

import argparse
import json

from .config import Settings
from .store import Store


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default=Settings().db_path)
    parser.add_argument("--user")
    parser.add_argument("--doc", help="only rows that retrieved this document or asked for it by id")
    parser.add_argument("--limit", type=int, default=50)
    parser.add_argument("--purge-older-than-days", type=int, metavar="N", help="delete rows older than N days")
    args = parser.parse_args(argv)
    store = Store(args.db)
    if args.purge_older_than_days is not None:
        print(json.dumps({"deleted": store.purge_audit(args.purge_older_than_days)}))
        return
    for row in store.audit_rows(user=args.user, doc_id=args.doc, limit=args.limit):
        print(json.dumps(row))


if __name__ == "__main__":
    main()

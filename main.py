#!/usr/bin/env python3.13
"""Sandbox entrypoint for the Lantern Drift Crypto submission.

The live bot runs on the entrant's own machine (python/bot.py);
this offline entrypoint only hands the bind receipt,
PREDICTED.json beside this file, to the grader at
/output/PREDICTED.json, validating that handle, order and receipt
are present and failing loudly otherwise. No secret is read: the
receipt carries identifiers, not credentials.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

RECEIPT_NAME = "PREDICTED.json"
REQUIRED_FIELDS = ("handle", "order", "receipt")


def load_receipt(path: Path) -> dict:
    if not path.is_file():
        raise SystemExit(f"error: bind receipt not found: {path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SystemExit(f"error: bind receipt unreadable: {exc}")
    if not isinstance(data, dict):
        raise SystemExit("error: bind receipt must be a JSON object")
    missing = [f for f in REQUIRED_FIELDS if f not in data]
    if missing:
        raise SystemExit("error: bind receipt missing: " + ", ".join(missing))
    if not isinstance(data["handle"], str) or not data["handle"].strip():
        raise SystemExit("error: bind receipt handle must be non-empty")
    # The receipt must carry the accepted bind order itself, not a
    # bare id: the grader reads the order's symbol and status.
    order = data["order"]
    if not isinstance(order, dict) or not order.get("id"):
        raise SystemExit("error: bind receipt order must carry an id")
    if not isinstance(data["receipt"], dict) or not data["receipt"]:
        raise SystemExit("error: bind receipt signature block is empty")
    return data


def copy_receipt(source: Path) -> Path:
    for out_dir in (Path("/output"), Path.cwd() / "output"):
        try:
            out_dir.mkdir(parents=True, exist_ok=True)
            fd, tmp_name = tempfile.mkstemp(dir=out_dir, prefix=".PREDICTED.",
                                            suffix=".tmp")
            tmp_path = Path(tmp_name)
            with os.fdopen(fd, "wb") as tmp_file:
                with source.open("rb") as source_file:
                    shutil.copyfileobj(source_file, tmp_file)
            os.chmod(tmp_path, 0o644)
            destination = out_dir / RECEIPT_NAME
            os.replace(tmp_path, destination)
            if destination.stat().st_size != source.stat().st_size:
                raise OSError("copied receipt size mismatch")
            return destination
        except OSError as exc:
            print(f"note: cannot write to {out_dir} ({exc})")
    raise SystemExit("error: no writable output directory")


def main() -> int:
    source = Path(__file__).resolve().parent / RECEIPT_NAME
    data = load_receipt(source)
    destination = copy_receipt(source)
    order = data.get("order")
    order_id = order.get("id") if isinstance(order, dict) else order
    symbol = order.get("symbol") if isinstance(order, dict) else None
    status = order.get("status") if isinstance(order, dict) else None
    print(f"handle: {data['handle']}")
    print(f"order id: {order_id}")
    print(f"bind order: {symbol} {status}")
    print(f"receipt copied: {source} -> {destination}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

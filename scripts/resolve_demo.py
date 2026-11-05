"""Resolve the most recent pending verification inside the private demo container."""

import argparse
import json
import os
import sys
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

BASE_URL = os.getenv("DEMO_STUB_URL", "http://127.0.0.1:8000").rstrip("/")


def request(method: str, path: str, key: str, data: dict | None = None) -> dict:
    body = json.dumps(data).encode() if data is not None else None
    req = Request(
        BASE_URL + path,
        data=body,
        method=method,
        headers={"X-Demo-Key": key, "Content-Type": "application/json"},
    )
    with urlopen(req, timeout=5) as response:
        return json.load(response)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("outcome", choices=("list", "success", "failed", "duress"))
    args = parser.parse_args()
    key = os.getenv("DEMO_STUB_CONTROL_KEY")
    if not key:
        parser.error("DEMO_STUB_CONTROL_KEY is not set")

    try:
        items = request("GET", "/demo/verifications", key)["verifications"]
        if args.outcome == "list":
            for item in items:
                print(item["verification_id"], item["expected_user_id"], item["state"])
            return 0
        pending = next((item for item in items if item["state"] == "created"), None)
        if pending is None:
            print("No pending verification", file=sys.stderr)
            return 1
        result = request(
            "POST",
            f"/demo/verifications/{pending['verification_id']}/resolve",
            key,
            {"outcome": args.outcome},
        )
        print(pending["verification_id"], args.outcome, result["state"])
        return 0
    except (HTTPError, URLError, KeyError, ValueError) as exc:
        print(f"Could not resolve verification: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

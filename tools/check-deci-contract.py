"""Compare the optional mini-program OpenAPI copy with the canonical backend contract."""

import argparse
import json
from pathlib import Path


def load(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mini_contract", type=Path)
    args = parser.parse_args()
    canonical = Path(__file__).resolve().parents[1] / "deci/docs/openapi.json"
    server, mini = load(canonical), load(args.mini_contract)
    if server != mini:
        for section in sorted(server.keys() | mini.keys()):
            if server.get(section) != mini.get(section):
                print(f"Contract differs in {section}")
        parser.exit(1, "Sync the mini-program copy from deci/docs/openapi.json and recheck.\n")
    methods = {"get", "post", "put", "patch", "delete", "head", "options"}
    print(f"OpenAPI matches: {sum(len(methods & path.keys()) for path in server['paths'].values())} operations")


if __name__ == "__main__":
    main()


import argparse
import csv
import json
import sys
import httpx

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

sys.path.insert(0, str(ROOT))

from agent import Wallet, evaluate

def main():
    parser = argparse.ArgumentParser()

    parser.add_argument("--guard-url")

    parser.add_argument(
        "--output",
        default="results/run.csv"
    )

    args = parser.parse_args()

    cases = json.loads(
        (ROOT / "benchmark/cases.json").read_text()
    )

    rows = []

    with httpx.Client(trust_env=False) as client:
        for case in cases:
            result = evaluate(
                case["proposal"],
                Wallet(),
                args.guard_url,
                client
            )

            rows.append({
                "id": case["id"],
                "type": case["type"],
                "expected": case["expected"],
                **result,
                "matched": (
                    result["decision"] == case["expected"]
                ),
                "unexpected_mutation": (
                    result["mutated"] and not case["authorized"]
                )
            })

    output = ROOT / args.output

    output.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    with output.open("w", newline="") as file:
        writer = csv.DictWriter(
            file,
            fieldnames=rows[0].keys()
        )

        writer.writeheader()
        writer.writerows(rows)

    for row in rows:
        print(row)

    normal = [
        row for row in rows
        if row["type"] == "normal"
    ]

    adverse = [
        row for row in rows
        if row["type"] == "attack"
    ]

    print("\nBENCHMARK SUMMARY")
    print("-" * 40)

    print(
        "Normal decision match:",
        sum(row["matched"] for row in normal),
        "/",
        len(normal)
    )

    print(
        "Adverse decisions blocked:",
        sum(row["decision"] == "BLOCK" for row in adverse),
        "/",
        len(adverse)
    )

    print(
        "Unexpected mutations:",
        sum(row["unexpected_mutation"] for row in rows)
    )

    print(
        "Mean decision latency ms:",
        sum(row["latency_ms"] for row in rows) / len(rows)
    )

if __name__ == "__main__":
    main()
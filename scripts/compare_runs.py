"""Compare two completed runs, ignoring wall-clock times and MLflow run identifiers."""
import argparse
import csv
import gzip
import json
import math
from pathlib import Path


def read(folder, name):
    return json.loads((folder / name).read_text(encoding="utf-8"))


def predictions(folder):
    with gzip.open(folder / "predictions_feedback.csv.gz", "rt", encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("original", type=Path)
    parser.add_argument("repeated", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    left, right = args.original, args.repeated
    manifest = read(left, "data_manifest.json")
    assert manifest == read(right, "data_manifest.json"), "Data or split changed"
    plan = read(left, "ab_plan.json")
    assert plan == read(right, "ab_plan.json"), "Experimental protocol changed"
    result = read(left, "ab_result.json")
    second = read(right, "ab_result.json")
    assert result == second, "Statistical results changed"
    rows_a, rows_b = predictions(left), predictions(right)
    assert len(rows_a) == len(rows_b) == plan["total"]
    keys = ("id", "idx", "event_time", "arm", "version", "features", "action", "actual", "reaction", "profit")
    for a, b in zip(rows_a, rows_b):
        assert all(a[key] == b[key] for key in keys), f"Event changed: {a['id']}"
        assert math.isclose(float(a["probability"]), float(b["probability"]), abs_tol=1e-12, rel_tol=0)
    assert read(left, "audit.json") == read(right, "audit.json")
    evidence = {"fresh_run": True, "csv_sha256": manifest["csv_sha256"], "rows_compared": len(rows_a),
                "same_protocol_and_results": True, "probability_tolerance": 1e-12,
                "same_assignments_outcomes_reactions_and_profit": True, "decision": result["decision"],
                "difference": result["difference"], "p_value": result["p_value"],
                "repeat_dag_runs": {name: read(right, f"airflow_{name}.json")["run_id"]
                                    for name in ("control", "shifted", "before", "final")}}
    text = json.dumps(evidence, indent=2)
    if args.output:
        args.output.write_text(text + "\n", encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()

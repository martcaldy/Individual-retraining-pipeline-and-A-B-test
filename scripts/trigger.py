"""Run inside the Airflow container to retain real DagRun and task history."""
import argparse
import json
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

from airflow.models import DagModel, DagRun
from airflow.utils.session import create_session


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("dag", choices=["monitor_and_retrain", "evaluate_ab"])
    parser.add_argument("label")
    parser.add_argument("--scenario", choices=["control", "natural", "shifted"])
    parser.add_argument("--reuse-success", action="store_true", help="Resume an existing demonstration on this stand")
    args = parser.parse_args()
    if not args.label.replace("_", "").isalnum():
        parser.error("Use letters, digits, underscores for the evidence label")
    path = Path("/opt/homework/reports") / f"airflow_{args.label}.json"
    for _ in range(60):
        with create_session() as session:
            if session.query(DagModel).filter_by(dag_id=args.dag, is_active=True).first():
                break
        time.sleep(2)
    else:
        raise SystemExit(f"Scheduler has not loaded {args.dag}. Check dags list-import-errors.")
    if args.reuse_success and path.exists():
        previous = json.loads(path.read_text())
        with create_session() as session:
            completed = session.query(DagRun).filter_by(dag_id=args.dag, run_id=previous["run_id"], state="success").first()
            if completed and previous["scenario"] == args.scenario:
                print("Reusing successful run", previous["run_id"])
                return
    run_id = args.label + "_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%f")
    subprocess.run(["airflow", "dags", "unpause", args.dag], check=True)
    config = {"scenario": args.scenario} if args.scenario else {}
    subprocess.run(["airflow", "dags", "trigger", args.dag, "--run-id", run_id, "--conf", json.dumps(config)], check=True)
    last = None
    deadline = time.monotonic() + 3600
    while time.monotonic() < deadline:
        with create_session() as session:
            run = session.query(DagRun).filter_by(dag_id=args.dag, run_id=run_id).one()
            tasks = {t.task_id: t.state for t in run.get_task_instances(session=session)}
            status = run.state
            evidence = {"dag": args.dag, "run_id": run_id, "state": status, "scenario": args.scenario,
                        "start": str(run.start_date), "end": str(run.end_date), "tasks": tasks}
        if tasks != last:
            print(tasks, flush=True)
            last = tasks
        if status in ("success", "failed"):
            path.write_text(json.dumps(evidence, indent=2))
            if status != "success":
                raise SystemExit(f"Open Airflow logs for {run_id}")
            return
        time.sleep(3)
    raise SystemExit(f"Timeout waiting for {run_id}")


if __name__ == "__main__":
    main()

import fcntl
import json
from pathlib import Path

from flask import Flask, jsonify, request
from mlflow import MlflowClient
from mlflow.exceptions import MlflowException

from .data import DATA, REPORTS, SCENARIOS, STATE
from .events import database, init
from .experiment import evaluate, open_experiment
from .models import at_stage, register, train
from .monitor import detect

app = Flask(__name__)
init()


@app.get("/ready")
def ready():
    return {"ready": (DATA / "bank-additional-full.csv").is_file() and (REPORTS / "data_manifest.json").is_file()}


@app.post("/jobs/<job>")
def dispatch(job):
    scenario = request.get_json().get("scenario")
    if scenario is None:
        window = DATA / "active_window.json"
        scenario = json.loads(window.read_text())["scenario"] if window.exists() else "control"
    if scenario not in SCENARIOS:
        return {"error": "Unknown batch scenario"}, 400
    try:
        with (STATE / "orchestration.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if job == "evaluate":
                return evaluate()
            with database() as db:
                used = db.execute("SELECT status FROM experiments WHERE id='formal'").fetchone()
            if job == "drift":
                result = detect(scenario)
                return dict(result, can_train=bool(result["drift"] and not used))
            if used:
                return {"status": used["status"], "scenario": scenario}
            if job == "train":
                artifact = REPORTS / f"candidate_{scenario}.json"
                if artifact.exists():
                    previous = json.loads(artifact.read_text())
                    try:
                        MlflowClient().get_run(previous["run"])
                        return previous
                    except MlflowException as error:
                        if error.error_code != "RESOURCE_DOES_NOT_EXIST":
                            raise
                return train(scenario)
            if job == "stage":
                result = json.loads((REPORTS / f"candidate_{scenario}.json").read_text())
                if not result["eligible"]:
                    return {"status": "quality_gate_failed"}
                version = register(result["run"], "Staging", scenario)
                return {"version": version, "status": "Staging", "scenario": scenario}
            if job == "open":
                return open_experiment(scenario)
            return {"error": "Unknown job"}, 404
    except Exception as exc:
        app.logger.exception("Failed job %s scenario %s", job, scenario)
        return jsonify(error=str(exc), job=job, scenario=scenario), 500

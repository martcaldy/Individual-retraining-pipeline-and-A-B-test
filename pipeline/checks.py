import json

import mlflow
import numpy as np
import pandas as pd
from mlflow import MlflowClient
from sklearn.linear_model import LogisticRegression

from .data import MODEL, REPORTS, save_json
from .experiment import apply_decision, summarize
from .models import load_version, registry_versions


def smoke():
    name = "bank-smoke-check"
    mlflow.set_experiment("bank-technical-checks")
    x = pd.DataFrame({"x": [0., 1., 2., 3.]})
    model = LogisticRegression().fit(x, [0, 0, 1, 1])
    with mlflow.start_run(run_name="registry-roundtrip") as run:
        mlflow.sklearn.log_model(model, "model", pip_requirements=["scikit-learn==1.4.2"])
        v = mlflow.register_model(f"runs:/{run.info.run_id}/model", name)
        client = MlflowClient()
        for stage in ("Staging", "Production", "Archived"):
            client.transition_model_version_stage(name, v.version, stage, archive_existing_versions=stage != "Archived")
        np.testing.assert_allclose(load_version(v.version, name).predict_proba(x), model.predict_proba(x))
    return save_json("registry_smoke.json", {"model": name, "version": v.version, "stages_checked":
                     ["Staging", "Production", "Archived"], "probabilities_match": True})


def controls():
    name = "bank-controlled-demo"
    plan = json.loads((REPORTS / "ab_plan.json").read_text())
    client = MlflowClient()
    copies = {}
    previous = REPORTS / "controlled_checks.json"
    if previous.exists():
        saved = json.loads(previous.read_text())
        if saved.get("source_versions") == plan["versions"] and saved.get("stages_after_win") == {
                v.version: v.current_stage for v in registry_versions(name)}:
            return saved
    for arm, version in plan["versions"].items():
        source = client.get_model_version(MODEL, version)
        item = mlflow.register_model(f"runs:/{source.run_id}/model", name)
        stage = "Production" if arm == "A" else "Staging"
        client.transition_model_version_stage(name, item.version, stage, archive_existing_versions=True)
        copies[arm] = item.version
    stages_before = {v.version: v.current_stage for v in registry_versions(name)}
    arrays = []
    for arm in ("A", "B"):
        y = np.resize([0, 1], 4500)
        action = np.ones_like(y) if arm == "A" else y
        arrays.append(pd.DataFrame(dict(arm=arm, version=copies[arm], actual=y, action=action,
                         probability=np.where(action, .8, .05), profit=action*(100*y-10))))
    neutral = pd.concat([arrays[0], arrays[0].assign(arm="B", version=copies["B"])])
    hold = summarize(neutral)
    assert hold["decision"] == "retain"
    assert apply_decision(hold, name, copies["A"], copies["B"]) == stages_before
    win = summarize(pd.concat(arrays))
    assert win["decision"] == "promote"
    stage_map = apply_decision(win, name, copies["A"], copies["B"])
    return save_json("controlled_checks.json", {"source": "constructed outcomes for technical checks only",
                     "model": name, "source_versions": plan["versions"], "stages_before": stages_before,
                     "win": win, "stages_after_win": stage_map, "equal_groups": hold})


def audit():
    import requests
    from .data import features, sample
    from .events import database
    from .models import at_stage

    def artifact(name):
        return json.loads((REPORTS / name).read_text())

    result = artifact("ab_result.json")
    plan = artifact("ab_plan.json")
    expected = plan["versions"]["B" if result["decision"] == "promote" else "A"]
    assert at_stage("Production").version == expected
    with database() as db:
        frame = pd.read_sql_query("SELECT * FROM events WHERE experiment='formal' ORDER BY idx", db)
    holdout = sample("ab", plan["scenario"])
    assert len(frame) == frame.id.nunique() == len(holdout) == plan["total"]
    assert frame.id.tolist() == holdout.index.astype(str).tolist()
    assert np.array_equal(frame.actual, holdout.y)
    assert np.array_equal(frame.action, frame.probability >= plan["threshold"])
    assert np.array_equal(frame.profit, frame.action * (plan["gross"] * frame.actual - plan["cost"]))
    assert all(frame.groupby("arm").size() == plan["target_per_arm"])
    assert frame.reaction.eq(np.where(frame.action == 0, "no_contact", np.where(frame.actual, "accepted", "declined"))).all()
    assert frame.feedback_at.notna().all()
    for arm, subset in frame.groupby("arm"):
        assert set(subset.version) == {plan["versions"][arm]}
    x = features(holdout.iloc[[0]]).to_dict(orient="records")[0]
    response = requests.post("http://router:8000/predict", json={"experiment": "live",
                             "id": "post-decision-" + expected, "features": x}, timeout=60)
    response.raise_for_status()
    assert response.json()["version"] == expected
    for label in ("control", "shifted", "before", "final"):
        assert artifact(f"airflow_{label}.json")["state"] == "success"
    assert artifact("airflow_control.json")["tasks"]["train_pycaret"] == "skipped"
    assert artifact("airflow_shifted.json")["tasks"]["train_pycaret"] == "success"
    assert artifact("airflow_shifted.json")["tasks"]["register_staging"] == "success"
    return save_json("audit.json", {"unique_requests": len(frame), "outcomes_verified": len(frame),
                     "profit_and_reaction_verified": True, "live_version": expected, "dag_runs_checked": 4})

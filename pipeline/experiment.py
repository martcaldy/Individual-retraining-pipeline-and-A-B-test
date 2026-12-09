import json
import math
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
from mlflow import MlflowClient
from scipy.stats import norm, ttest_ind

from .data import MODEL, REPORTS, SEED, features, sample, save_json
from .events import database, init, lookup
from .models import THRESHOLD, at_stage, load_version, registry_versions, scores

START = datetime(2026, 1, 1, tzinfo=timezone.utc)
RATE = 500
TARGET = 4500


def time_at(i):
    return (START + timedelta(days=i/RATE)).isoformat()


def open_experiment(scenario):
    init()
    with database(True) as db:
        current = db.execute("SELECT plan FROM experiments WHERE id='formal'").fetchone()
        if current:
            return save_json("ab_plan.json", json.loads(current["plan"]))
        a, b = at_stage("Production"), at_stage("Staging")
        if not a or not b:
            raise RuntimeError("Both production and staging versions required")
        valid = sample("validation", scenario)
        calls = load_version(a.version).predict_proba(features(valid))[:, 1] >= THRESHOLD
        required = math.ceil(2*(50*(norm.ppf(.975)+norm.ppf(.8))/3)**2)
        plan = dict(versions={"A": a.version, "B": b.version}, scenario=scenario, alpha=.05, power=.8,
                    mde=3, sigma_bound=50, required_per_arm=required, target_per_arm=TARGET, total=2*TARGET,
                    arrivals_per_day=RATE, days=18, start=time_at(0), end=time_at(2*TARGET), seed=SEED,
                    first_id=int(sample("ab", scenario).index[0]), unit="one historical row per simulated participant",
                    metric="mean modeled profit per assigned request", threshold=THRESHOLD, gross=100, cost=10,
                    baseline_validation_mean=float(np.mean(calls*(100*valid.y-10))),
                    test="two-sided Welch t test", rule="complete window and positive B-A and p<0.05",
                    outcome_source="historical y; reaction under simulated contact policy")
        for exp in ("formal", "demo"):
            db.execute("INSERT INTO experiments(id,plan,status,weight) VALUES(?,?,'open',10)", (exp, json.dumps(plan)))
    return save_json("ab_plan.json", plan)


def summarize(frame):
    groups = {}
    for arm, group in frame.groupby("arm"):
        calls = group.action.sum()
        groups[arm] = {"n": len(group), "version": str(group.version.iloc[0]), "calls": int(calls),
                       "mean_profit": float(group.profit.mean()), "call_rate": float(calls/len(group)),
                       "conversion_on_calls": float((group.action * group.actual).sum()/calls) if calls else None,
                       **scores(group.actual, group.probability)}
    a = frame.loc[frame.arm.eq("A"), "profit"]
    b = frame.loc[frame.arm.eq("B"), "profit"]
    test = ttest_ind(b, a, equal_var=False)
    interval = test.confidence_interval()
    delta = float(b.mean()-a.mean())
    return dict(groups=groups, difference=delta, ci95=[float(interval.low), float(interval.high)],
                p_value=float(test.pvalue), decision="promote" if delta > 0 and test.pvalue < .05 else "retain")


def promote(name, a, b):
    current = at_stage("Production", name)
    if current and current.version == a:
        MlflowClient().transition_model_version_stage(name, b, "Production", archive_existing_versions=True)
    states = {v.version: v.current_stage for v in registry_versions(name)}
    if states.get(a) != "Archived" or states.get(b) != "Production":
        raise RuntimeError(f"Registry stage mismatch for experiment: {states}")
    return states


def evaluate():
    init()
    with database(True) as db:
        row = db.execute("SELECT * FROM experiments WHERE id='formal'").fetchone()
        if row is None:
            return {"decision": "waiting_for_candidate"}
        if row["result"]:
            return save_json("ab_result.json", json.loads(row["result"]))
        plan = json.loads(row["plan"])
        frame = pd.read_sql_query("SELECT * FROM events WHERE experiment='formal' ORDER BY idx", db)
        if len(frame) != plan["total"] or frame.actual.isna().any() or row["clock_end"] != plan["end"]:
            return save_json("ab_progress.json", {"decision": "waiting_for_data", "assigned": len(frame),
                             "feedback": int(frame.actual.count()) if len(frame) else 0, "window_end": row["clock_end"]})
        for arm, version in plan["versions"].items():
            subset = frame.loc[frame.arm == arm]
            if len(subset) != TARGET or set(subset.version) != {version}:
                raise ValueError("Invalid arm size or version")
        result = summarize(frame)
        a, b = plan["versions"]["A"], plan["versions"]["B"]
        stages = apply_decision(result, MODEL, a, b)
        result.update(stages=stages, window_end=row["clock_end"], scenario=plan["scenario"])
        db.execute("UPDATE experiments SET status='closed', result=? WHERE id='formal'", (json.dumps(result),))
        frame.to_csv(REPORTS / "predictions_feedback.csv.gz", index=False)
        frame.groupby("arm").head(3).to_csv(REPORTS / "event_examples.csv", index=False)
    return save_json("ab_result.json", result)


def apply_decision(result, name, a, b):
    if result["decision"] == "promote":
        return promote(name, a, b)
    states = {v.version: v.current_stage for v in registry_versions(name)}
    if result["decision"] != "retain" or states.get(a) != "Production":
        raise RuntimeError(f"Unexpected production state for {name}: {states}")
    return states

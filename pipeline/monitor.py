from evidently import ColumnMapping
from evidently.metrics import ColumnDriftMetric
from evidently.report import Report

from .data import FEATURE, REPORTS, sample, save_json


def detect(scenario):
    ref = sample("reference", "control")[[FEATURE]]
    part = {"control": "control", "natural": "train", "shifted": "reference"}[scenario]
    cur = sample(part, scenario)[[FEATURE]]
    report = Report(metrics=[ColumnDriftMetric(column_name=FEATURE, stattest="wasserstein", stattest_threshold=0.5)])
    report.run(reference_data=ref, current_data=cur, column_mapping=ColumnMapping(numerical_features=[FEATURE]))
    out = report.as_dict()["metrics"][0]["result"]
    REPORTS.mkdir(exist_ok=True)
    report.save_html(str(REPORTS / f"drift_{scenario}.html"))
    return save_json(f"drift_{scenario}.json", {"scenario": scenario, "feature": FEATURE,
                     "reference_n": len(ref), "current_n": len(cur), "method": out["stattest_name"],
                     "score": float(out["drift_score"]), "threshold": 0.5, "drift": bool(out["drift_detected"])})

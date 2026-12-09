import json
from pathlib import Path

import joblib
import mlflow
import mlflow.sklearn
import numpy as np
import pandas as pd
from mlflow import MlflowClient
from sklearn.base import clone
from sklearn.compose import make_column_transformer, make_column_selector
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, confusion_matrix, f1_score, precision_score, recall_score, roc_auc_score
from sklearn.model_selection import TimeSeriesSplit
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from .data import MODEL, REPORTS, SEED, ZIP_HASH, features, sample, save_json

THRESHOLD = 0.10


def scores(y, prob):
    decision = np.asarray(prob) >= THRESHOLD
    return {"accuracy": accuracy_score(y, decision), "precision": precision_score(y, decision, zero_division=0),
            "recall": recall_score(y, decision, zero_division=0), "f1": f1_score(y, decision, zero_division=0),
            "roc_auc": roc_auc_score(y, prob), "confusion_matrix": confusion_matrix(y, decision, labels=[0, 1]).tolist()}


def registry_versions(name=MODEL):
    return MlflowClient().search_model_versions(f"name='{name}'")


def at_stage(stage, name=MODEL):
    return next((v for v in registry_versions(name) if v.current_stage == stage), None)


def load_version(version, name=MODEL):
    return mlflow.sklearn.load_model(f"models:/{name}/{version}")


def log_pipeline(model, test):
    import sklearn
    import pycaret
    mlflow.sklearn.log_model(model, "model", input_example=test.iloc[:2],
                             pip_requirements=[f"scikit-learn=={sklearn.__version__}", f"pycaret=={pycaret.__version__}"])


def register(run, stage, batch):
    client = MlflowClient()
    # Recover the version even if the previous stage transition failed.
    existing = next((v for v in registry_versions() if v.run_id == run), None)
    v = existing or mlflow.register_model(f"runs:/{run}/model", MODEL, tags={"batch": batch})
    client.transition_model_version_stage(MODEL, v.version, stage, archive_existing_versions=True)
    return str(v.version)


def baseline():
    previous = at_stage("Production")
    if previous:
        return {"production": previous.version}
    df = sample("baseline", "control")
    x = features(df)
    pre = make_column_transformer((StandardScaler(), make_column_selector(dtype_include=np.number)),
                                 (OneHotEncoder(handle_unknown="ignore"), make_column_selector(dtype_include=object)))
    model = make_pipeline(pre, LogisticRegression(max_iter=600, random_state=SEED)).fit(x, df.y)
    control = sample("control", "control")
    check = features(control)
    mlflow.set_experiment("bank-baseline")
    with mlflow.start_run(run_name="historical-logistic", tags={"data_sha256": ZIP_HASH}) as run:
        mlflow.log_params(model.steps[-1][1].get_params())
        metrics = scores(control.y, model.predict_proba(check)[:, 1])
        mlflow.log_metrics({k: v for k, v in metrics.items() if k != "confusion_matrix"})
        log_pipeline(model, check)
        version = register(run.info.run_id, "Production", "history")
    np.testing.assert_allclose(load_version(version).predict_proba(check[:25]), model.predict_proba(check[:25]))
    return save_json("baseline.json", {"production": version, "run": run.info.run_id, "control": metrics})


def train(scenario):
    from pycaret.classification import ClassificationExperiment
    from threadpoolctl import threadpool_limits
    data = sample("train", scenario)
    x = features(data)
    cv = TimeSeriesSplit(n_splits=3)
    for train_ids, test_ids in cv.split(x.iloc[:int(len(x)*0.85)]):
        assert data.y.iloc[train_ids].nunique() == data.y.iloc[test_ids].nunique() == 2
    exp = ClassificationExperiment()
    exp.setup(data=x.assign(y=data.y), target="y", session_id=SEED, train_size=0.85, fold_strategy=cv,
              data_split_shuffle=False, data_split_stratify=False, normalize=True, n_jobs=1,
              html=False, verbose=False, system_log=False, memory=False)
    mlflow.set_experiment("bank-pycaret")
    with threadpool_limits(1), mlflow.start_run(run_name=f"compare-{scenario}", tags={"batch": scenario, "data_sha256": ZIP_HASH}) as run:
        ordered = exp.compare_models(include=["lr", "rf", "gbc"], sort="AUC", n_select=3, errors="raise", verbose=False)
        table = exp.pull().copy()
        table.to_csv(REPORTS / f"pycaret_{scenario}.csv")
        mlflow.log_artifact(str(REPORTS / f"pycaret_{scenario}.csv"))
        mlflow.log_artifact(str(REPORTS / f"drift_{scenario}.json"))
        for estimator in ordered:
            with mlflow.start_run(run_name=type(estimator).__name__, nested=True):
                mlflow.log_params(estimator.get_params())
                mlflow.log_param("session_seed", SEED)
                exp.create_model(clone(estimator), verbose=False)
                folds = exp.pull()
                mlflow.log_text(folds.to_csv(), "folds.csv")
                for i, auc in enumerate(folds["AUC"].iloc[:3]):
                    mlflow.log_metric("fold_auc", float(auc), step=i)
                mlflow.log_metric("mean_auc", float(folds["AUC"].iloc[:3].mean()))
        winner = exp.finalize_model(ordered[0])
        path = str(REPORTS / f"candidate_{scenario}")
        exp.save_model(winner, path, verbose=False)
        model = joblib.load(path + ".pkl")
        valid = sample("validation", scenario)
        xv = features(valid)
        prob = model.predict_proba(xv)[:, 1]
        assert np.isfinite(prob).all() and ((prob >= 0) & (prob <= 1)).all()
        metrics = scores(valid.y, prob)
        mlflow.log_metrics({k: v for k, v in metrics.items() if k != "confusion_matrix"})
        eligible = metrics["roc_auc"] > 0.5
        log_pipeline(model, xv)
        result = {"run": run.info.run_id, "scenario": scenario, "eligible": bool(eligible),
                  "winner": type(ordered[0]).__name__, "metrics": metrics}
    return save_json(f"candidate_{scenario}.json", result)

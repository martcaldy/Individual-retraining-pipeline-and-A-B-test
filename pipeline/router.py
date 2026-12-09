import json
import math
from functools import lru_cache

import numpy as np
import pandas as pd
from flask import Flask, jsonify, request
from werkzeug.exceptions import HTTPException

from .data import features, frame
from .events import assignment, database, init, lookup, utc
from .models import THRESHOLD, at_stage, load_version

app = Flask(__name__)
init()
cached_model = lru_cache(maxsize=6)(load_version)


@app.errorhandler(Exception)
def handle(exc):
    code = exc.code if isinstance(exc, HTTPException) else 400 if isinstance(exc, (KeyError, ValueError, TypeError)) else 500
    app.logger.warning("request error %s %s: %s", request.path, code, exc, exc_info=code == 500)
    with database(True) as db:
        db.execute("INSERT INTO errors VALUES(?,?,?)", (utc(), request.path, str(exc)))
    return jsonify(error=str(exc)), code


@app.get("/health")
def health():
    return {"status": "ok"}


@lru_cache(maxsize=1)
def schema():
    return features(frame()).dtypes


def validate(item):
    spec = schema()
    if not isinstance(item, dict) or set(item) != set(spec.index):
        raise ValueError("Features must match the manifest exactly")
    for col, dtype in spec.items():
        val = item[col]
        if dtype.kind in "if":
            if type(val) not in (float, int) or not math.isfinite(val):
                raise ValueError(f"Invalid number in {col}")
        elif not isinstance(val, str):
            raise ValueError(f"Expected text in {col}")


def encoded(row):
    return {key: row[key] for key in ("id", "experiment", "arm", "version", "probability", "action")}


@app.post("/predict")
def predict():
    body = request.get_json()
    exp, uid, x = body["experiment"], body["id"], body["features"]
    if not isinstance(uid, str) or not uid:
        raise ValueError("Missing request identifier")
    validate(x)
    canonical = json.dumps(x, sort_keys=True, allow_nan=False)
    with database(True) as db:
        prior = db.execute("SELECT * FROM events WHERE experiment=? AND id=?", (exp, uid)).fetchone()
        if prior:
            if prior["features"] != canonical or (body.get("event_time") and prior["event_time"] != body["event_time"]):
                raise ValueError("Conflicting duplicate prediction")
            return encoded(prior)
        if exp == "live":
            deployed = at_stage("Production")
            if not deployed:
                raise ValueError("Initialize production first")
            arm, version, idx = "live", deployed.version, None
        else:
            experiment = lookup(db, exp)
            if experiment["status"] != "open" or experiment["clock_end"]:
                raise ValueError("Experiment is closed for arrivals")
            idx = experiment["arrivals"]
            plan = json.loads(experiment["plan"])
            if exp == "formal":
                if idx >= plan["total"] or uid != str(plan["first_id"] + idx):
                    raise ValueError("Expected next reserved observation")
                from .experiment import time_at
                if body.get("event_time") != time_at(idx):
                    raise ValueError("Unexpected event time")
            arm = assignment(idx, experiment["weight"])
            version = plan["versions"][arm]
            db.execute("UPDATE experiments SET arrivals=arrivals+1 WHERE id=?", (exp,))
        sample = pd.DataFrame([x], columns=schema().index)
        prob = float(cached_model(version).predict_proba(sample)[0, 1])
        action = int(prob >= THRESHOLD)
        db.execute("""INSERT INTO events(experiment,id,idx,event_time,received,arm,version,features,probability,action)
                      VALUES(?,?,?,?,?,?,?,?,?,?)""", (exp, uid, idx, body.get("event_time", utc()), utc(),
                                                       arm, version, canonical, prob, action))
    return dict(experiment=exp, id=uid, arm=arm, version=version, probability=prob, action=action)


@app.post("/feedback")
def feedback():
    body = request.get_json()
    exp, uid, actual = body["experiment"], body["id"], body["actual"]
    if type(actual) is not int or actual not in (0, 1):
        raise ValueError("Actual must be 0 or 1")
    with database(True) as db:
        row = db.execute("SELECT * FROM events WHERE experiment=? AND id=?", (exp, uid)).fetchone()
        if row is None or (row["actual"] is not None and row["actual"] != actual):
            raise ValueError("Missing prediction or conflicting feedback")
        reaction = ("accepted" if actual else "declined") if row["action"] else "no_contact"
        profit = row["action"] * (100 * actual - 10)
        db.execute("""UPDATE events SET actual=?, reaction=?, profit=?, feedback_at=COALESCE(feedback_at,?)
                      WHERE experiment=? AND id=?""", (actual, reaction, profit, utc(), exp, uid))
    return dict(id=uid, reaction=reaction, profit=profit, source="historical_y_simulated_contact")


@app.post("/demo/weights")
def weights():
    count = request.get_json()["a_per_20"]
    if type(count) is not int or not 0 <= count <= 20:
        raise ValueError("a_per_20 must be an integer in [0,20]")
    with database(True) as db:
        row = lookup(db, "demo")
        if row["arrivals"] % 20:
            raise ValueError("Change weights at a block boundary")
        db.execute("UPDATE experiments SET weight=? WHERE id='demo'", (count,))
    return {"A": count / 20, "B": 1 - count / 20}

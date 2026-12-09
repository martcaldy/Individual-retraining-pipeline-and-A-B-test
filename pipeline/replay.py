import json
from collections import Counter

import requests

from .data import REPORTS, features, sample, save_json
from .events import database, lookup
from .experiment import time_at

API = "http://router:8000"


def post(session, path, body):
    response = session.post(API + path, json=body, timeout=120)
    if not response.ok:
        raise RuntimeError(f"{path} {response.status_code}: {response.text}")
    return response.json()


def replay(demo=False):
    exp = "demo" if demo else "formal"
    with database() as db:
        row = lookup(db, exp)
        plan = json.loads(row["plan"])
        if row["clock_end"]:
            return {"status": "already_completed", "arrivals": row["arrivals"]}
        # Resume at the first missing feedback, including after an interrupted pair of HTTP calls.
        missing = db.execute("SELECT min(idx) FROM events WHERE experiment=? AND actual IS NULL", (exp,)).fetchone()[0]
        offset = missing if missing is not None else row["arrivals"]
    frame = sample("ab", plan["scenario"])
    if demo:
        frame = sample("validation", plan["scenario"]).iloc[:40]
    with requests.Session() as session:
        for i, (idx, row) in enumerate(frame.iloc[offset:].iterrows(), start=offset):
            if demo and i in (0, 20):
                post(session, "/demo/weights", {"a_per_20": 10 if i == 0 else 14})
            body = {"experiment": exp, "id": str(idx), "event_time": time_at(i),
                    "features": row.drop(["duration", "y"]).to_dict()}
            prediction = post(session, "/predict", body)
            response = {"experiment": exp, "id": str(idx), "actual": int(row.y)}
            feedback = post(session, "/feedback", response)
            if i == 0:
                assert post(session, "/predict", body) == prediction
                assert post(session, "/feedback", response) == feedback
            if (i+1) % 500 == 0:
                print(f"{exp}: {i+1}/{len(frame)} predictions and outcomes", flush=True)
        if demo:
            assert session.post(API + "/predict", json={}, timeout=10).status_code == 400
    with database(True) as db:
        db.execute("UPDATE experiments SET clock_end=? WHERE id=?", (time_at(len(frame)), exp))
        if demo:
            blocks = [dict(Counter(r[0] for r in db.execute(
                "SELECT arm FROM events WHERE experiment='demo' AND idx BETWEEN ? AND ?", (i, i+19)))) for i in (0,20)]
            assert blocks == [{"A": 10, "B": 10}, {"A": 14, "B": 6}]
            errors = [dict(r) for r in db.execute("SELECT * FROM errors ORDER BY rowid DESC LIMIT 3")]
            return save_json("router_demo.json", {"blocks": blocks, "errors": errors, "repeat_requests_verified": True})
    return {"status": "window_closed", "observations": len(frame), "end": time_at(len(frame))}

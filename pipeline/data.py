import hashlib
import io
import json
import os
import tempfile
import urllib.request
import zipfile
from functools import lru_cache
from pathlib import Path

import pandas as pd

DATA = Path("data")
REPORTS = Path("reports")
STATE = Path("state")
URL = "https://archive.ics.uci.edu/static/public/222/bank+marketing.zip"
ZIP_HASH = "e0bf5f5de5b846e2f18e9d90606637267d46dfa260e0f17bb12e605db5efbeb4"
SEED = 713
MODEL = "bank-deposit"
FEATURE = "euribor3m"
SCENARIOS = ("control", "natural", "shifted")


def save_json(name, value):
    REPORTS.mkdir(exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=REPORTS, encoding="utf-8", delete=False) as out:
        json.dump(value, out, ensure_ascii=False, indent=2, allow_nan=False)
        tmp = out.name
    os.replace(tmp, REPORTS / name)
    return value


def prepare():
    DATA.mkdir(exist_ok=True)
    archive = DATA / "bank.zip"
    if not archive.exists():
        with urllib.request.urlopen(URL, timeout=90) as response:
            archive.with_suffix(".part").write_bytes(response.read())
        archive.with_suffix(".part").replace(archive)
    blob = archive.read_bytes()
    if hashlib.sha256(blob).hexdigest() != ZIP_HASH:
        raise ValueError("Unexpected UCI archive SHA256")
    with zipfile.ZipFile(io.BytesIO(blob)) as outer:
        with zipfile.ZipFile(io.BytesIO(outer.read("bank-additional.zip"))) as inner:
            raw = inner.read("bank-additional/bank-additional-full.csv")
    (DATA / "bank-additional-full.csv").write_bytes(raw)
    frame.cache_clear()
    parts = splits()
    previous = set()
    manifest = {}
    for key in ("baseline", "control", "train", "validation", "reserve"):
        ids = parts[key].index
        assert not previous.intersection(ids)
        previous.update(ids)
        manifest[key] = {"rows": len(ids), "first_id": int(ids.min()), "last_id": int(ids.max()),
                         "row_ids_sha256": hashlib.sha256(ids.to_numpy(dtype="<i8").tobytes()).hexdigest()}
    assert len(previous) == 41188 and len(parts["ab"]) == 9000
    return save_json("data_manifest.json", {"source": URL, "zip_sha256": ZIP_HASH,
                     "csv_sha256": hashlib.sha256(raw).hexdigest(), "splits": manifest,
                     "ab_rows": len(parts["ab"]), "features": list(features(frame()).columns)})


@lru_cache(maxsize=1)
def frame():
    df = pd.read_csv(DATA / "bank-additional-full.csv", sep=";")
    assert len(df) == 41188 and set(df.y) == {"yes", "no"}
    df.columns = df.columns.str.replace(".", "_", regex=False)
    df["y"] = df.y.eq("yes").astype(int)
    df.index.name = "source_row_id"
    return df


def features(df):
    return df.drop(columns=["duration", "y"])


def splits():
    df = frame()
    a, b, c = (int(len(df) * ratio) for ratio in (0.4, 0.6, 0.7))
    history = df.iloc[:a]
    control = history.index % 8 == 0
    baseline = history.loc[~control]
    reserve = df.iloc[c:]
    return dict(baseline=baseline, reference=baseline.iloc[::7], control=history.loc[control],
                train=df.iloc[a:b], validation=df.iloc[b:c], reserve=reserve, ab=reserve.iloc[:9000])


def sample(part, scenario):
    if scenario not in SCENARIOS:
        raise ValueError("Unknown scenario")
    pieces = splits()
    selected = pieces[part].copy()
    if scenario == "shifted":
        selected[FEATURE] += pieces["reference"][FEATURE].std(ddof=0)
    return selected

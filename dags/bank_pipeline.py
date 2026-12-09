from datetime import timedelta

import pendulum
import requests
from airflow import DAG
from airflow.operators.empty import EmptyOperator
from airflow.operators.python import BranchPythonOperator, PythonOperator
from airflow.sensors.python import PythonSensor

DEFAULTS = {"start_date": pendulum.datetime(2025, 1, 1, tz="UTC"), "catchup": False,
            "max_active_runs": 1, "schedule": "@daily", "tags": ["bank-homework"],
            "default_args": {"retries": 1, "retry_delay": timedelta(seconds=10)}}


def ready():
    response = requests.get("http://worker:8000/ready", timeout=20)
    response.raise_for_status()
    return response.json()["ready"]


def execute(job, dag_run, ti, **context):
    scenario = (dag_run.conf or {}).get("scenario")
    if job in ("train", "stage", "open"):
        scenario = ti.xcom_pull(task_ids="check_drift")["scenario"]
    response = requests.post(f"http://worker:8000/jobs/{job}", json={"scenario": scenario}, timeout=(5, 3600))
    print(response.status_code, response.text)
    response.raise_for_status()
    return response.json()


def drift_branch(ti, **context):
    return "train_pycaret" if ti.xcom_pull(task_ids="check_drift")["can_train"] else "skip_training"


def quality_branch(ti, **context):
    return "register_staging" if ti.xcom_pull(task_ids="train_pycaret").get("eligible") else "quality_hold"


with DAG("monitor_and_retrain", **DEFAULTS) as monitor:
    sense = PythonSensor(task_id="wait_for_batch", python_callable=ready, poke_interval=10, timeout=300, mode="reschedule")
    check = PythonOperator(task_id="check_drift", python_callable=execute, op_kwargs={"job": "drift"})
    branch = BranchPythonOperator(task_id="decide_retrain", python_callable=drift_branch)
    train = PythonOperator(task_id="train_pycaret", python_callable=execute, op_kwargs={"job": "train"})
    gate = BranchPythonOperator(task_id="check_quality", python_callable=quality_branch)
    stage = PythonOperator(task_id="register_staging", python_callable=execute, op_kwargs={"job": "stage"})
    start = PythonOperator(task_id="open_ab", python_callable=execute, op_kwargs={"job": "open"})
    sense >> check >> branch
    branch >> EmptyOperator(task_id="skip_training")
    branch >> train >> gate
    gate >> EmptyOperator(task_id="quality_hold")
    gate >> stage >> start

with DAG("evaluate_ab", **DEFAULTS) as ab:
    PythonOperator(task_id="analyze_and_decide", python_callable=execute, op_kwargs={"job": "evaluate"})

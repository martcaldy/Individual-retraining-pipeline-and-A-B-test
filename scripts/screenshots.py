"""Optional Windows UI capture with Playwright and installed Microsoft Edge."""
import argparse
import json
import os
import subprocess
from pathlib import Path

from playwright.sync_api import TimeoutError as PlaywrightTimeout, sync_playwright

REPORTS = Path(__file__).resolve().parents[1] / "reports"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("stage", choices=["before", "after"])
    args = parser.parse_args()
    airflow = "http://127.0.0.1:" + os.getenv("AIRFLOW_PORT", "18080")
    tracker = "http://127.0.0.1:" + os.getenv("MLFLOW_PORT", "15000")
    output = REPORTS / "screens"
    output.mkdir(exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page(viewport={"width": 1450, "height": 920}, device_scale_factor=1)
        page.goto(tracker + "/#/models/bank-deposit")
        page.get_by_text("Version 2", exact=True).first.wait_for(timeout=45000)
        intro = page.get_by_role("button", name="Try it now")
        try:
            intro.click(timeout=5000)
        except PlaywrightTimeout:
            pass
        if not page.get_by_text("Production", exact=True).count():
            page.get_by_role("switch", name="New model registry UI").click()
            page.get_by_role("button", name="Disable", exact=True).click()
        page.get_by_text("Production", exact=True).first.wait_for(timeout=45000)
        page.wait_for_timeout(550)
        page.screenshot(path=output / f"registry_{args.stage}.png")
        if args.stage == "after":
            page.goto(tracker + "/#/models/bank-controlled-demo")
            page.get_by_text("Archived", exact=True).first.wait_for(timeout=30000)
            page.get_by_text("Production", exact=True).first.wait_for(timeout=30000)
            page.screenshot(path=output / "registry_controlled_release.png")
        page.goto(airflow + "/login/")
        password = subprocess.check_output(["docker", "compose", "exec", "-T", "airflow", "cat",
                         "/opt/airflow/standalone_admin_password.txt"], encoding="utf-8").strip()
        page.locator("#username").fill("admin")
        page.locator("#password").fill(password)
        page.locator('input[type="submit"],button[type="submit"]').first.click()
        page.wait_for_url(lambda url: "/login" not in url)
        labels = ["control", "shifted"] if args.stage == "before" else ["final"]
        for label in labels:
            evidence = json.loads((REPORTS / f"airflow_{label}.json").read_text())
            page.goto(f"{airflow}/dags/{evidence['dag']}/grid?dag_run_id={evidence['run_id']}&tab=graph")
            page.get_by_text("analyze_and_decide" if label == "final" else "check_drift", exact=True).first.wait_for(timeout=30000)
            page.wait_for_timeout(1000)
            page.screenshot(path=output / f"airflow_{label}.png")
        browser.close()


if __name__ == "__main__":
    main()

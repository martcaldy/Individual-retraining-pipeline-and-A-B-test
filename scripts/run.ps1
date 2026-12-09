$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)

function Invoke-Compose {
    & docker compose @args
    if ($LASTEXITCODE -ne 0) { throw "Docker Compose failed: $args" }
}

Invoke-Compose build worker
Invoke-Compose up -d --no-build
$healthy = $false
for ($attempt = 0; $attempt -lt 90; $attempt++) {
    & docker compose exec -T worker python -c "import requests; requests.get('http://mlflow:5000/health',timeout=3).raise_for_status(); requests.get('http://router:8000/health',timeout=3).raise_for_status()" 2>$null
    if ($LASTEXITCODE -eq 0) { $healthy = $true; break }
    Start-Sleep -Seconds 2
}
if (-not $healthy) { throw "Inspect docker compose logs mlflow router worker" }
Invoke-Compose exec -T worker python -m pipeline.cli smoke
Invoke-Compose exec -T worker python -m pipeline.cli init
Invoke-Compose exec -T worker python -m pipeline.cli natural
Invoke-Compose exec -T airflow python /opt/homework/scripts/trigger.py monitor_and_retrain control --scenario control --reuse-success
Invoke-Compose exec -T airflow python /opt/homework/scripts/trigger.py monitor_and_retrain shifted --scenario shifted --reuse-success
Invoke-Compose exec -T airflow python /opt/homework/scripts/trigger.py evaluate_ab before --reuse-success
Invoke-Compose exec -T worker python -m pipeline.cli demo
Invoke-Compose exec -T worker python -m pipeline.cli replay
Invoke-Compose exec -T airflow python /opt/homework/scripts/trigger.py evaluate_ab final --reuse-success
Invoke-Compose exec -T worker python -m pipeline.cli controls
Invoke-Compose exec -T worker python -m pipeline.cli audit
Invoke-Compose exec -T worker python -m pipeline.report

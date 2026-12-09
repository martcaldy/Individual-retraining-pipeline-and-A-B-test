$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)

function Invoke-Compose {
    & docker compose @args
    if ($LASTEXITCODE -ne 0) { throw "Docker Compose failed: $args" }
}

Invoke-Compose build worker
Invoke-Compose up -d --no-build --wait --wait-timeout 300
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

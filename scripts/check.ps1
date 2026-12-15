$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $PSScriptRoot
Set-Location $projectRoot

docker compose exec -T backend pytest -q
if ($LASTEXITCODE -ne 0) { throw "Arka uç testleri başarısız oldu." }
docker compose exec -T frontend npm run lint
if ($LASTEXITCODE -ne 0) { throw "Arayüz kod kontrolü başarısız oldu." }
docker compose exec -T frontend npm run build
if ($LASTEXITCODE -ne 0) { throw "Arayüz derlemesi başarısız oldu." }

$health = Invoke-RestMethod -Uri "http://localhost:8000/api/health"
if ($health.status -ne "ok") {
    throw "API sağlık kontrolü başarısız."
}

Write-Host "Tüm kontroller başarılı."


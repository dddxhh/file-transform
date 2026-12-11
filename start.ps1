$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root

$venv = Join-Path $root ".venv"
if (-not (Test-Path $venv)) {
    Write-Host "创建 Python 虚拟环境..."
    py -m venv $venv
}

$python = Join-Path $venv "Scripts\python.exe"
$uvicorn = Join-Path $venv "Scripts\uvicorn.exe"

if (-not (Test-Path (Join-Path $venv "Lib\site-packages\fastapi"))) {
    Write-Host "安装后端依赖..."
    & $python -m pip install -r (Join-Path $root "backend\requirements.txt")
}

$dist = Join-Path $root "frontend\dist\index.html"
if (-not (Test-Path $dist)) {
    Write-Host "构建前端..."
    Push-Location (Join-Path $root "frontend")
    npm install
    npm run build
    Pop-Location
}

Write-Host "启动：http://127.0.0.1:8000"
Set-Location (Join-Path $root "backend")
& $uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1

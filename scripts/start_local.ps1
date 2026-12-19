<#
.SYNOPSIS
    Запуск локальных сервисов «Ориентир»: PostgreSQL (pgvector), Ollama и API.

.DESCRIPTION
    Запускает только те компоненты, которые ещё не слушают свои порты.
    Для PostgreSQL, Ollama и API используются пути по умолчанию для этой
    машины (G:\AIKA\runtime, G:\SQLpostgress, H:\Ollama); их можно
    переопределить параметрами.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\start_local.ps1

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\start_local.ps1 -SkipOllama
#>
[CmdletBinding()]
param(
    [string]$ProjectRoot = '',
    [string]$RuntimeRoot = 'G:\AIKA\runtime',
    [string]$PgBin = 'G:\SQLpostgress\bin',
    [string]$PgData = 'G:\AIKA\runtime\pgdata',
    [string]$OllamaExe = 'H:\Ollama\ollama.exe',
    [string]$BindHost = '127.0.0.1',
    [int]$PgPort = 55432,
    [int]$OllamaPort = 11434,
    [int]$ApiPort = 8000,
    [switch]$SkipOllama
)

$ErrorActionPreference = 'Stop'
$env:PYTHONUTF8 = '1'
$env:PYTHONIOENCODING = 'utf-8'
if (-not $ProjectRoot) { $ProjectRoot = Split-Path -Parent $PSScriptRoot }
try { [Console]::OutputEncoding = [Text.Encoding]::UTF8 } catch { }

function Test-PortListening([int]$Port) {
    $conn = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
    return [bool]$conn
}

function Wait-Port([int]$Port, [int]$TimeoutSeconds) {
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        if (Test-PortListening $Port) { return $true }
        Start-Sleep -Milliseconds 500
    }
    return (Test-PortListening $Port)
}

$ProjectRoot = (Resolve-Path -LiteralPath $ProjectRoot).Path
$python = Join-Path $ProjectRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) {
    throw "Не найдено виртуальное окружение $python. Сначала выполните scripts\setup_local.ps1."
}
New-Item -ItemType Directory -Path $RuntimeRoot -Force | Out-Null

Write-Host '=== Ориентир: запуск сервисов ===' -ForegroundColor Cyan

# 1. PostgreSQL
if (Test-PortListening $PgPort) {
    Write-Host "[ok] PostgreSQL уже слушает 127.0.0.1:$PgPort"
} else {
    $pgCtl = Join-Path $PgBin 'pg_ctl.exe'
    if (-not (Test-Path -LiteralPath $pgCtl)) { throw "Не найден $pgCtl. Укажите каталог PostgreSQL в параметре -PgBin." }
    if (-not (Test-Path -LiteralPath $PgData)) { throw "Не найден каталог данных PostgreSQL: $PgData. Выполните scripts\setup_local.ps1." }

    $pidFile = Join-Path $PgData 'postmaster.pid'
    $postgres = Get-Process postgres -ErrorAction SilentlyContinue
    if (-not $postgres -and (Test-Path -LiteralPath $pidFile)) {
        Write-Host '[i] Обнаружен устаревший postmaster.pid после перезагрузки — удаляю'
        Remove-Item -LiteralPath $pidFile -Force -ErrorAction SilentlyContinue
    }
    $pgLog = Join-Path $RuntimeRoot 'postgres.log'
    Write-Host '[..] Запуск PostgreSQL...'
    Start-Process -FilePath $pgCtl -ArgumentList @('-D', "`"$PgData`"", '-l', "`"$pgLog`"", 'start') -WindowStyle Hidden `
        -RedirectStandardOutput (Join-Path $RuntimeRoot 'pg_ctl.out.log') `
        -RedirectStandardError (Join-Path $RuntimeRoot 'pg_ctl.err.log') | Out-Null
    if (-not (Wait-Port $PgPort 45)) {
        if (Test-Path -LiteralPath $pgLog) {
            Write-Host 'Последние строки postgres.log:'
            Get-Content -LiteralPath $pgLog -Tail 12 | ForEach-Object { Write-Host "  $_" }
        }
        throw "PostgreSQL не запустился на порту $PgPort. Смотрите $pgLog"
    }
    Write-Host "[ok] PostgreSQL запущен на 127.0.0.1:$PgPort"
}

# 2. Ollama
if ($SkipOllama) {
    Write-Host '[i] Запуск Ollama пропущен (-SkipOllama)'
} elseif (Test-PortListening $OllamaPort) {
    Write-Host "[ok] Ollama уже слушает 127.0.0.1:$OllamaPort"
} else {
    if (-not (Test-Path -LiteralPath $OllamaExe)) { throw "Не найден $OllamaExe. Укажите путь в параметре -OllamaExe." }
    Write-Host '[..] Запуск Ollama...'
    Start-Process -FilePath $OllamaExe -ArgumentList 'serve' -WindowStyle Hidden `
        -RedirectStandardOutput (Join-Path $RuntimeRoot 'ollama.out.log') `
        -RedirectStandardError (Join-Path $RuntimeRoot 'ollama.err.log') | Out-Null
    if (-not (Wait-Port $OllamaPort 45)) {
        throw "Ollama не запустилась на порту $OllamaPort. Смотрите $RuntimeRoot\ollama.err.log"
    }
    Write-Host "[ok] Ollama запущена на 127.0.0.1:$OllamaPort"
}

# 3. API (FastAPI/uvicorn)
$apiBase = "http://${BindHost}:$ApiPort"
if (Test-PortListening $ApiPort) {
    Write-Host "[ok] API уже слушает порт $ApiPort"
} else {
    $apiOut = Join-Path $RuntimeRoot 'api.out.log'
    $apiErr = Join-Path $RuntimeRoot 'api.err.log'
    Write-Host '[..] Запуск API (uvicorn app.main:app)...'
    Start-Process -FilePath $python `
        -ArgumentList @('-m', 'uvicorn', 'app.main:app', '--host', $BindHost, '--port', "$ApiPort") `
        -WorkingDirectory (Join-Path $ProjectRoot 'backend') -WindowStyle Hidden `
        -RedirectStandardOutput $apiOut -RedirectStandardError $apiErr | Out-Null
    if (-not (Wait-Port $ApiPort 45)) {
        if (Test-Path -LiteralPath $apiErr) {
            Write-Host 'Последние строки api.err.log:'
            Get-Content -LiteralPath $apiErr -Tail 12 | ForEach-Object { Write-Host "  $_" }
        }
        throw "API не запустился на порту $ApiPort. Смотрите $apiErr"
    }
    Write-Host "[ok] API запущен на $apiBase"
}

# 4. Проверка здоровья
Start-Sleep -Seconds 1
try {
    $health = Invoke-RestMethod -Uri "$apiBase/api/health" -TimeoutSec 40
    $statusLine = "[health] status={0}; БД={1}; Ollama={2}; LLM={3}; embeddings={4}" -f `
        $health.status, $health.database, $health.ollama, $health.llm_model.available, $health.embed_model.available
    Write-Host $statusLine
    if ($health.status -ne 'ok') {
        Write-Warning "Приложение работает в деградированном режиме: $($health.detail)"
        Write-Warning "Проверьте модели: & '$OllamaExe' list"
        exit 2
    }
    Write-Host "[ok] Приложение готово: $apiBase  (Swagger: $apiBase/docs)" -ForegroundColor Green
} catch {
    Write-Warning "Не удалось получить /api/health: $($_.Exception.Message). Смотрите $RuntimeRoot\api.err.log"
    exit 1
}

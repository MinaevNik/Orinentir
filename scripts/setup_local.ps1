<#
.SYNOPSIS
    Первичная настройка и запуск «Ориентир» на локальной машине (без Docker).

.DESCRIPTION
    Скрипт идемпотентен: существующие .venv, каталог данных PostgreSQL
    и собранный frontend не пересоздаются. Он проверяет зависимости,
    поднимает PostgreSQL (pgvector), Ollama и API, применяет миграции
    Alembic и загружает демо-данные.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\setup_local.ps1

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\setup_local.ps1 -SkipFrontend -SkipDemoData
#>
[CmdletBinding()]
param(
    [string]$ProjectRoot = '',
    [string]$RuntimeRoot = 'G:\AIKA\runtime',
    [string]$PgBin = 'G:\SQLpostgress\bin',
    [string]$PgData = 'G:\AIKA\runtime\pgdata',
    [string]$PgVectorDir = 'G:\AIKA\runtime\pgvector',
    [string]$OllamaExe = 'H:\Ollama\ollama.exe',
    [int]$PgPort = 55432,
    [int]$OllamaPort = 11434,
    [switch]$SkipFrontend,
    [switch]$RebuildFrontend,
    [switch]$SkipMigrations,
    [switch]$SkipDemoData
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

function Invoke-Checked([string]$FilePath, [string[]]$Arguments, [string]$ErrorMessage) {
    & $FilePath @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$ErrorMessage (код выхода $LASTEXITCODE)" }
}

$ProjectRoot = (Resolve-Path -LiteralPath $ProjectRoot).Path
Set-Location -LiteralPath $ProjectRoot
$backendDir = Join-Path $ProjectRoot 'backend'
$frontendDir = Join-Path $ProjectRoot 'frontend'

Write-Host '=== Ориентир: настройка локального окружения ===' -ForegroundColor Cyan
Write-Host "Корень проекта: $ProjectRoot"

# 1. Файл .env
$envFile = Join-Path $ProjectRoot '.env'
$envExample = Join-Path $ProjectRoot '.env.example'
if (-not (Test-Path -LiteralPath $envFile)) {
    if (-not (Test-Path -LiteralPath $envExample)) { throw "Не найден $envExample" }
    Copy-Item -LiteralPath $envExample -Destination $envFile
    Write-Host '[i] Создан .env из .env.example. При необходимости поменяйте APP_SECRET_KEY и пароли.' -ForegroundColor Yellow
} else {
    Write-Host '[ok] .env уже существует — оставляю без изменений'
}

# 2. Виртуальное окружение Python (uv)
$python = Join-Path $ProjectRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) {
    Write-Host '[..] Создание .venv через uv sync...'
    $uv = Get-Command uv -ErrorAction SilentlyContinue
    if ($uv) {
        Invoke-Checked $uv.Source @('sync') 'Не удалось установить зависимости через uv sync'
    } else {
        $sysPython = Get-Command python -ErrorAction SilentlyContinue
        $uvViaModule = $false
        if ($sysPython) {
            & $sysPython.Source -m uv --version *> $null
            $uvViaModule = ($LASTEXITCODE -eq 0)
        }
        if ($uvViaModule) {
            Invoke-Checked $sysPython.Source @('-m', 'uv', 'sync') 'Не удалось установить зависимости через python -m uv sync'
        } else {
            throw 'Не найден uv. Установите его: powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex" — и повторите скрипт.'
        }
    }
} else {
    Write-Host '[ok] Виртуальное окружение .venv уже создано'
}
if (-not (Test-Path -LiteralPath $python)) { throw 'Не найден .venv\Scripts\python.exe после установки зависимостей' }

# 3. Frontend (React + Vite)
if (-not $SkipFrontend) {
    if (-not (Get-Command npm -ErrorAction SilentlyContinue)) {
        Write-Warning 'npm не найден — интерфейс не будет собран. Установите Node.js 20+ и повторите скрипт.'
    } else {
        Push-Location -LiteralPath $frontendDir
        try {
            if (-not (Test-Path -LiteralPath 'node_modules') -or -not (Test-Path -LiteralPath 'dist\index.html') -or $RebuildFrontend) {
                if (-not (Test-Path -LiteralPath 'node_modules')) {
                    Write-Host '[..] npm ci...'
                    Invoke-Checked 'npm' @('ci', '--no-audit', '--no-fund') 'Ошибка npm ci'
                }
                if ($RebuildFrontend -or -not (Test-Path -LiteralPath 'dist\index.html')) {
                    Write-Host '[..] Сборка интерфейса (npm run build)...'
                    Invoke-Checked 'npm' @('run', 'build') 'Ошибка сборки frontend'
                }
            }
            if (Test-Path -LiteralPath 'dist\index.html') { Write-Host '[ok] frontend/dist собран' }
        } finally {
            Pop-Location
        }
    }
} else {
    Write-Host '[i] Сборка frontend пропущена (-SkipFrontend)'
}

New-Item -ItemType Directory -Path $RuntimeRoot -Force | Out-Null

# 4. PostgreSQL + pgvector
$pgCtl = Join-Path $PgBin 'pg_ctl.exe'
$initdb = Join-Path $PgBin 'initdb.exe'
$psql = Join-Path $PgBin 'psql.exe'
$createdb = Join-Path $PgBin 'createdb.exe'
foreach ($tool in @($pgCtl, $initdb, $psql, $createdb)) {
    if (-not (Test-Path -LiteralPath $tool)) { throw "Не найден $tool. Укажите каталог PostgreSQL в параметре -PgBin." }
}

if (-not (Test-Path -LiteralPath $PgData)) {
    $vectorDll = Join-Path $PgVectorDir 'lib\vector.dll'
    if (-not (Test-Path -LiteralPath $vectorDll)) {
        throw "Не найден pgvector ($vectorDll). Скопируйте pgvector 0.8+/1.x для PostgreSQL в $PgVectorDir (lib\vector.dll и share\extension\vector*)."
    }
    Write-Host "[..] Инициализация кластера PostgreSQL в $PgData..."
    New-Item -ItemType Directory -Path (Split-Path -Parent $PgData) -Force | Out-Null
    Invoke-Checked $initdb @('-D', $PgData, '-U', 'aika', '-A', 'trust', '-E', 'UTF8', '--locale=C') 'initdb завершился с ошибкой'

    $vectorPosix = $PgVectorDir.Replace('\', '/')
    $confPath = Join-Path $PgData 'postgresql.conf'
    $extra = @"

# ── Ориентир: локальный кластер и pgvector ──
port = $PgPort
listen_addresses = '127.0.0.1'
dynamic_library_path = '`$libdir;$vectorPosix/lib'
extension_control_path = '`$system;$vectorPosix/share'
"@
    Add-Content -LiteralPath $confPath -Value $extra -Encoding UTF8
    Write-Host '[ok] Кластер инициализирован, pgvector подключён через dynamic_library_path/extension_control_path'
} else {
    Write-Host '[ok] Каталог данных PostgreSQL уже существует'
}

if (-not (Test-PortListening $PgPort)) {
    $pidFile = Join-Path $PgData 'postmaster.pid'
    $postgres = Get-Process postgres -ErrorAction SilentlyContinue
    if (-not $postgres -and (Test-Path -LiteralPath $pidFile)) {
        Write-Host '[i] Удаляю устаревший postmaster.pid (сервер не запущен)'
        Remove-Item -LiteralPath $pidFile -Force -ErrorAction SilentlyContinue
    }
    Write-Host '[..] Запуск PostgreSQL...'
    $pgLog = Join-Path $RuntimeRoot 'postgres.log'
    Start-Process -FilePath $pgCtl -ArgumentList @('-D', "`"$PgData`"", '-l', "`"$pgLog`"", 'start') -WindowStyle Hidden `
        -RedirectStandardOutput (Join-Path $RuntimeRoot 'pg_ctl.out.log') `
        -RedirectStandardError (Join-Path $RuntimeRoot 'pg_ctl.err.log') | Out-Null
    if (-not (Wait-Port $PgPort 40)) {
        if (Test-Path -LiteralPath $pgLog) { Get-Content -LiteralPath $pgLog -Tail 15 | ForEach-Object { Write-Host "  $_" } }
        throw "PostgreSQL не запустился на порту $PgPort. Смотрите $pgLog"
    }
}
Write-Host "[ok] PostgreSQL слушает 127.0.0.1:$PgPort"

$dbExists = (& $psql -h 127.0.0.1 -p $PgPort -U aika -d postgres -w -tAc "SELECT 1 FROM pg_database WHERE datname = 'aika'" 2>$null)
if ($dbExists -notmatch '1') {
    Write-Host '[..] Создание базы данных aika...'
    Invoke-Checked $createdb @('-h', '127.0.0.1', '-p', "$PgPort", '-U', 'aika', '-w', 'aika') 'Не удалось создать базу данных aika'
}
Write-Host '[ok] База данных aika доступна'

# 5. Ollama и локальные модели
if (-not (Test-PortListening $OllamaPort)) {
    if (-not (Test-Path -LiteralPath $OllamaExe)) { throw "Не найден ollama.exe: $OllamaExe. Укажите путь в параметре -OllamaExe." }
    Write-Host '[..] Запуск Ollama...'
    Start-Process -FilePath $OllamaExe -ArgumentList 'serve' -WindowStyle Hidden `
        -RedirectStandardOutput (Join-Path $RuntimeRoot 'ollama.out.log') `
        -RedirectStandardError (Join-Path $RuntimeRoot 'ollama.err.log') | Out-Null
    if (-not (Wait-Port $OllamaPort 40)) { throw "Ollama не запустилась на порту $OllamaPort. Смотрите $RuntimeRoot\ollama.err.log" }
}
Write-Host "[ok] Ollama слушает 127.0.0.1:$OllamaPort"
try {
    $tags = Invoke-RestMethod -Uri "http://127.0.0.1:$OllamaPort/api/tags" -TimeoutSec 15
    $modelNames = @($tags.models | ForEach-Object { [string]$_.name })
    if (-not ($modelNames | Where-Object { $_ -like 'bge-m3*' })) {
        Write-Warning "Модель эмбеддингов bge-m3 не найдена. Выполните: & '$OllamaExe' pull bge-m3"
    }
    if (-not ($modelNames | Where-Object { $_ -like 'qwen3.5*' })) {
        Write-Warning "Модель ответов qwen3.5 не найдена. Выполните: & '$OllamaExe' pull registry.ollama.com/library/qwen3.5:9b-q4_K_M"
    }
} catch {
    Write-Warning "Не удалось получить список моделей Ollama: $($_.Exception.Message)"
}

# 6. Миграции Alembic
if (-not $SkipMigrations) {
    Write-Host '[..] Миграции Alembic...'
    Push-Location -LiteralPath $ProjectRoot
    try {
        Invoke-Checked $python @('-m', 'alembic', '-c', 'alembic.ini', 'upgrade', 'head') 'Миграции Alembic завершились с ошибкой'
    } finally {
        Pop-Location
    }
    Write-Host '[ok] Схема БД актуальна'
}

# 7. Пользователи и демо-данные (идемпотентно)
Push-Location -LiteralPath $backendDir
try {
    Write-Host '[..] Базовые пользователи (python -m app.seed)...'
    Invoke-Checked $python @('-m', 'app.seed') 'Не удалось создать базовых пользователей'
    if (-not $SkipDemoData) {
        Write-Host '[..] Демонстрационные документы и их индексация (python -m app.seed_demo)...'
        & $python -m app.seed_demo
        if ($LASTEXITCODE -ne 0) {
            Write-Warning 'Демо-документы проиндексированы не полностью (обычно из-за недоступной Ollama). Повторите позже: .venv\Scripts\python.exe -m app.seed_demo (из каталога backend).'
        }
    }
} finally {
    Pop-Location
}

# 8. Запуск API (PostgreSQL и Ollama уже работают)
& (Join-Path $PSScriptRoot 'start_local.ps1') -ProjectRoot $ProjectRoot -RuntimeRoot $RuntimeRoot `
    -PgBin $PgBin -PgData $PgData -OllamaExe $OllamaExe -PgPort $PgPort -OllamaPort $OllamaPort

Write-Host ''
Write-Host '=== Готово ===' -ForegroundColor Green
Write-Host 'Интерфейс: http://127.0.0.1:8000   Swagger: http://127.0.0.1:8000/docs'
Write-Host 'Демо-аккаунты:'
Write-Host '  admin@company.ru / Admin123!      — администратор'
Write-Host '  hr@company.ru / Hr123456!         — HR-менеджер'
Write-Host '  finance@company.ru / Finance123!  — финансовый менеджер'
Write-Host '  employee@company.ru / User12345!  — сотрудник (только публичные документы)'
Write-Host 'MCP-сервер: .venv\Scripts\python.exe scripts\run_mcp.py (stdio) или scripts\test_mcp.py (проверка)'
Write-Host 'Остановка: powershell -ExecutionPolicy Bypass -File scripts\stop_local.ps1'

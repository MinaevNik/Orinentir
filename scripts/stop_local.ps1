<#
.SYNOPSIS
    Остановка локальных сервисов «Ориентир» (API, Ollama, PostgreSQL).

.DESCRIPTION
    Останавливает API на порту 8000, процессы Ollama и кластер PostgreSQL
    (pg_ctl stop -m fast). Данные БД и загруженные файлы сохраняются.
    Чтобы оставить Ollama или PostgreSQL запущенными, используйте
    переключатели -KeepOllama и -KeepPostgres.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\stop_local.ps1

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\stop_local.ps1 -KeepPostgres
#>
[CmdletBinding()]
param(
    [string]$PgBin = 'G:\SQLpostgress\bin',
    [string]$PgData = 'G:\AIKA\runtime\pgdata',
    [int]$PgPort = 55432,
    [int]$ApiPort = 8000,
    [switch]$KeepOllama,
    [switch]$KeepPostgres
)

$ErrorActionPreference = 'Stop'
try { [Console]::OutputEncoding = [Text.Encoding]::UTF8 } catch { }

function Test-PortListening([int]$Port) {
    $conn = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
    return [bool]$conn
}

Write-Host '=== Ориентир: остановка сервисов ===' -ForegroundColor Cyan

# 1. API
$apiConnections = @(Get-NetTCPConnection -LocalPort $ApiPort -State Listen -ErrorAction SilentlyContinue)
if ($apiConnections.Count -eq 0) {
    Write-Host "[i] API на порту $ApiPort не запущен"
} else {
    $pids = @($apiConnections | Select-Object -ExpandProperty OwningProcess -Unique)
    foreach ($procId in $pids) {
        $proc = Get-Process -Id $procId -ErrorAction SilentlyContinue
        if ($proc) {
            Write-Host "[..] Остановка API: $($proc.ProcessName) (PID $procId)"
            Stop-Process -Id $procId -Force -ErrorAction SilentlyContinue
        }
    }
    Start-Sleep -Milliseconds 700
    if (Test-PortListening $ApiPort) { Write-Warning "Порт $ApiPort всё ещё занят" } else { Write-Host '[ok] API остановлен' }
}

# 2. Ollama
if ($KeepOllama) {
    Write-Host '[i] Ollama оставлена запущенной (-KeepOllama)'
} else {
    $ollamaProcesses = @(Get-Process -Name 'ollama', 'ollama app' -ErrorAction SilentlyContinue)
    if ($ollamaProcesses.Count -eq 0) {
        Write-Host '[i] Процессы Ollama не найдены'
    } else {
        foreach ($proc in $ollamaProcesses) {
            Write-Host "[..] Остановка Ollama: $($proc.ProcessName) (PID $($proc.Id))"
            Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue
        }
        Start-Sleep -Milliseconds 500
        Write-Host '[ok] Ollama остановлена'
    }
}

# 3. PostgreSQL
if ($KeepPostgres) {
    Write-Host '[i] PostgreSQL оставлен запущенным (-KeepPostgres)'
} elseif (-not (Test-PortListening $PgPort)) {
    Write-Host "[i] PostgreSQL на порту $PgPort не запущен"
} else {
    $pgCtl = Join-Path $PgBin 'pg_ctl.exe'
    if (-not (Test-Path -LiteralPath $pgCtl)) { throw "Не найден $pgCtl — остановите PostgreSQL вручную или укажите -PgBin." }
    if (-not (Test-Path -LiteralPath $PgData)) { throw "Не найден каталог данных PostgreSQL: $PgData" }
    Write-Host '[..] Остановка PostgreSQL (pg_ctl stop -m fast)...'
    & $pgCtl -D $PgData -m fast stop | Out-Null
    if ($LASTEXITCODE -ne 0) { Write-Warning "pg_ctl stop вернул код $LASTEXITCODE" }
    Start-Sleep -Milliseconds 500
    if (Test-PortListening $PgPort) { Write-Warning "Порт $PgPort всё ещё занят" } else { Write-Host '[ok] PostgreSQL остановлен' }
}

Write-Host '=== Готово ===' -ForegroundColor Green

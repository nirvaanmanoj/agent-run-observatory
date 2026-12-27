# Start, stop or check the local PostgreSQL server.
# Usage: powershell -ExecutionPolicy Bypass -File scripts\db.ps1 start|stop|restart|status
param(
    [Parameter(Mandatory)][ValidateSet("start", "stop", "restart", "status")][string]$Action,
    [string]$PgBin = "C:\dev\tools\postgresql-18.7\bin",
    [string]$DataDir = "C:\dev\data\agent-run-observatory"
)

$pgCtl = Join-Path $PgBin "pg_ctl.exe"
if (-not (Test-Path $pgCtl)) {
    Write-Host "PostgreSQL not found in $PgBin. See docs/DEVELOPMENT.md."
    exit 1
}
$log = Join-Path $DataDir "server.log"

# "-w" waits until the server is ready. "-m fast" disconnects clients and shuts down cleanly.
switch ($Action) {
    "start"   { & $pgCtl start -w -D $DataDir -l $log }
    "stop"    { & $pgCtl stop -w -D $DataDir -m fast }
    "restart" { & $pgCtl restart -w -D $DataDir -m fast -l $log }
    "status"  { & $pgCtl status -D $DataDir }
}
exit $LASTEXITCODE

<#
.SYNOPSIS
  Run one queue benchmark batch: boot workers, dispatch a workload, drain, stop workers.

.DESCRIPTION
  Every batch is identified by a run id that is written into every trace row, so the analysis can
  group jobs by (run, workers, profile) later. The queue table is truncated before each batch so a
  previous batch cannot leak into this one.

  Workers idle-poll at 200 ms rather than 0: with a database queue, a zero sleep turns every idle
  worker into a tight polling loop against the same table, which is both unrealistic for production
  and hostile to measurement.

.EXAMPLE
  .\run_batch.ps1 -Run w4-mixed-r1 -Workers 4 -Jobs 200 -Profile mixed -Seed 11
#>
param(
  [Parameter(Mandatory = $true)][string]$Run,
  [int]$Workers = 1,
  [int]$Jobs = 200,
  [ValidateSet('uniform', 'mixed', 'skewed')][string]$Profile = 'mixed',
  [int]$Seed = 1,
  [string]$AppDir = '',
  [string]$Db = 'queuebench',
  [string]$Php = 'D:\xampp\php\php.exe',
  [string]$Mysql = 'D:\xampp\mysql\bin\mysql.exe'
)

$ErrorActionPreference = 'Stop'

# Resolve the application directory for both layouts: the repository (../laravel-app) and the
# working tree (../app). Callers may override with -AppDir.
if (-not $AppDir) {
  $sibling = Join-Path (Split-Path $PSScriptRoot -Parent) 'laravel-app'
  if (-not (Test-Path $sibling)) { $sibling = Join-Path (Split-Path $PSScriptRoot -Parent) 'app' }
  $AppDir = (Resolve-Path $sibling).Path
}

$log = Join-Path $AppDir 'storage\app\bench\batches.log'
Push-Location $AppDir

function Log([string]$msg) {
  $line = "[{0}] {1}" -f (Get-Date -Format 'HH:mm:ss'), $msg
  Write-Host $line
  Add-Content -Path $log -Value $line
}

function Queue-Depth {
  [int](& $Mysql -u root -N -B $Db -e "select count(*) from jobs;")
}

& $Mysql -u root $Db -e "truncate table jobs; truncate table failed_jobs;" | Out-Null

$workerProcs = @()
try {
  for ($i = 1; $i -le $Workers; $i++) {
    $errFile = Join-Path $AppDir ("storage\app\bench\worker_err_{0}_{1}.log" -f $Run, $i)
    $workerProcs += Start-Process -FilePath $Php `
      -ArgumentList 'artisan', 'queue:work', '--queue=default', '--tries=1', '--timeout=60', '--sleep=0.2', '--memory=512' `
      -WorkingDirectory $AppDir -WindowStyle Hidden -RedirectStandardError $errFile -PassThru
  }

  Start-Sleep -Milliseconds 1500   # let workers boot before the first arrival

  $t0 = Get-Date
  & $Php artisan bench:dispatch --run=$Run --jobs=$Jobs --profile=$Profile --seed=$Seed --workers=$Workers --no-interaction | Out-Null

  # drain: queue must be empty for one second; no progress for 45 s counts as a stall
  $emptySince = $null
  $lastDepth = -1
  $lastChange = Get-Date
  while ($true) {
    $remaining = Queue-Depth
    if ($remaining -ne $lastDepth) {
      $lastDepth = $remaining
      $lastChange = Get-Date
    }
    if ($remaining -eq 0) {
      if ($null -eq $emptySince) { $emptySince = Get-Date }
      elseif (((Get-Date) - $emptySince).TotalSeconds -ge 1.0) { break }
    } else {
      $emptySince = $null
    }
    if (((Get-Date) - $lastChange).TotalSeconds -gt 45) {
      Log "STALL $Run remaining=$remaining"
      break
    }
    if (((Get-Date) - $t0).TotalSeconds -gt 600) { Log "TIMEOUT $Run"; break }
    Start-Sleep -Milliseconds 150
  }

  $elapsed = ((Get-Date) - $t0).TotalSeconds
  $failed = [int](& $Mysql -u root -N -B $Db -e "select count(*) from failed_jobs;")
  Log ("done {0} workers={1} jobs={2} profile={3} elapsed={4:N1}s failed={5}" -f $Run, $Workers, $Jobs, $Profile, $elapsed, $failed)
}
finally {
  foreach ($p in $workerProcs) {
    if (-not $p.HasExited) { Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue }
  }
  & $Mysql -u root $Db -e "truncate table jobs;" | Out-Null
  Pop-Location
}


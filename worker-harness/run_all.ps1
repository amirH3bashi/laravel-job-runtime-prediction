<#
.SYNOPSIS
  Full measurement sweep: workers x profile x repetitions.

.DESCRIPTION
  Each batch is one independent experiment. The order is randomised so that thermal drift and
  background load do not line up with a single configuration.
#>
param(
  [int]$Jobs = 250,
  [int[]]$WorkerLevels = @(1, 2, 4, 6),
  [string[]]$Profiles = @('uniform', 'mixed', 'skewed'),
  [int]$Reps = 3,
  [string]$AppDir = '',
  [string]$Db = 'queuebench',
  [string]$Script = (Join-Path $PSScriptRoot 'run_batch.ps1')
)

$ErrorActionPreference = 'Stop'

$plan = @()
foreach ($w in $WorkerLevels) {
  foreach ($p in $Profiles) {
    for ($r = 1; $r -le $Reps; $r++) {
      $plan += [pscustomobject]@{ Workers = $w; Profile = $p; Rep = $r }
    }
  }
}

$plan = $plan | Get-Random -Count $plan.Count
$i = 0
$t0 = Get-Date
foreach ($b in $plan) {
  $i++
  $run = "w{0}-{1}-r{2}" -f $b.Workers, $b.Profile, $b.Rep
  Write-Host ("[{0}/{1}] {2}" -f $i, $plan.Count, $run)
  $seed = ($b.Workers * 100) + ($b.Rep * 7) + [int]$b.Profile.Length
  $extra = @{}
  if ($AppDir) { $extra['AppDir'] = $AppDir }
  if ($Db) { $extra['Db'] = $Db }
  & powershell -ExecutionPolicy Bypass -File $Script -Run $run -Workers $b.Workers -Jobs $Jobs -Profile $b.Profile -Seed $seed @extra
}

$mins = ((Get-Date) - $t0).TotalMinutes
Write-Host ("sweep finished in {0:N1} min" -f $mins)

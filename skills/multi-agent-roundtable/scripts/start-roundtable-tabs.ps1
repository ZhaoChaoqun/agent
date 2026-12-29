<#
.SYNOPSIS
Thin PowerShell 5.1+ entrypoint for WezTerm roundtable tab reuse/launch on Windows.

.DESCRIPTION
Resolves -RepoPath against PowerShell's current location (Resolve-Path -LiteralPath),
locates a real Python >= 3.10 executable (skipping WindowsApps Store stubs), and delegates
all path/role/session/WezTerm RPC logic to `roundtable_helper.py tabs`.
#>

param(
  [string]$RepoPath = (Get-Location).Path,
  [string[]]$Agents = @("claude", "codex", "gemini", "grok"),
  [ValidateSet("hot", "bakeoff")]
  [string]$Role = "hot",
  [switch]$Resume,
  [switch]$Restart,
  [switch]$ConfirmRestart,
  [switch]$AllowDangerousPermissions,
  [switch]$DryRun,
  [string]$WezTermPath,
  [string]$PythonPath
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

function Format-Win32Arg {
  param([string]$Value)
  if ($null -eq $Value) { return '""' }
  if ($Value.Length -gt 0 -and $Value -notmatch '[\s"]') { return $Value }
  $sb = New-Object System.Text.StringBuilder
  [void]$sb.Append('"')
  $bs = 0
  for ($i = 0; $i -lt $Value.Length; $i++) {
    $ch = $Value[$i]
    if ($ch -eq '\') {
      $bs++
    } elseif ($ch -eq '"') {
      if ($bs -gt 0) { [void]$sb.Append('\', $bs * 2); $bs = 0 }
      [void]$sb.Append('\"')
    } else {
      if ($bs -gt 0) { [void]$sb.Append('\', $bs); $bs = 0 }
      [void]$sb.Append($ch)
    }
  }
  if ($bs -gt 0) { [void]$sb.Append('\', $bs * 2) }
  [void]$sb.Append('"')
  return $sb.ToString()
}

function Invoke-Utf8Process {
  param(
    [Parameter(Mandatory = $true)][string]$FilePath,
    [string[]]$ArgumentList = @(),
    [hashtable]$ExtraEnv = $null
  )
  $utf8 = New-Object System.Text.UTF8Encoding($false)
  $psi = New-Object System.Diagnostics.ProcessStartInfo
  $psi.FileName = $FilePath
  $psi.Arguments = (($ArgumentList | ForEach-Object { Format-Win32Arg -Value $_ }) -join " ")
  $psi.UseShellExecute = $false
  $psi.CreateNoWindow = $true
  $psi.RedirectStandardOutput = $true
  $psi.RedirectStandardError = $true
  $psi.StandardOutputEncoding = $utf8
  $psi.StandardErrorEncoding = $utf8
  if ($ExtraEnv) {
    foreach ($k in $ExtraEnv.Keys) { $psi.EnvironmentVariables[$k] = [string]$ExtraEnv[$k] }
  }
  $proc = New-Object System.Diagnostics.Process
  $proc.StartInfo = $psi
  [void]$proc.Start()
  $outTask = $proc.StandardOutput.ReadToEndAsync()
  $errTask = $proc.StandardError.ReadToEndAsync()
  $proc.WaitForExit()
  $res = [PSCustomObject]@{
    ExitCode = $proc.ExitCode
    StdOut   = $outTask.GetAwaiter().GetResult()
    StdErr   = $errTask.GetAwaiter().GetResult()
  }
  $proc.Dispose()
  return $res
}

function Test-Python310 {
  param([string]$Candidate)
  if (-not $Candidate -or -not (Test-Path -LiteralPath $Candidate -PathType Leaf)) { return $false }
  $args = if ((Split-Path $Candidate -Leaf).ToLowerInvariant() -eq "py.exe") {
    @("-3", "-c", "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)")
  } else {
    @("-c", "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)")
  }
  $res = Invoke-Utf8Process -FilePath $Candidate -ArgumentList $args
  return ($res.ExitCode -eq 0)
}

function Resolve-Python310 {
  param([string]$ExplicitPath)
  if ($ExplicitPath) {
    $resolved = (Resolve-Path -LiteralPath $ExplicitPath).ProviderPath
    if (Test-Python310 -Candidate $resolved) { return $resolved }
    throw "Specified -PythonPath is not a usable Python >= 3.10 executable: $ExplicitPath"
  }
  $candidates = @()
  foreach ($name in @("python", "python3", "py")) {
    foreach ($c in @(Get-Command $name -All -ErrorAction SilentlyContinue)) {
      if ($c.Source -and ($c.Source -notlike "*\Microsoft\WindowsApps\*") -and ($candidates -notcontains $c.Source)) {
        $candidates += $c.Source
      }
    }
  }
  $globs = @()
  if ($env:LOCALAPPDATA) {
    $globs += (Join-Path (Join-Path (Join-Path $env:LOCALAPPDATA "Programs") "Python") "Python*\python.exe")
  }
  if ($env:ProgramFiles) {
    $globs += (Join-Path $env:ProgramFiles "Python*\python.exe")
  }
  foreach ($g in $globs) {
    foreach ($item in @(Get-Item -Path $g -ErrorAction SilentlyContinue | Sort-Object FullName -Descending)) {
      if ($candidates -notcontains $item.FullName) { $candidates += $item.FullName }
    }
  }
  foreach ($cand in $candidates) {
    if (Test-Python310 -Candidate $cand) { return $cand }
  }
  throw "Python >= 3.10 not found (skipping Microsoft Store WindowsApps aliases). Install Python 3.10+ or pass -PythonPath."
}

if (-not (Test-Path -LiteralPath $RepoPath -PathType Container)) {
  throw "Repository path does not exist or is not a directory: $RepoPath"
}
$resolvedRepo = (Resolve-Path -LiteralPath $RepoPath).ProviderPath
$helper = Join-Path $PSScriptRoot "roundtable_helper.py"
if (-not (Test-Path -LiteralPath $helper -PathType Leaf)) {
  throw "Helper script not found: $helper"
}
$pyExe = Resolve-Python310 -ExplicitPath $PythonPath

$pyArgs = @()
if ((Split-Path $pyExe -Leaf).ToLowerInvariant() -eq "py.exe") { $pyArgs += "-3" }
$pyArgs += @($helper, "tabs", "--cwd", $resolvedRepo, "--role", $Role, "--agents")
$pyArgs += @($Agents)
if ($Resume)                    { $pyArgs += "--resume" }
if ($Restart)                   { $pyArgs += "--restart" }
if ($ConfirmRestart)            { $pyArgs += "--confirm-restart" }
if ($AllowDangerousPermissions) { $pyArgs += "--allow-dangerous-permissions" }
if ($DryRun)                    { $pyArgs += "--dry-run" }

$extraEnv = @{
  "PYTHONUTF8"       = "1"
  "PYTHONIOENCODING" = "utf-8"
}
if ($WezTermPath) {
  $extraEnv["WEZTERM_EXECUTABLE"] = (Resolve-Path -LiteralPath $WezTermPath).ProviderPath
}

$result = Invoke-Utf8Process -FilePath $pyExe -ArgumentList $pyArgs -ExtraEnv $extraEnv
if ($result.StdOut) { Write-Output $result.StdOut.TrimEnd("`r", "`n") }
if ($result.StdErr) { [Console]::Error.WriteLine($result.StdErr.TrimEnd("`r", "`n")) }
exit $result.ExitCode

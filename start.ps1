param(
  [string]$PublicUrl = "",
  [ValidateSet("local","internet")][string]$Network = "local",
  [int]$Port = 8000
)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
if ($Network -eq "internet" -and ($PublicUrl -notmatch '^https://')) {
  throw "Internet mode requires -PublicUrl https://your-real-domain."
}
if (!$PublicUrl) {
  $config = Get-NetIPConfiguration | Where-Object { $_.IPv4DefaultGateway -and $_.NetAdapter.Status -eq "Up" } | Select-Object -First 1
  if ($config) { $ip = ($config.IPv4Address | Select-Object -First 1).IPAddress }
  if (!$ip) { $ip = "localhost" }
  $PublicUrl = "http://${ip}:${Port}"
}
if (!(Test-Path ".venv\Scripts\python.exe")) {
  py -3 -m venv .venv
  if ($LASTEXITCODE -ne 0) { throw "Install Python 3.12 or 3.13 first." }
}
$python = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
& $python -m pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) { throw "Dependency installation failed." }
$env:SCANSHARE_PUBLIC_URL = $PublicUrl.TrimEnd("/")
$bind = if ($Network -eq "internet") { "127.0.0.1" } else { "0.0.0.0" }
Write-Host "ScanShare on this laptop: http://localhost:$Port"
Write-Host "QR base / phone address: $PublicUrl"
Write-Host "One server, any number of sender/receiver browsers (within limits)."
& $python -m uvicorn app:app --host $bind --port $Port --workers 1 --no-access-log --ws-max-size 131072

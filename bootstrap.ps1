<#
.SYNOPSIS
  Bootstrap the four Frappe benches inside WSL2 Ubuntu 26.04.

.DESCRIPTION
  Ensures the Ubuntu 26.04 WSL distro exists, installs git, clones this
  repository inside WSL (unless already present), then runs setup.sh.

  The very first Ubuntu launch asks for a UNIX username/password. That step is
  interactive and must be completed once; this script launches the distro for
  you and continues afterwards.

.EXAMPLE
  .\bootstrap.ps1 -RepoUrl https://github.com/you/frappe-multibench.git

.EXAMPLE
  .\bootstrap.ps1 -RepoUrl https://github.com/you/frappe-multibench.git -Tests

.EXAMPLE
  .\bootstrap.ps1 -RepoUrl https://github.com/you/frappe-multibench.git -DryRun
  Print the bash commands that would run, without executing them.
#>
[CmdletBinding()]
param(
  [string]$Distro = "Ubuntu-26.04",
  [string]$RepoUrl = "",
  [string]$RepoDir = "~/frappe-multibench",
  [string]$Root = "",
  [switch]$Tests,
  [switch]$DryRun
)

$ErrorActionPreference = "Stop"

function Fail([string]$Message) {
  Write-Host "ERROR: $Message" -ForegroundColor Red
  exit 1
}

function PsQuote([string]$Value) {
  return "'" + ($Value -replace "'", "'\''") + "'"
}

if (-not (Get-Command wsl.exe -ErrorAction SilentlyContinue)) {
  Fail "wsl.exe not found. Install WSL2 first: wsl --install"
}

$distros = @(wsl.exe --list --quiet 2>$null) -replace "`0", "" |
  ForEach-Object { $_.Trim() } | Where-Object { $_ }

if ($distros -notcontains $Distro) {
  Write-Host "==> Installing WSL distro $Distro" -ForegroundColor Cyan
  wsl.exe --install -d $Distro --no-launch
  if ($LASTEXITCODE -ne 0) {
    Fail "Could not install $Distro. Run 'wsl --install -d $Distro' manually, reboot if asked, then re-run this script."
  }
  Write-Host "==> First launch: create your Linux user, then type 'exit'" -ForegroundColor Yellow
  wsl.exe -d $Distro
  if ($LASTEXITCODE -ne 0) { Fail "First launch of $Distro failed." }
}

$osCheck = wsl.exe -d $Distro -- bash -lc 'grep -m1 ^PRETTY_NAME= /etc/os-release'
$osCheck = ($osCheck -replace "`0", "").Trim()
if ($osCheck -notmatch "26\.04") {
  Write-Host "WARNING: $Distro reports '$osCheck'; this installer targets Ubuntu 26.04." -ForegroundColor Yellow
}

$argRoot = ""
if ($Root) { $argRoot = " --root $(PsQuote $Root)" }
$argTests = ""
if ($Tests) { $argTests = " --tests" }

$template = @'
set -euo pipefail
REPO_DIR=__REPO_DIR__
REPO_URL=__REPO_URL__

case "$REPO_DIR" in
  "~") REPO_DIR="$HOME" ;;
  "~/"*) REPO_DIR="$HOME/${REPO_DIR:2}" ;;
esac

as_root() { if [ "$(id -u)" -eq 0 ]; then "$@"; else sudo "$@"; fi; }

if ! command -v git >/dev/null 2>&1; then
  echo "==> Installing git"
  as_root apt-get update -qq
  as_root apt-get install -y git
fi

if [ -d "$REPO_DIR/.git" ]; then
  echo "==> Using existing checkout: $REPO_DIR"
elif [ -n "$REPO_URL" ]; then
  echo "==> Cloning $REPO_URL"
  git clone "$REPO_URL" "$REPO_DIR"
else
  echo "ERROR: $REPO_DIR does not exist and -RepoUrl was not provided." >&2
  exit 2
fi

cd "$REPO_DIR"
if [ "$(id -u)" -ne 0 ]; then
  echo "==> sudo is needed for the two root stages"
  sudo -v
fi
./setup.sh__ARG_ROOT____ARG_TESTS__
'@

$script = $template.Replace("__REPO_DIR__", (PsQuote $RepoDir))
$script = $script.Replace("__REPO_URL__", (PsQuote $RepoUrl))
$script = $script.Replace("__ARG_ROOT__", $argRoot)
$script = $script.Replace("__ARG_TESTS__", $argTests)

if ($DryRun) {
  Write-Output $script
  exit 0
}

# Pass the script as base64 so PowerShell/WSL quoting cannot corrupt it.
$b64 = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($script))
Write-Host "==> Running setup.sh in $Distro" -ForegroundColor Cyan
wsl.exe -d $Distro -- bash -lc "echo $b64 | base64 -d | bash -s"
exit $LASTEXITCODE

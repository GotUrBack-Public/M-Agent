<#
  M-Agent installer for Windows 11 (PowerShell).

    .\install.ps1                 set up the Python app (venv + deps) and MForce
    .\install.ps1 -SetupWsl       also check/enable WSL (needed to run the Linux toolkit)
    .\install.ps1 -Ollama         also install Ollama via winget if missing
    .\install.ps1 -Model NAME     pull an Ollama model after install
    .\install.ps1 -Yes            assume "yes" to prompts

  The security toolkit itself is installed from the dashboard
  (Skills & Tools -> Toolkit); on Windows those installs run inside WSL.
  Authorized security testing only.
#>
param(
  [switch]$SetupWsl,
  [switch]$Ollama,
  [string]$Model = "",
  [switch]$Yes
)
$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot

function Say($m){ Write-Host "==> $m" -ForegroundColor Cyan }
function Ok($m){ Write-Host "  * $m" -ForegroundColor Green }
function Warn($m){ Write-Host "  ! $m" -ForegroundColor Yellow }
function Ask($m){ if($Yes){return $true}; $a=Read-Host "$m [y/N]"; return ($a -match '^[Yy]') }
function IsAdmin(){
  $id=[Security.Principal.WindowsIdentity]::GetCurrent()
  (New-Object Security.Principal.WindowsPrincipal($id)).IsInRole([Security.Principal.WindowsBuiltinRole]::Administrator)
}

# --- python -----------------------------------------------------------
$py = $null
foreach($c in @("python","py")){ if(Get-Command $c -ErrorAction SilentlyContinue){ $py=$c; break } }
if(-not $py){
  Warn "Python not found."
  if(Ask "Install Python 3 via winget now?"){ winget install -e --id Python.Python.3.12 ; $py="python" }
  else { Write-Host "Install Python 3 from https://python.org and re-run."; exit 1 }
}
Say "Using Python ($py)"

Say "Creating virtual environment (.venv)"
& $py -m venv .venv
$activate = Join-Path $PSScriptRoot ".venv\Scripts\Activate.ps1"
. $activate
python -m pip install --quiet --upgrade pip
Say "Installing Python dependencies"
python -m pip install --quiet -r requirements.txt
Ok "dependencies installed"

New-Item -ItemType Directory -Force -Path data,skills | Out-Null
Ok "runtime directories ready"

# --- mforce -----------------------------------------------------------
Say "Checking the bundled MForce engine"
Push-Location tools\mforce
try { $v = python -m src.mforce version 2>$null; Ok "MForce $v" }
catch { Warn "MForce did not run under native Windows Python; it runs best inside WSL." }
Pop-Location

# --- WSL (needed for the Linux toolkit: nmap, metasploit, ...) --------
Say "Checking WSL (required to run the security toolkit on Windows)"
$wsl = Get-Command wsl -ErrorAction SilentlyContinue
$hasDistro = $false
if($wsl){ try { $d = (wsl -l -q) -join "`n"; if($d.Trim()){ $hasDistro=$true } } catch {} }
if($wsl -and $hasDistro){
  Ok "WSL is available with a distro."
} else {
  Warn "WSL is not fully set up."
  if($SetupWsl -or (Ask "Install/enable WSL now (installs Ubuntu; a reboot may be required)?")){
    if(IsAdmin){
      Say "Running: wsl --install"
      try { wsl --install ; Ok "WSL install triggered. Reboot, then re-run this script to finish." }
      catch { Warn "wsl --install failed: $($_.Exception.Message)"; Warn "Open an elevated PowerShell and run: wsl --install" }
    } else {
      Warn "Administrator rights are required to install WSL."
      Warn "Right-click PowerShell -> Run as administrator, then run: wsl --install"
    }
  } else {
    Warn "Skipping WSL. The toolkit (nmap, metasploit, ...) needs WSL on Windows; M-Agent's dashboard, LLM and findings still work without it."
  }
}

# --- ollama -----------------------------------------------------------
if(Get-Command ollama -ErrorAction SilentlyContinue){
  Ok "Ollama found."
} elseif($Ollama -or (Ask "Ollama not found. Install it via winget?")){
  winget install -e --id Ollama.Ollama
} else {
  Warn "Skipping Ollama. Install from https://ollama.com and set the URL in Settings."
}
if($Model -and (Get-Command ollama -ErrorAction SilentlyContinue)){
  Say "Pulling model $Model"; ollama pull $Model
}

Write-Host ""
Say "M-Agent is ready."
Write-Host "  Start it with:"
Write-Host "      .\.venv\Scripts\Activate.ps1"
Write-Host "      python -m m_agent"
Write-Host "  Then open http://127.0.0.1:8077/ (it opens automatically)."
Write-Host "  Install the toolkit from the dashboard (Skills & Tools -> Toolkit); installs run in WSL."
Write-Host "  Authorized security testing only."

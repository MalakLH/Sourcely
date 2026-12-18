$ErrorActionPreference = "Stop"

$RepoRoot = $PSScriptRoot
$Distro = "Ubuntu"
$Namespace = "sourcely"
$Model = "qwen3:4b"

$StateDir = Join-Path $env:LOCALAPPDATA "Sourcely"
$OllamaStateFile = Join-Path $StateDir "ollama-process.json"

# Require administrator privileges for Windows port forwarding
$Identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$Principal = New-Object Security.Principal.WindowsPrincipal($Identity)

if (-not $Principal.IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator
)) {
    throw "Run this script from PowerShell as Administrator."
}

function Invoke-Wsl {
    param([string[]]$Arguments)

    & wsl.exe -d $Distro -u root --cd "$RepoRoot" -- @Arguments

    if ($LASTEXITCODE -ne 0) {
        throw "WSL command failed: $($Arguments -join ' ')"
    }
}

function Get-OllamaStatus {
    try {
        return Invoke-RestMethod `
            -Uri "http://${WindowsHostIP}:11434/api/tags" `
            -TimeoutSec 3
    } catch {
        return $null
    }
}

Write-Host ""
Write-Host "Starting Sourcely" -ForegroundColor Cyan
Write-Host "=================" -ForegroundColor Cyan

# ============================================================
# 1. Keep Ubuntu running and start Kubernetes
# ============================================================

Write-Host "[1/6] Starting WSL and K3s..." `
    -ForegroundColor Yellow

# Reuse an existing persistent WSL session when possible
$KeeperPattern = "(?i)(?:^|\s)-d\s+$Distro\s+--\s+sleep\s+infinity\s*$"

$ExistingKeeper = Get-CimInstance Win32_Process `
    -Filter "Name = 'wsl.exe'" |
    Where-Object {
        $_.CommandLine -match $KeeperPattern
    }

$WslKeeper = $null

if (-not $ExistingKeeper) {

    $WslKeeper = Start-Process `
        -FilePath "wsl.exe" `
        -ArgumentList @(
            "-d", $Distro, "--", "sleep", "infinity"
        ) `
        -WindowStyle Hidden `
        -PassThru

    Write-Host "Persistent WSL session started."

} else {
    Write-Host "Persistent WSL session already running."
}

Invoke-Wsl -Arguments @(
    "systemctl", "start", "k3s"
)

if ($WslKeeper -and $WslKeeper.HasExited) {
    throw "Persistent WSL session exited unexpectedly."
}

Invoke-Wsl -Arguments @(
    "k3s", "kubectl", "wait",
    "--for=condition=Ready",
    "nodes", "--all",
    "--timeout=180s"
)

# Wait for the local container registry
Write-Host "Waiting for private registry..." `
    -ForegroundColor Yellow

$RegistryReady = $false

for ($i = 0; $i -lt 60; $i++) {

    wsl.exe -d $Distro -- curl `
        --fail `
        --silent `
        --max-time 5 `
        --output /dev/null `
        http://localhost:32000/v2/

    if ($LASTEXITCODE -eq 0) {
        $RegistryReady = $true
        break
    }

    Start-Sleep -Seconds 5
}

if (-not $RegistryReady) {
    throw "Private registry did not become available."
}

Write-Host "Private registry ready." -ForegroundColor Green

# ============================================================
# 2. Discover Windows and WSL network addresses
# ============================================================

Write-Host "[2/6] Discovering network addresses..." `
    -ForegroundColor Yellow

$route = (
    wsl.exe -d $Distro -- ip route show default
) -join "`n"

if ($route -match "default via (\d+\.\d+\.\d+\.\d+)") {
    $WindowsHostIP = $Matches[1]
} else {
    throw "Unable to discover Windows host IP."
}

$addresses = (
    wsl.exe -d $Distro -- ip -4 -o addr show dev eth0
) -join "`n"

if ($addresses -match "inet (\d+\.\d+\.\d+\.\d+)/") {
    $WslIP = $Matches[1]
} else {
    throw "Unable to discover WSL IP."
}

Write-Host "Windows host IP: $WindowsHostIP"
Write-Host "WSL IP:          $WslIP"

# ============================================================
# 3. Start or reuse Ollama
# ============================================================

Write-Host "[3/6] Checking Ollama..." `
    -ForegroundColor Yellow

$OllamaStatus = Get-OllamaStatus

if (-not $OllamaStatus) {

    $Listener = Get-NetTCPConnection `
        -LocalPort 11434 `
        -State Listen `
        -ErrorAction SilentlyContinue

    if ($Listener) {
        throw "Port 11434 is occupied. Quit the existing Ollama application and retry."
    }

    $OllamaScript = Join-Path $RepoRoot `
        "infrastructure\kubernetes\ollama\start-ollama.ps1"

    $OllamaProcess = & $OllamaScript -Background

    New-Item `
        -ItemType Directory `
        -Path $StateDir `
        -Force | Out-Null

    # Record the process for stop.ps1
    @{
        pid = $OllamaProcess.Id
        startTime = $OllamaProcess.StartTime.ToUniversalTime().ToString("o")
    } | ConvertTo-Json | Set-Content $OllamaStateFile

    for ($i = 0; $i -lt 30; $i++) {

        $OllamaStatus = Get-OllamaStatus

        if ($OllamaStatus) {
            break
        }

        Start-Sleep -Seconds 2
    }

} else {
    Write-Host "Ollama is already reachable."
}

if (-not $OllamaStatus) {
    throw "Ollama did not become available."
}

if ($Model -notin @($OllamaStatus.models.name)) {
    throw "Required Ollama model is missing: $Model"
}

Write-Host "Ollama is ready." -ForegroundColor Green

# ============================================================
# 4. Configure Kubernetes Ollama endpoint
# ============================================================

Write-Host "[4/6] Configuring Ollama endpoint..." `
    -ForegroundColor Yellow

Invoke-Wsl -Arguments @(
    "bash",
    "infrastructure/kubernetes/ollama/configure-endpoint.sh"
)

# ============================================================
# 5. Configure Windows port forwarding
# ============================================================

Write-Host "[5/6] Configuring Windows networking..." `
    -ForegroundColor Yellow

$Rules = netsh interface portproxy show v4tov4

if ($LASTEXITCODE -ne 0) {
    throw "Unable to inspect Windows port forwarding."
}

if ($Rules -match "^\s*127\.0\.0\.1\s+80\s+") {
    $Action = "set"
} else {
    $Action = "add"
}

netsh interface portproxy $Action v4tov4 `
    listenaddress=127.0.0.1 `
    listenport=80 `
    connectaddress=$WslIP `
    connectport=80

if ($LASTEXITCODE -ne 0) {
    throw "Windows port forwarding configuration failed."
}

# ============================================================
# 6. Wait for application deployments
# ============================================================

Write-Host "[6/6] Waiting for Sourcely services..." `
    -ForegroundColor Yellow

$Deployments = @(
    "sandbox-service",
    "searxng",
    "webguide-service",
    "docs-service",
    "scanner-service",
    "agent-service",
    "ui-service"
)

foreach ($Deployment in $Deployments) {

    Invoke-Wsl -Arguments @(
        "k3s", "kubectl", "rollout", "status",
        "deployment/$Deployment",
        "-n", $Namespace,
        "--timeout=900s"
    )
}

# Display GitOps status
Invoke-Wsl -Arguments @(
    "k3s", "kubectl", "get",
    "application", "sourcely",
    "-n", "argocd"
)

# Verify UI accessibility through Traefik
curl.exe --fail --silent --show-error `
    --max-time 15 `
    --noproxy "*" `
    -H "Host: sourcely.localhost" `
    "http://127.0.0.1/_stcore/health"

if ($LASTEXITCODE -ne 0) {
    throw "Sourcely UI health check failed."
}

Write-Host ""
Write-Host "============================" -ForegroundColor Green
Write-Host "Sourcely is ready!" -ForegroundColor Green
Write-Host "http://sourcely.localhost" -ForegroundColor Cyan
Write-Host "============================" -ForegroundColor Green

Start-Process "http://sourcely.localhost"
$ErrorActionPreference = "Stop"

$RepoRoot = $PSScriptRoot
$Distro = "Ubuntu"

$K3sVersion = "v1.37.2+k3s1"
$HelmVersion = "v3.22.2"
$ArgoVersion = "v3.6.7"

$K8sDir = "infrastructure/kubernetes"
$RegistryConfig = "$K8sDir/registry/registries.yaml"
$RegistryDestination = "/etc/rancher/k3s/registries.yaml"

# Require administrator privileges
$Identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$Principal = New-Object Security.Principal.WindowsPrincipal($Identity)

if (-not $Principal.IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator
)) {
    throw "Run setup.ps1 from PowerShell as Administrator."
}

function Invoke-Wsl {
    param([string[]]$Arguments)

    & wsl.exe -d $Distro -u root --cd "$RepoRoot" -- @Arguments

    if ($LASTEXITCODE -ne 0) {
        throw "WSL command failed: $($Arguments -join ' ')"
    }
}

function Invoke-Docker {
    param([string[]]$Arguments)

    & docker.exe @Arguments

    if ($LASTEXITCODE -ne 0) {
        throw "Docker command failed: $($Arguments -join ' ')"
    }
}

function Test-RegistryImage {
    param(
        [string]$Repository,
        [string]$Tag
    )

    $URL = "http://localhost:32000/v2/$Repository/manifests/$Tag"

    $Accept = "Accept: application/vnd.oci.image.index.v1+json,application/vnd.oci.image.manifest.v1+json,application/vnd.docker.distribution.manifest.list.v2+json,application/vnd.docker.distribution.manifest.v2+json"

    $Status = (
        Invoke-Wsl -Arguments @(
            "curl", "--silent", "--show-error",
            "--max-time", "15",
            "--head",
            "--header", $Accept,
            "--output", "/dev/null",
            "--write-out", "%{http_code}",
            $URL
        )
    ) -join ""

    switch ($Status.Trim()) {
        "200" { return $true }
        "404" { return $false }
        default {
            throw "Registry returned HTTP $Status for $Repository`:$Tag"
        }
    }
}

Write-Host ""
Write-Host "Sourcely Infrastructure Setup" -ForegroundColor Cyan
Write-Host "=============================" -ForegroundColor Cyan

# ============================================================
# 1. Check prerequisites
# ============================================================

Write-Host "[1/8] Checking prerequisites..." `
    -ForegroundColor Yellow

if (-not (Get-Command wsl.exe -ErrorAction SilentlyContinue)) {
    throw "WSL2 must be installed."
}

if (-not (Get-Command ollama.exe -ErrorAction SilentlyContinue)) {
    throw "Ollama must be installed on Windows."
}

$Distros = @(
    wsl.exe --list --quiet |
        ForEach-Object {
            ($_ -replace "`0", "").Trim()
        }
)

if ($Distros -notcontains $Distro) {
    throw "Ubuntu WSL distribution is missing."
}

# Keep WSL active during setup
$KeeperPattern = "(?i)(?:^|\s)-d\s+$Distro\s+--\s+sleep\s+infinity\s*$"

$ExistingKeeper = Get-CimInstance Win32_Process `
    -Filter "Name = 'wsl.exe'" |
    Where-Object {
        $_.CommandLine -match $KeeperPattern
    }

if (-not $ExistingKeeper) {
    Start-Process `
        -FilePath "wsl.exe" `
        -ArgumentList @(
            "-d", $Distro, "--", "sleep", "infinity"
        ) `
        -WindowStyle Hidden
}

# Verify Linux uses systemd
$InitProcess = (
    Invoke-Wsl -Arguments @("ps", "-p", "1", "-o", "comm=")
) -join ""

if ($InitProcess.Trim() -ne "systemd") {
    throw "Systemd must be enabled in Ubuntu WSL."
}

# Check Linux utilities
foreach ($Utility in @("curl", "openssl", "sudo")) {

    wsl.exe -d $Distro -u root -- which $Utility

    if ($LASTEXITCODE -ne 0) {
        throw "Required Ubuntu utility is missing: $Utility"
    }
}

# ============================================================
# 2. Configure registry and install K3s
# ============================================================

Write-Host "[2/8] Configuring K3s..." `
    -ForegroundColor Yellow

wsl.exe -d $Distro -u root -- which k3s
$K3sInstalled = ($LASTEXITCODE -eq 0)

wsl.exe -d $Distro -u root -- test -f $RegistryDestination
$RegistryConfigExists = ($LASTEXITCODE -eq 0)

if (-not $RegistryConfigExists) {

    if ($K3sInstalled) {
        throw "K3s already exists but registry configuration is missing. Configure the registry before restarting this existing cluster."
    }

    Invoke-Wsl -Arguments @(
        "install", "-D", "-m", "0644",
        $RegistryConfig,
        $RegistryDestination
    )

    Write-Host "K3s registry configuration installed."

} else {

    $ExistingConfig = (
        Invoke-Wsl -Arguments @("cat", $RegistryDestination)
    ) -join "`n"

    $ExpectedConfig = (
        Get-Content (Join-Path $RepoRoot $RegistryConfig)
    ) -join "`n"

    if ($ExistingConfig.Trim() -cne $ExpectedConfig.Trim()) {
        throw "Existing registry configuration differs. Review it manually instead of overwriting it."
    }

    Write-Host "Existing registry configuration preserved."
}

if (-not $K3sInstalled) {

    Invoke-Wsl -Arguments @(
        "curl", "-fsSL",
        "-o", "/tmp/sourcely-install-k3s.sh",
        "https://get.k3s.io"
    )

    Invoke-Wsl -Arguments @(
        "env",
        "INSTALL_K3S_VERSION=$K3sVersion",
        "sh", "/tmp/sourcely-install-k3s.sh"
    )

} else {
    Write-Host "K3s already installed. Skipping installation."
}

Invoke-Wsl -Arguments @(
    "systemctl", "start", "k3s"
)

Invoke-Wsl -Arguments @(
    "k3s", "kubectl", "wait",
    "--for=condition=Ready",
    "nodes", "--all",
    "--timeout=180s"
)

# ============================================================
# 3. Install Helm
# ============================================================

Write-Host "[3/8] Checking Helm..." `
    -ForegroundColor Yellow

wsl.exe -d $Distro -u root -- which helm

if ($LASTEXITCODE -ne 0) {

    Invoke-Wsl -Arguments @(
        "curl", "-fsSL",
        "-o", "/tmp/sourcely-install-helm.sh",
        "https://raw.githubusercontent.com/helm/helm/$HelmVersion/scripts/get-helm-3"
    )

    Invoke-Wsl -Arguments @(
        "env",
        "DESIRED_VERSION=$HelmVersion",
        "bash", "/tmp/sourcely-install-helm.sh"
    )

} else {
    Write-Host "Helm already installed. Skipping installation."
}

Invoke-Wsl -Arguments @(
    "helm", "version", "--short"
)

# ============================================================
# 4. Create namespaces and deploy registry
# ============================================================

Write-Host "[4/8] Deploying private registry..." `
    -ForegroundColor Yellow

Invoke-Wsl -Arguments @(
    "k3s", "kubectl", "apply",
    "-f", "$K8sDir/namespaces/"
)

Invoke-Wsl -Arguments @(
    "k3s", "kubectl", "apply",
    "-f", "$K8sDir/registry/registry.yaml"
)

Invoke-Wsl -Arguments @(
    "k3s", "kubectl", "rollout", "status",
    "deployment/registry",
    "-n", "infra",
    "--timeout=600s"
)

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

Write-Host "Registry ready." -ForegroundColor Green

# ============================================================
# 5. Build and push only missing application images
# ============================================================

Write-Host "[5/8] Checking application images..." `
    -ForegroundColor Yellow

$Images = @(
    @{
        Repository = "sourcely-agent"
        Tag = "dev"
        Context = "services/agent_services"
        Dockerfile = "Dockerfile"
    },
    @{
        Repository = "sourcely-sandbox"
        Tag = "dev"
        Context = "services/sandbox_service"
        Dockerfile = "dockerfile"
    },
    @{
        Repository = "sourcely-docs"
        Tag = "dev"
        Context = "services/docs_service"
        Dockerfile = "Dockerfile"
    },
    @{
        Repository = "sourcely-webguide"
        Tag = "dev"
        Context = "services/webguide_service"
        Dockerfile = "Dockerfile"
    },
    @{
        Repository = "sourcely-scanner"
        Tag = "dev"
        Context = "services/scanner_service"
        Dockerfile = "Dockerfile"
    },
    @{
        Repository = "sourcely-ui"
        Tag = "dev-sandbox-auth"
        Context = "services/ui_service"
        Dockerfile = "Dockerfile"
    }
)

$MissingImages = @()

foreach ($Image in $Images) {

    if (Test-RegistryImage `
        -Repository $Image.Repository `
        -Tag $Image.Tag) {

        Write-Host "$($Image.Repository):$($Image.Tag) already exists."

    } else {
        $MissingImages += $Image
    }
}

if ($MissingImages.Count -gt 0) {

    Write-Host "Missing images: $($MissingImages.Count)"

    if (-not (Get-Command docker.exe -ErrorAction SilentlyContinue)) {
        throw "Docker Desktop is required to build missing images."
    }

    $DockerOS = docker.exe info --format '{{.OSType}}'

    if ($LASTEXITCODE -ne 0) {
        throw "Start Docker Desktop and run setup.ps1 again."
    }

    if ($DockerOS -ne "linux") {
        throw "Docker Desktop must use Linux containers."
    }

    # Discover the WSL registry address
    $Addresses = (
        wsl.exe -d $Distro -- ip -4 -o addr show dev eth0
    ) -join "`n"

    if ($Addresses -notmatch "inet (\d+\.\d+\.\d+\.\d+)/") {
        throw "Unable to discover WSL IP."
    }

    $Registry = "$($Matches[1]):32000"

    foreach ($Image in $MissingImages) {

        $ImageReference = "$Registry/$($Image.Repository):$($Image.Tag)"

        $Context = Join-Path $RepoRoot $Image.Context

        $Dockerfile = Join-Path $Context $Image.Dockerfile

        if (-not (Test-Path $Dockerfile)) {
            throw "Dockerfile missing: $Dockerfile"
        }

        Write-Host "Building $ImageReference..."

        Invoke-Docker -Arguments @(
            "build",
            "-t", $ImageReference,
            "-f", $Dockerfile,
            $Context
        )

        Write-Host "Pushing $ImageReference..."

        Invoke-Docker -Arguments @(
            "push", $ImageReference
        )

        if (-not (Test-RegistryImage `
            -Repository $Image.Repository `
            -Tag $Image.Tag)) {
            throw "Image verification failed: $ImageReference"
        }
    }

} else {
    Write-Host "All six images already exist." `
        -ForegroundColor Green

    Write-Host "Docker builds skipped."
}

# ============================================================
# 6. Apply configuration and sandbox security policies
# ============================================================

Write-Host "[6/8] Configuring application infrastructure..." `
    -ForegroundColor Yellow

Invoke-Wsl -Arguments @(
    "k3s", "kubectl", "apply",
    "-f", "$K8sDir/config/"
)

Invoke-Wsl -Arguments @(
    "bash", "$K8sDir/secrets/create-secrets.sh"
)

Invoke-Wsl -Arguments @(
    "k3s", "kubectl", "apply",
    "-f", "$K8sDir/sandbox/network-policy.yaml",
    "-f", "$K8sDir/sandbox/resource-quota.yaml",
    "-f", "$K8sDir/sandbox/rbac.yaml"
)

Invoke-Wsl -Arguments @(
    "k3s", "kubectl", "apply",
    "-f", "$K8sDir/ollama/service.yaml"
)

# ============================================================
# 7. Install Argo CD Core
# ============================================================

Write-Host "[7/8] Checking Argo CD..." `
    -ForegroundColor Yellow

$ArgoNamespace = Invoke-Wsl -Arguments @(
    "k3s", "kubectl", "get",
    "namespace", "argocd",
    "--ignore-not-found",
    "-o", "name"
)

if (-not $ArgoNamespace) {

    Invoke-Wsl -Arguments @(
        "k3s", "kubectl", "create",
        "namespace", "argocd"
    )
}

$ArgoInstalled = Invoke-Wsl -Arguments @(
    "k3s", "kubectl", "get",
    "deployment", "argocd-repo-server",
    "-n", "argocd",
    "--ignore-not-found",
    "-o", "name"
)

if (-not $ArgoInstalled) {

    $ArgoURL = "https://raw.githubusercontent.com/argoproj/argo-cd/$ArgoVersion/manifests/core-install.yaml"

    Invoke-Wsl -Arguments @(
        "curl", "-fsSL",
        "-o", "/tmp/sourcely-argocd-core.yaml",
        $ArgoURL
    )

    Invoke-Wsl -Arguments @(
        "k3s", "kubectl", "apply",
        "--server-side",
        "-n", "argocd",
        "-f", "/tmp/sourcely-argocd-core.yaml"
    )

} else {
    Write-Host "Argo CD already installed. Skipping installation."
}

Invoke-Wsl -Arguments @(
    "k3s", "kubectl", "wait",
    "--for=condition=Established",
    "crd/applications.argoproj.io",
    "crd/appprojects.argoproj.io",
    "--timeout=120s"
)

foreach ($Resource in @(
    "deployment/argocd-redis",
    "deployment/argocd-repo-server",
    "deployment/argocd-applicationset-controller",
    "statefulset/argocd-application-controller"
)) {

    Invoke-Wsl -Arguments @(
        "k3s", "kubectl", "rollout", "status",
        $Resource,
        "-n", "argocd",
        "--timeout=600s"
    )
}

# ============================================================
# 8. Register Sourcely with Argo CD
# ============================================================

Write-Host "[8/8] Configuring GitOps deployment..." `
    -ForegroundColor Yellow

Invoke-Wsl -Arguments @(
    "helm", "lint",
    "$K8sDir/charts/sourcely",
    "--with-subcharts"
)

Invoke-Wsl -Arguments @(
    "k3s", "kubectl", "apply",
    "-f", "$K8sDir/argocd/project.yaml"
)

Invoke-Wsl -Arguments @(
    "k3s", "kubectl", "apply",
    "-f", "$K8sDir/argocd/application.yaml"
)

# Wait for GitOps synchronization
Invoke-Wsl -Arguments @(
    "k3s", "kubectl", "wait",
    "application/sourcely",
    "-n", "argocd",
    "--for=jsonpath={.status.sync.status}=Synced",
    "--timeout=900s"
)

Invoke-Wsl -Arguments @(
    "k3s", "kubectl", "get",
    "application", "sourcely",
    "-n", "argocd"
)

Write-Host ""
Write-Host "====================================" -ForegroundColor Green
Write-Host "Sourcely infrastructure setup complete" -ForegroundColor Green
Write-Host "====================================" -ForegroundColor Green

Write-Host ""
Write-Host "Ensure Ollama model qwen3:4b is installed."
Write-Host "Quit Docker Desktop if it is no longer needed."
Write-Host "Run .\start.ps1 to start the application."
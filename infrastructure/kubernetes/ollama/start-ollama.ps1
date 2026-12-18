param(
    [ValidateRange(1024, 32768)]
    [int]$ContextLength = 2048,

    [string]$KeepAlive = "1m",

    [switch]$Background
)

$ErrorActionPreference = "Stop"

# Discover the Windows host address from WSL
$route = wsl -d Ubuntu -- ip route show default

if ($route -match "default via (\d+\.\d+\.\d+\.\d+)") {
    $WindowsHostIP = $Matches[1]
} else {
    throw "Unable to discover the Windows host IP."
}

# Network configuration
$env:OLLAMA_HOST = "${WindowsHostIP}:11434"

# Low-memory configuration
$env:OLLAMA_CONTEXT_LENGTH = "$ContextLength"
$env:OLLAMA_NUM_PARALLEL = "1"
$env:OLLAMA_MAX_LOADED_MODELS = "1"
$env:OLLAMA_KEEP_ALIVE = $KeepAlive

Write-Host ""
Write-Host "Sourcely Ollama Runtime" -ForegroundColor Cyan
Write-Host "======================="
Write-Host "Listening address: $env:OLLAMA_HOST"
Write-Host "Context length:    $env:OLLAMA_CONTEXT_LENGTH"
Write-Host "Parallel requests: $env:OLLAMA_NUM_PARALLEL"
Write-Host "Loaded models:     $env:OLLAMA_MAX_LOADED_MODELS"
Write-Host "Keep alive:        $env:OLLAMA_KEEP_ALIVE"
Write-Host ""

if ($Background) {
    Start-Process `
        -FilePath "ollama.exe" `
        -ArgumentList "serve" `
        -PassThru
} else {
    ollama serve
}
$ErrorActionPreference = "Stop"

$route = wsl -d Ubuntu -- ip route show default

if ($route -match "default via (\d+\.\d+\.\d+\.\d+)") {
    $WindowsHostIP = $Matches[1]
} else {
    throw "Unable to discover the Windows host IP."
}

$env:OLLAMA_HOST = "${WindowsHostIP}:11434"

Write-Host "Starting Ollama on $env:OLLAMA_HOST"

ollama serve
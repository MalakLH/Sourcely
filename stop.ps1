param(
    [switch]$TerminateWsl
)

$ErrorActionPreference = "Stop"

$Distro = "Ubuntu"

$StateDir = Join-Path $env:LOCALAPPDATA "Sourcely"
$OllamaStateFile = Join-Path $StateDir "ollama-process.json"

Write-Host ""
Write-Host "Stopping Sourcely" -ForegroundColor Cyan
Write-Host "=================" -ForegroundColor Cyan

# 1. Check whether Ubuntu is running
$RunningDistros = @(
    wsl.exe --list --running --quiet |
        ForEach-Object {
            ($_ -replace "`0", "").Trim()
        }
)

if ($LASTEXITCODE -ne 0) {
    throw "Unable to determine WSL status."
}

if ($RunningDistros -contains $Distro) {

    Write-Host "[1/4] Checking sandbox executions..." `
        -ForegroundColor Yellow

    wsl.exe -d $Distro -u root -- `
        systemctl is-active --quiet k3s

    if ($LASTEXITCODE -eq 0) {

        $JobsJson = wsl.exe -d $Distro -u root -- `
            k3s kubectl get jobs -n sandbox -o json

        if ($LASTEXITCODE -ne 0) {
            throw "Unable to verify sandbox execution status."
        }

        $Jobs = ($JobsJson -join "`n") | ConvertFrom-Json

        $UnfinishedJobs = @(
            $Jobs.items | Where-Object {
                -not (
                    $_.status.conditions | Where-Object {
                        $_.status -eq "True" -and
                        $_.type -in @("Complete", "Failed")
                    }
                )
            }
        )

        if ($UnfinishedJobs.Count -gt 0) {
            throw "Unfinished sandbox Jobs exist. Wait for execution to finish."
        }

        Write-Host "No unfinished sandbox Jobs."
    }

    # 2. Stop Kubernetes and its containers
    Write-Host "[2/4] Stopping K3s..." -ForegroundColor Yellow

    wsl.exe -d $Distro -u root -- systemctl stop k3s

    if ($LASTEXITCODE -ne 0) {
        throw "Failed to stop K3s."
    }

    wsl.exe -d $Distro -u root -- `
        /usr/local/bin/k3s-killall.sh

    if ($LASTEXITCODE -ne 0) {
        throw "Failed to stop K3s containers."
    }

    wsl.exe -d $Distro -u root -- sync

    if ($LASTEXITCODE -ne 0) {
        throw "Failed to flush filesystem writes."
    }

    Write-Host "K3s stopped." -ForegroundColor Green

} else {
    Write-Host "Ubuntu is already stopped."
}

# 3. Stop only the Ollama process managed by Sourcely
Write-Host "[3/4] Stopping managed Ollama..." `
    -ForegroundColor Yellow

if (Test-Path $OllamaStateFile) {

    $State = Get-Content $OllamaStateFile -Raw |
        ConvertFrom-Json

    $OllamaProcess = Get-Process `
        -Id ([int]$State.pid) `
        -ErrorAction SilentlyContinue

    if ($OllamaProcess) {

        $RecordedStart = (
            [datetime]$State.startTime
        ).ToUniversalTime()

        $ActualStart = $OllamaProcess.StartTime.ToUniversalTime()

        if (
            $OllamaProcess.ProcessName -eq "ollama" -and
            $ActualStart -eq $RecordedStart
        ) {

            # Unload the model before stopping the server
            $Listener = Get-NetTCPConnection `
                -OwningProcess $OllamaProcess.Id `
                -LocalPort 11434 `
                -State Listen `
                -ErrorAction SilentlyContinue |
                Where-Object {
                    $_.LocalAddress -match "^\d+\.\d+\.\d+\.\d+$"
                } |
                Select-Object -First 1

            if ($Listener) {
                $PreviousHost = $env:OLLAMA_HOST

                try {
                    $env:OLLAMA_HOST = "$($Listener.LocalAddress):11434"

                    ollama stop qwen3:4b

                    if ($LASTEXITCODE -ne 0) {
                        Write-Warning "Model could not be unloaded explicitly."
                    }
                } finally {
                    $env:OLLAMA_HOST = $PreviousHost
                }
            }

            Stop-Process -InputObject $OllamaProcess

            $OllamaProcess.WaitForExit(15000) | Out-Null

            if (-not $OllamaProcess.HasExited) {
                throw "Managed Ollama process did not exit."
            }

            Write-Host "Managed Ollama stopped." `
                -ForegroundColor Green

        } else {
            Write-Warning "Process identity mismatch. Leaving process untouched."
        }

    } else {
        Write-Host "Managed Ollama is already stopped."
    }

    Remove-Item $OllamaStateFile

} else {
    Write-Host "No Sourcely-managed Ollama process found."
    Write-Host "Leaving external Ollama instances untouched."
}

# 4. Optionally terminate Ubuntu
Write-Host "[4/4] Checking WSL shutdown option..." `
    -ForegroundColor Yellow

if ($TerminateWsl -and ($RunningDistros -contains $Distro)) {

    wsl.exe --terminate $Distro

    if ($LASTEXITCODE -ne 0) {
        throw "Failed to terminate Ubuntu."
    }

    Write-Host "Ubuntu stopped." -ForegroundColor Green

} else {
    Write-Host "WSL left running."
}

Write-Host ""
Write-Host "============================" -ForegroundColor Green
Write-Host "Sourcely stopped successfully" -ForegroundColor Green
Write-Host "Persistent storage preserved." -ForegroundColor Green
Write-Host "============================" -ForegroundColor Green
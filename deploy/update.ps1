<#
.SYNOPSIS
    Pull-based deploy for DEEPSPACE9. Register in Task Scheduler to run every 10
    minutes (see docs/runbooks/production.md for the exact command).

.DESCRIPTION
    Pulls ghcr.io/liljoker919/myhomepour:latest. If its revision differs from what
    was last pulled, restarts the web container, runs migrations, and waits for
    the image's own HEALTHCHECK to report healthy. A failed health check rolls
    back to the previous good revision (pinned by its immutable :<sha> tag) and
    does not re-run migrations, since rolling the code back doesn't roll back the
    schema.
#>

$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)

$Image = "ghcr.io/liljoker919/myhomepour"
$ComposeFile = "docker-compose.prod.yml"
$LogDir = "D:\logs"
$LogFile = Join-Path $LogDir "myhomepour-update.log"
$LastGoodFile = Join-Path $LogDir "myhomepour-last-good-sha.txt"

function Log($Message) {
    New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
    $line = "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') $Message"
    Add-Content -Path $LogFile -Value $line
    Write-Output $line
}

function RevisionOf($ImageRef) {
    docker inspect --format '{{ index .Config.Labels "org.opencontainers.image.revision" }}' $ImageRef 2>$null
}

function WaitForHealthy {
    for ($i = 0; $i -lt 12; $i++) {
        $cid = docker compose -f $ComposeFile ps -q web
        if ($cid) {
            $status = docker inspect --format '{{ .State.Health.Status }}' $cid
            if ($status -eq "healthy") { return $true }
            if ($status -eq "unhealthy") { return $false }
        }
        Start-Sleep -Seconds 5
    }
    return $false
}

try {
    $before = RevisionOf "${Image}:latest"

    Log "Checking for a new image."
    docker compose -f $ComposeFile pull web | Out-Null

    $after = RevisionOf "${Image}:latest"

    if ($before -eq $after) {
        Log "No change ($after)."
        exit 0
    }

    Log "New image: $before -> $after. Updating."
    docker compose -f $ComposeFile up -d
    docker compose -f $ComposeFile exec -T web python manage.py migrate --noinput

    if (WaitForHealthy) {
        Set-Content -Path $LastGoodFile -Value $after
        Log "Update to $after is healthy."
        exit 0
    }

    Log "ERROR: $after failed its health check."
    $lastGood = if (Test-Path $LastGoodFile) { (Get-Content $LastGoodFile -Raw).Trim() } else { $before }

    if (-not $lastGood -or $lastGood -eq $after) {
        Log "ERROR: no earlier good image to roll back to. Needs a manual look: docker compose -f $ComposeFile logs web"
        exit 1
    }

    Log "Rolling back to $lastGood (schema is left as-is; migrations are not reversed)."
    $env:IMAGE_TAG = $lastGood
    docker compose -f $ComposeFile pull web | Out-Null
    docker compose -f $ComposeFile up -d

    if (WaitForHealthy) {
        Log "Rollback to $lastGood is healthy. Check the $after image before the next deploy."
    }
    else {
        Log "ERROR: rollback to $lastGood also failed its health check. Needs a manual look: docker compose -f $ComposeFile logs web"
    }
    exit 1
}
catch {
    Log "ERROR: $($_.Exception.Message)"
    exit 1
}

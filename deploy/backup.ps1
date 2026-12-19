<#
.SYNOPSIS
    Nightly backup for DEEPSPACE9. Register in Task Scheduler to run once a day
    (see docs/runbooks/production.md for the exact command).

.DESCRIPTION
    Dumps Postgres and archives the media volume into a dated folder under
    D:\backups\myhomepour, prunes folders older than 30 days, then copies the new
    folder off-machine with rclone.

    MYHOMEPOUR_BACKUP_REMOTE must be set (e.g. as a Task Scheduler environment
    variable, or inline below) to an rclone remote:path, such as
    "b2:myhomepour-backups". Install and configure rclone (`rclone config`) once,
    for whichever target you pick, before relying on this script -- see
    deploy/restore.md.
#>

$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)

$ComposeFile = "docker-compose.prod.yml"
$BackupRoot = "D:\backups\myhomepour"
$RetentionDays = 30
$LogDir = "D:\logs"
$LogFile = Join-Path $LogDir "myhomepour-backup.log"
$RemoteTarget = $env:MYHOMEPOUR_BACKUP_REMOTE
$MediaVolume = "myhomepour_media"

function Log($Message) {
    New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
    $line = "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') $Message"
    Add-Content -Path $LogFile -Value $line
    Write-Output $line
}

function GzipFile($Path) {
    $inStream = [System.IO.File]::OpenRead($Path)
    $outStream = [System.IO.File]::Create("$Path.gz")
    $gzStream = New-Object System.IO.Compression.GZipStream($outStream, [System.IO.Compression.CompressionMode]::Compress)
    try { $inStream.CopyTo($gzStream) }
    finally { $gzStream.Dispose(); $outStream.Dispose(); $inStream.Dispose() }
    Remove-Item $Path
}

function EnvValue($File, $Key) {
    $line = Select-String -Path $File -Pattern "^$Key=" | Select-Object -First 1
    if ($line) { return ($line.Line -split "=", 2)[1].Trim() }
    return $null
}

try {
    $stamp = Get-Date -Format "yyyy-MM-dd"
    $dayDir = Join-Path $BackupRoot $stamp
    New-Item -ItemType Directory -Force -Path $dayDir | Out-Null

    Log "Starting backup for $stamp."

    $pgUser = EnvValue ".env.prod" "POSTGRES_USER"
    $pgDb = EnvValue ".env.prod" "POSTGRES_DB"
    $sqlFile = Join-Path $dayDir "db.sql"
    docker compose -f $ComposeFile exec -T db pg_dump -U $pgUser -d $pgDb |
        Out-File -FilePath $sqlFile -Encoding utf8
    if (-not (Test-Path $sqlFile) -or (Get-Item $sqlFile).Length -eq 0) {
        throw "pg_dump produced no output."
    }
    GzipFile $sqlFile
    Log "Database dumped to $sqlFile.gz."

    docker run --rm `
        -v "${MediaVolume}:/data:ro" `
        -v "${dayDir}:/backup" `
        alpine sh -c "tar czf /backup/media.tar.gz -C /data ."
    Log "Media archived to $dayDir\media.tar.gz."

    if ($RemoteTarget) {
        rclone copy $dayDir "$RemoteTarget/$stamp" --log-file $LogFile --log-level INFO
        Log "Copied off-machine to $RemoteTarget/$stamp."
    }
    else {
        Log "WARNING: MYHOMEPOUR_BACKUP_REMOTE is not set; no off-machine copy was made."
    }

    Get-ChildItem $BackupRoot -Directory |
        Where-Object { $_.LastWriteTime -lt (Get-Date).AddDays(-$RetentionDays) } |
        Remove-Item -Recurse -Force
    Log "Backup complete."
}
catch {
    Log "ERROR: $($_.Exception.Message)"
    exit 1
}

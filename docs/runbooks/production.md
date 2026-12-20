# Production runbook: DEEPSPACE9

myhomepour runs on Chris's home server, DEEPSPACE9 (Windows, Docker Desktop), reachable
only over Tailscale at `https://deepspace9.tailc202e1.ts.net`. Nothing is exposed to the
public internet: no port forwarding, no Tailscale Funnel. See #14 for the decision.

## First-time setup

1. **Tailscale.** Sign in on DEEPSPACE9. In the admin console, turn on **Disable key
   expiry** for this device, and turn on **MagicDNS** and **HTTPS certificates** for
   the tailnet.
2. **Docker Desktop.** Turn on "Start Docker Desktop when you sign in". Set Windows to
   sign in automatically after a reboot, and set the power plan to never sleep --
   DEEPSPACE9 has to be up for the app, backups and updates to run unattended.
3. **Clone the repo** onto DEEPSPACE9 (e.g. `C:\myhomepour`).
4. **Secrets.**
   ```powershell
   copy .env.prod.example .env.prod
   ```
   Fill in a fresh `DJANGO_SECRET_KEY` (any long random string), `DJANGO_ALLOWED_HOSTS`
   and `DJANGO_CSRF_TRUSTED_ORIGINS` with the tailnet hostname, and a strong
   `POSTGRES_PASSWORD` (matched into `DATABASE_URL`). `.env.prod` is gitignored --
   it never leaves this machine.
5. **First start.**
   ```powershell
   docker compose -f docker-compose.prod.yml up -d
   docker compose -f docker-compose.prod.yml exec -T web python manage.py migrate --noinput
   docker compose -f docker-compose.prod.yml exec -T web python manage.py createsuperuser
   ```
6. **Expose it over Tailscale.**
   ```powershell
   tailscale serve --bg 8000
   ```
   Open `https://deepspace9.tailc202e1.ts.net` on your phone (over Tailscale) and add
   it to the home screen (finishes #15).
7. **Register the scheduled tasks** (PowerShell, run once as the same user Docker
   Desktop runs as):
   ```powershell
   $action = New-ScheduledTaskAction -Execute "powershell.exe" `
       -Argument "-NoProfile -ExecutionPolicy Bypass -File C:\myhomepour\deploy\update.ps1"
   $trigger = New-ScheduledTaskTrigger -Once (Get-Date) -RepetitionInterval (New-TimeSpan -Minutes 10)
   Register-ScheduledTask -TaskName "myhomepour-update" -Action $action -Trigger $trigger -RunLevel Highest

   $action = New-ScheduledTaskAction -Execute "powershell.exe" `
       -Argument "-NoProfile -ExecutionPolicy Bypass -File C:\myhomepour\deploy\backup.ps1"
   $trigger = New-ScheduledTaskTrigger -Daily -At 3am
   Register-ScheduledTask -TaskName "myhomepour-backup" -Action $action -Trigger $trigger -RunLevel Highest
   ```
   Set `MYHOMEPOUR_BACKUP_REMOTE` as a machine environment variable first (see
   `deploy/backup.ps1`), and install/configure `rclone` for whichever off-machine
   target you're using.
8. **Prove the restore works** by following `deploy/restore.md` once, end to end, in
   a throwaway folder or VM -- not on top of the real data.

## Routine updates

Nothing to do. `deploy/update.ps1` runs every 10 minutes, pulls a new image when
`.github/workflows/publish.yml` publishes one from `main`, migrates, and health-checks
it. A failed health check rolls back automatically; see the log at
`D:\logs\myhomepour-update.log`.

To push a change: merge to `main` as usual. The next update cycle (within 10 minutes)
picks it up.

## Backups

`deploy/backup.ps1` runs nightly, dumping Postgres and the media volume to
`D:\backups\myhomepour\<date>\` and copying that folder off-machine. Local backups
older than 30 days are pruned; check the off-machine target's own retention
separately. Log: `D:\logs\myhomepour-backup.log`. Restore steps: `deploy/restore.md`.

## After a reboot or a power cut

Docker Desktop and the containers should come back on their own, since Docker Desktop
is set to start at sign-in and `restart: unless-stopped` is set on both services in
`docker-compose.prod.yml`. After a reboot:

1. Check `docker compose -f docker-compose.prod.yml ps` -- both services should be
   `Up` (`healthy` for `web`, which can take a few seconds after start).
2. Check `tailscale status` -- if `tailscale serve` didn't persist across the reboot,
   re-run `tailscale serve --bg 8000`.
3. Check the two scheduled tasks are still registered (`Get-ScheduledTask` filtered to
   `myhomepour-*`) and ran on schedule (`Get-ScheduledTaskInfo`).

If something doesn't come back: `docker compose -f docker-compose.prod.yml up -d`
brings the stack up manually; `docker compose -f docker-compose.prod.yml logs web`
has the application logs.

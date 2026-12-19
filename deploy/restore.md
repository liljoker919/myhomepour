# Restoring myhomepour from a backup

Use this to recover DEEPSPACE9 after a disk failure, or to prove a backup is good by
restoring it somewhere else entirely. Either way, work from a *fresh* stack: don't
restore on top of a database or media volume that already has data.

Each nightly backup (`deploy/backup.ps1`) leaves one dated folder, locally at
`D:\backups\myhomepour\<date>\` and off-machine at `<remote>/<date>/`, containing:

- `db.sql.gz` -- a plain-text `pg_dump`, gzipped
- `media.tar.gz` -- everything in the media volume

## 1. Get the backup onto the target machine

If restoring somewhere other than DEEPSPACE9, copy that date's folder down first,
e.g. `rclone copy <remote>/<date> .\restore-<date>`.

## 2. Bring up a fresh stack

```powershell
cd myhomepour
copy .env.prod.example .env.prod   # fill in real values -- see that file
docker compose -f docker-compose.prod.yml up -d db
```

Wait for `db` to report healthy (`docker compose -f docker-compose.prod.yml ps`).
Don't start `web` yet -- there's nothing to migrate into until the restore below runs.

## 3. Restore the database

```powershell
$dump = ".\restore-<date>\db.sql.gz"
docker run --rm -i `
    -v "myhomepour_pgdata:/var/lib/postgresql/data" `
    --network container:$(docker compose -f docker-compose.prod.yml ps -q db) `
    postgres:16 sh -c "gunzip | psql -U myhomepour -d myhomepour" < $dump
```

(Adjust the username/database if `.env.prod` uses different values.)

## 4. Restore media

```powershell
docker run --rm `
    -v "myhomepour_media:/data" `
    -v "${PWD}\restore-<date>:/backup" `
    alpine sh -c "cd /data && tar xzf /backup/media.tar.gz"
```

## 5. Start the app and verify

```powershell
docker compose -f docker-compose.prod.yml up -d
docker compose -f docker-compose.prod.yml exec -T web python manage.py migrate --noinput
```

Then, signed in as a real household member:

- The bottle list shows the households and bottles from the backup.
- A bottle that had a photo shows it (confirms both the DB row *and* the matching
  media file came back, and that the household-scoped photo view can still find it).
- `docker compose -f docker-compose.prod.yml logs web` has no errors.

## Notes

- This whole walkthrough should be run at least once end to end -- restoring into a
  fresh environment, confirming the app runs and photos load -- before relying on
  nightly backups for real. That's one of the "Chris's steps" items on #14.
- `pg_dump`'s plain SQL format restores with `psql`, not `pg_restore`.
- If `myhomepour_pgdata` or `myhomepour_media` already exist from a previous run,
  remove them first (`docker volume rm myhomepour_pgdata myhomepour_media`) so the
  restore starts from empty, exactly as it would after a real disk loss.

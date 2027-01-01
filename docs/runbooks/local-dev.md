# Local dev runbook

Everything below runs through `docker compose exec web …`. Requires Docker.

## First-time setup

```sh
cp .env.example .env            # optional: the defaults work for local dev
docker compose up -d            # web on http://localhost:8002, Postgres in `db`
docker compose exec web python manage.py migrate
docker compose exec web python manage.py createsuperuser
```

Open http://localhost:8002/ and log in. If your account has no household yet,
you'll be asked to create one. The admin is at http://localhost:8002/admin/.

Password-reset emails print to the web container's log in development
(`docker compose logs web`). Set `EMAIL_URL` in `.env` to send real email.

## Seed data

```sh
# Fake sample inventory the tests also use
docker compose exec web python manage.py import_inventory data/sample_inventory.csv \
  --household "Home" --user <your-username> --apply-sipping-defaults

docker compose exec web python manage.py seed_recipes --household "Home"
```

See the README for the real `import_inventory` / `export_inventory` workflow.
`data/*.csv` is gitignored except the fake `data/sample_inventory.csv` -- never
commit a real export.

## Day to day

```sh
docker compose up -d                                   # start
docker compose logs -f web                              # tail logs
docker compose exec web python manage.py migrate        # apply new migrations
docker compose exec web python manage.py makemigrations # after a model change
docker compose exec web pytest                          # tests (needs the db service)
docker compose exec web ruff check .                    # lint
docker compose exec web ruff format .                   # format
docker compose down                                      # stop, keep the db volume
```

Before calling a change done, follow `.claude/skills/verify/SKILL.md` to check it
in the running app, not just in the diff or the test output.

## Resetting

```sh
docker compose down -v          # drops the db volume -- all local data is gone
docker compose up -d
docker compose exec web python manage.py migrate
```

## Troubleshooting

- **`web` can't reach `db`:** `docker compose ps` -- `db` should be `healthy`.
  `docker compose logs db` for Postgres startup errors.
- **Stale static files after a CSS change:** `core/static/css/app.css` is served
  directly in dev (no build step); hard-refresh the browser.
- **Migration conflicts after pulling:** `docker compose exec web python manage.py
  makemigrations --check --dry-run` shows what's missing; resolve before running
  `migrate`.
- **Port 8002 already in use:** set `WEB_PORT` in `.env` to a free port. Other local
  apps on this machine: ledgix uses 8000; openrtsm uses 5442, 6389 and 8035 (its
  `runserver` defaults to 8000).

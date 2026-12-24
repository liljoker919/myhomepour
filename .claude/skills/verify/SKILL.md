---
name: verify
description: Bring up the myhomepour stack, seed it, and check a change end to end in the running app instead of trusting the diff. Use this before reporting any change as done.
---

# Verify a change in myhomepour

Don't trust a diff, a passing test file in isolation, or a model's own description
of what it did: bring the app up and look. App commands run through
`docker compose exec web …`. The commands are for a POSIX shell (Git Bash on Windows).

## 1. Bring up a separate stack

The everyday checkout's database may hold the real inventory. Never seed sample data
into it or run `docker compose down -v` there. Verify from a clean clone instead:
Compose names the project after the folder, so it gets its own database and media.

```sh
# From the repo root, with the change committed on the current branch
git clone --branch "$(git branch --show-current)" . ../myhomepour-verify
cd ../myhomepour-verify
cp .env.example .env
sed -i 's/^WEB_PORT=.*/WEB_PORT=8001/' .env     # 8000 is the everyday stack
docker compose up -d --build --wait db
docker compose up -d
docker compose exec web python manage.py migrate
```

Run everything below from this folder. Confirm it's up before moving on:

```sh
curl -sf --retry 10 --retry-delay 1 --retry-all-errors http://localhost:8001/healthz/ && echo OK
```

## 2. Create the test user and seed data

Create the user first: `import_inventory --user` fails if the user doesn't exist.
The import creates the "Home" household and makes the user its owner.

```sh
docker compose exec -e DJANGO_SUPERUSER_PASSWORD=verify-local-only web \
  python manage.py createsuperuser --noinput --username verify --email verify@example.com

# Fake sample inventory the tests also use. Never point this at a real export.
docker compose exec web python manage.py import_inventory data/sample_inventory.csv \
  --household "Home" --user verify --apply-sipping-defaults

# House hibiscus recipes and their pantry staples
docker compose exec web python manage.py seed_recipes --household "Home"
```

## 3. Sign in

In a browser: http://localhost:8001/accounts/login/, as `verify` / `verify-local-only`.
The user already owns "Home", so there is no create-household step. To check
onboarding, sign in as a second user that has no household.

From the shell:

```sh
JAR=$(mktemp); BASE=http://localhost:8001
curl -s -c "$JAR" -o /dev/null $BASE/accounts/login/
TOKEN=$(awk '$6=="csrftoken"{print $7}' "$JAR")
curl -s -b "$JAR" -c "$JAR" -o /dev/null -w '%{http_code}\n' \
  -d "csrfmiddlewaretoken=$TOKEN&username=verify&password=verify-local-only" \
  $BASE/accounts/login/                          # 302 = signed in
curl -s -b "$JAR" -o /dev/null -w '%{http_code}\n' $BASE/bottles/    # 200
```

## 4. Check the change

Look at the pages the change touches, signed in, not just in the admin:

| Area | Path |
|---|---|
| Home (redirects to the bottle list) | `/` |
| Bottle list | `/bottles/` |
| Bottle detail | `/bottles/<id>/` |
| Add a bottle | `/bottles/add/` |
| Pantry | `/pantry/` |
| Locations | `/locations/` |
| Review queue | `/review/` |
| CSV export | `/export/inventory.csv` |
| Admin (interim UI for anything with no page yet) | `/admin/` |

What to look for, every time:
- The page loads with no 500 (`docker compose logs web`), and htmx partial swaps
  (search, filters, quick controls) work with JavaScript on.
- It still works as a plain GET: `curl` the URL and confirm the full page renders.
  With the header `HX-Request: true`, list pages return only the partial.
- Household scoping holds: data from one household never appears in another
  (check with a second household and user if the change touches scoping at all).
- Fill level, status and pour changes match `inventory/rules.py` (an opened bottle
  can't be resealed, finishing stores `remaining_before_finish`, and so on).
  Use the actual quick-control buttons, not just the form.
- No bottle got deleted.

## 5. Run the checks and tests

```sh
docker compose exec web ruff check .
docker compose exec web ruff format --check .
docker compose exec web python manage.py makemigrations --check --dry-run
docker compose exec -e DJANGO_SETTINGS_MODULE=config.settings.test web pytest --cov --cov-fail-under=94
```

The `-e` matters: the container sets `config.settings.dev`, which overrides
`pyproject.toml`. With dev settings the suite still passes, but it runs about four
times slower and the photo tests leave files in the media volume. Keep the coverage
floor the same as in `.github/workflows/ci.yml`.

PR checks don't run the test suite (it runs on push to `main` and nightly), so this
run is what proves the tests pass before merge.

There's no browser/E2E suite yet: step 4 is the end-to-end check. If one is added,
run it here too.

## 6. Clean up

Only ever in the `myhomepour-verify` clone, because `-v` deletes its database:

```sh
docker compose down -v --rmi local
cd - && rm -rf ../myhomepour-verify
```

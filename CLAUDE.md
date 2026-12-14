# CLAUDE.md

myhomepour is a home-first beverage journal (Oak City Software Solutions). It is
single-household today and multi-user by design; it will become a public product later.

## Stack
- Python 3.12, Django 5.2 LTS, PostgreSQL 16, Docker Compose (`web`, `db`)
- Settings: `config/settings/{base,dev,test,prod}.py`, configured through environment
  variables (django-environ). `.env` is gitignored; keep `.env.example` current.
- Front end (later phases): server-rendered templates + HTMX. htmx is vendored at
  `core/static/vendor/htmx.min.js`. Don't add a JS build step.
- pytest + pytest-django; ruff for lint and format. Dependencies are pinned in
  `requirements*.txt`.

## Commands (run inside the container)
```sh
docker compose up -d
docker compose exec web python manage.py migrate
docker compose exec web python manage.py makemigrations
docker compose exec web pytest
docker compose exec web ruff check . && docker compose exec web ruff format --check .
docker compose exec web python manage.py import_inventory data/inventory.csv [--dry-run] [--household NAME] [--user USERNAME] [--apply-sipping-defaults]
docker compose exec web python manage.py apply_sipping_defaults [--household NAME] [--dry-run]
docker compose exec web python manage.py seed_recipes [--household NAME]
```
Tests need Postgres (they use the `db` service, or the Postgres service in CI).

## Rules
- **Product vs Bottle.** A Product is what something is (Booker's). A Bottle is the
  physical one, with its own proof, barrel, fill level and status. Barrel-specific
  facts (pick proof, barrel number) live on the Bottle or PickDetails, never on the Product.
- **Household owns everything.** New household data gets a `household` FK (or reaches
  one through a parent) and an `added_by`/`user`. Never assume a single household.
  Each model declares `HOUSEHOLD_LOOKUP` (and `HOUSEHOLD_ALLOWS_GLOBAL` when
  `household=NULL` means shared). Use `core.scoping.scope_queryset` for every
  user-facing queryset, and `core.admin.HouseholdScopedAdmin` / `Scoped*Inline` in the admin.
- **Fill level** is stored as `remaining_ml`. The label (sealed/full/¾/½/¼/empty) is
  derived in `inventory/fill.py`; never store it.
- **Never delete bottles.** Finished and gifted bottles are kept, with a status.
- **Pours.** `Bottle.record_pour()` is the only code path that decrements `remaining_ml`.
- **RecipeIngredient** targets exactly one of category, product or pantry_item. This is
  enforced by a DB CheckConstraint; keep it.
- **Never commit real inventory CSVs.** They hold personal data and the repo is public.
  `data/*.csv` is gitignored except the fake `data/sample_inventory.csv`, which the
  tests depend on. Keep that file fake.
- Keep the importer's parsing in `inventory/importers/parsing.py` (pure functions, no
  DB access) and the DB work in `csv_inventory.py`.
- Work on branches and open PRs; don't push to `main`.

## Roadmap (stay in scope)
- **Phase 0 (done):** scaffold, models, admin as the interim UI, CSV import, seed
  recipes, CI.
- **Later phases (don't build until asked):** inventory UI (HTMX), cocktail matcher
  ("what can I make tonight?"), pour logging UI, wishlist, "do I own this?",
  pick-my-pour, label scanning, valuation/insurance PDF, tasting sessions, infinity
  bottles, share links, AI bartender, public multi-household signup, curated global
  product catalog.

The model leaves room for these features (global products/recipes, Pour, category
requirements on ingredients), but don't write code for them until the phase begins.

# myhomepour

A home-first beverage journal from Oak City Software Solutions. It tracks a home bar
(spirits, wine, mixers, pantry botanicals), including fill levels, store picks and
tasting notes. Later it will answer "what can I make tonight?" from what's on hand.

**Status: Phase 0.** The data model, a usable Django admin, and a CSV importer are
done. There are no custom pages yet beyond a placeholder home page.

## Quick start

Requires Docker.

```sh
cp .env.example .env            # optional: the defaults work for local dev
docker compose up -d            # web on http://localhost:8000, Postgres in `db`
docker compose exec web python manage.py migrate
docker compose exec web python manage.py createsuperuser
```

Open http://localhost:8000/ and log in. If your account has no household yet, you'll be
asked to create one. The admin is at http://localhost:8000/admin/.

Password-reset emails print to the web container's log in development
(`docker compose logs web`). Set `EMAIL_URL` in `.env` to send real email.

## Importing your inventory

Put your export in `data/` (any `data/*.csv` is gitignored, so it never gets
committed), then:

```sh
# See what would happen without writing anything
docker compose exec web python manage.py import_inventory data/inventory.csv --household "Home" --dry-run

# Import for real; --user records who added the bottles and owns a new household
docker compose exec web python manage.py import_inventory data/inventory.csv --household "Home" --user <your-username>

# Mark the default sipping-only bottles (Willett rye, EC 18, Macallan 15/18, store picks)
docker compose exec web python manage.py apply_sipping_defaults

# Seed the house hibiscus recipes and their pantry staples
docker compose exec web python manage.py seed_recipes

# Back up a household to CSV (also: "Download a CSV backup" under the bottle list)
docker compose exec web python manage.py export_inventory --household "Home" -o data/backup.csv
```

**Backups:** an export lists every bottle and pantry item with its status, fill and pick
details. Its `ID` column holds each row's import key, so importing an export (or the
original sheet) into the same household creates nothing, and importing it into an empty
household restores the bottles, products, locations and pantry items. The importer reads
only the sheet columns, so a restore doesn't bring back status, fill, pick details or
tastings: bottles come back as the importer reads their notes.

**CSV columns:** `Bottle, Category, Style, Proof, Qty, Location, Notes`, plus an optional
`ID`. How the importer reads them:

- **Mixer** and **Pantry** rows (and bitters, syrup, botanical, citrus or spice) become
  pantry items. Every other row becomes bottles: one per unit, so `Qty 2` gives two.
- `Location` values like `Pantry shelf / Bookcase` are split across the units.
- Sizes in the name (`(375 ml)`, `(1 L)`) set the bottle size, and the bottle shares
  its Product with the 750 ml version.
- Store picks are detected from words like "store pick", "private barrel/selection",
  "barrel select" or "<Store> ABC". Store, pick name, barrel, warehouse and bottling
  date are parsed when present. A bare "single barrel" is only reported as a possible pick.
- Notes such as "Identify", "confirm", "check" or "?" set `needs_review`.
- Bottles import as sealed and full unless the notes say open or give a fill level
  ("half full", "1/4", "60% left").
- **Re-running is safe.** Each unit has a stable key: `ID` + unit index, or, without an
  `ID` column, a hash of the normalized Bottle/Category/Style + unit index. Editing
  notes or location, or raising Qty, never duplicates bottles. Add an `ID` column if
  you want renames to be safe too.

Every run ends with a summary: counts, rows needing review, detected and possible
picks, and warnings.

## Hosting

**Decision (Dec 2026, #14): self-host on DEEPSPACE9, private on the tailnet.** For
personal use, myhomepour runs on Chris's home server (DEEPSPACE9, Docker Desktop on
Windows), reachable only over Tailscale, with HTTPS from `tailscale serve`. Nothing is
exposed to the public internet -- no port forwarding, no Tailscale Funnel. Going public
is a separate future decision. GitHub Actions builds and publishes the image to GHCR
on every push to `main`; DEEPSPACE9 pulls and restarts on a timer (no self-hosted
runner, since this repo is public). See `docs/runbooks/production.md` for setup,
updates and backups, and `deploy/restore.md` for the restore procedure.

## Development

```sh
docker compose exec web pytest                  # tests (needs the db service)
docker compose exec web ruff check .            # lint
docker compose exec web ruff format .           # format
docker compose exec web python manage.py makemigrations
```

CI (GitHub Actions) runs ruff, a security scan and a migrations check on every PR
(the required `ci-ok` check); the full test suite with coverage runs on push to `main`
and nightly against Postgres 16.

## Project layout

```
config/        settings (base/dev/test/prod), urls, wsgi
core/          shared: household scoping, admin base classes, base.html + vendored htmx
accounts/      User (custom), Household, HouseholdMembership
inventory/     Category, Location, Product, Bottle, PickDetails, Tasting, Pour, PantryItem
               importers/        CSV parsing (parsing.py) and import service
               exporters/        CSV export (a backup that re-imports as a no-op)
               management/       import_inventory, export_inventory, apply_sipping_defaults
recipes/       Recipe, RecipeIngredient, seed.py + seed_recipes command
tests/         pytest suite
data/          sample_inventory.csv (fake, used by tests); real CSVs are gitignored
```

## Data model in brief

- **Product** is what a spirit is (Booker's). **Bottle** is the physical bottle on
  the shelf, with its own proof, barrel, fill level (`remaining_ml`) and status
  (sealed/open/finished/gifted).
- Everything a household owns hangs off **Household**, and records carry `added_by`.
  Products and recipes may have no household (`household=NULL`), which is reserved
  for a shared catalog and classics.
- **PickDetails** (one-to-one with Bottle) marks a store pick and makes the bottle
  sipping-only by default.
- **RecipeIngredient** points at exactly one of a Category (optionally requiring a
  style, bottled-in-bond or barrel proof), a Product, or a PantryItem. A database
  constraint enforces this.
- **Tasting** ratings use a 0–100 scale.

## License

AGPL-3.0 (decision, owner, 2026-12-20, #53). See `LICENSE`.

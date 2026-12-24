# CLAUDE.md

myhomepour is a home-first beverage journal (Oak City Software Solutions). It is
single-household today and multi-user by design; it will become a public product later.

## Sources of truth
| Topic | Where |
|---|---|
| Roadmap, milestones, issues | [GitHub milestones](https://github.com/liljoker919/myhomepour/milestones) |
| Weekly sprint plan | [Weekly sprint operating plan](https://claude.ai/artifact/GjpS1pUptKwSeBeiXcQSRn) |
| Settled decisions | Decisions, below |
| Local dev | `docs/runbooks/local-dev.md` |
| Production (DEEPSPACE9) | `docs/runbooks/production.md` |
| Restore procedure | `deploy/restore.md` |
| Verifying a change end to end | `.claude/skills/verify/SKILL.md` |
| Grooming the backlog (making issues Ready, splitting, sprint prep) | `.claude/skills/groom-backlog/SKILL.md` |
| Nightly CI results | "Nightly status" issue (label `nightly-status`) |
| Claude Code run log | "Claude run costs" issue (label `claude-costs`) |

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
docker compose exec web python manage.py export_inventory [--household NAME] [-o FILE]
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
  `household=NULL` means shared).
- **Scoping rule: reads scope to all of the user's households; creates set
  `household=request.household`** (a child row takes its parent's household). In views
  use `core/mixins.py`: `HouseholdQuerysetMixin` (list/detail), `HouseholdWriteMixin`
  (update/delete; shared rows read-only), `HouseholdCreateMixin` (stamps household +
  `added_by`/`user`), and `ParentObjectMixin` for children such as a Tasting on a Bottle
  or an ingredient on a Recipe.
- **Parent lookups are write-safe.** `get_scoped_object_or_404` excludes shared
  `household=NULL` rows by default, so a child can't be attached to a shared recipe or
  product. Pass `include_global=True` only for read-only lookups.
- **Form choices are scoped to ONE household:** the object's household on edit, the
  target household on create. Forms with FK fields include
  `core.forms.HouseholdScopedFormMixin` (the view mixins pass `household=`), so a bottle in
  household A can never point at household B's location, even for a member of both.
- **Superusers get no extra access in views.** `scope_queryset(..., superuser_sees_all=False)`
  is the default; only the admin (`core.admin.HouseholdScopedAdmin` / `Scoped*Inline`)
  passes `True`.
- **`request.household` is a `SimpleLazyObject`.** Test it with `if request.household:`,
  never `is None` (always False for the wrapper).
- **Every view requires login** (Django's `LoginRequiredMiddleware`). Mark a deliberately
  public view with `@login_not_required`; never turn the middleware off.
- **`request.household`** is the signed-in user's current household (owned first), set by
  `accounts.middleware.HouseholdMiddleware`. A user with no household is redirected to
  the create-household step. Exempt a view with `@household_not_required` only if it must
  work before onboarding. Phase 1 is create-only: no invites or public sign-up (#29).
- Templates extend `base.html` (htmx, CSRF header, nav, messages). Styles live in
  `core/static/css/app.css`; there is no CSS build step. Form fields render through
  `includes/form.html`.
- **htmx pages:** one server-rendered partial (`_*.html`) is included by the full page and
  returned alone for htmx swaps (`inventory.views.is_htmx_partial`: `HX-Request` and not a
  history restore). List state (search, filters, sort) lives in the query string via
  `hx-push-url`, so views are bookmarkable and Back works. Every page must also work as a
  plain GET without JavaScript.
- **Forms:** render fields with `includes/field.html` and set `label_suffix=""`. Validate
  ranges in the form (proof 1–200, size 50–4,500 ml) with messages that say what's allowed.
  Multi-part forms (bottle + inline new product + pick details) validate everything first,
  then save in one `transaction.atomic()`.
- **Fill level** is stored as `remaining_ml`. The label (sealed/full/¾/½/¼/empty) is
  derived in `inventory/fill.py`; never store it.
- **Never delete bottles.** Finished and gifted bottles are kept, with a status.
  Enforced in layers: `Bottle.NO_DELETE` (views refuse DeleteView), no delete in the
  admin (not even for superusers), and `Bottle.delete()` / `Bottle.objects...delete()`
  raise `BottleDeletionError` unless called with `allow_delete=True` (reserve that for
  fixing bad data). Deleting a Household still cascades to everything it owns.
- Links from household data to other household data use `on_delete=RESTRICT`, not
  `PROTECT`, so a used product can't be deleted alone but a household deletion works.
- **Status/fill rules live in `inventory/rules.py`** (`status_change_error`, `apply_fill_rules`).
  Every path that changes a bottle's status or fill (the form, quick controls) calls them,
  so they can't disagree. An opened bottle can't be resealed; finishing stores
  `remaining_before_finish`, and reopening restores it.
  Quick fill buttons only act on open bottles (a stray tap can't open a sealed one).
- **Pours.** `Bottle.record_pour()` is the only code path that decrements `remaining_ml`.
- **Pantry matching** goes by name or alias: `PantryItem.objects.named([...normalized])`
  (seed, importer, form duplicate checks). Aliases are data, edited on the pantry page.
  `in_stock=False` means missing: seeded staples start out of stock (except water and
  sugar); importing an item marks it in stock. Pantry items aren't deleted in the UI.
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
- **Phases 1-3:** tracked as GitHub milestones and issues, not here:
  https://github.com/liljoker919/myhomepour/milestones
  - Phase 1: MVP inventory (gate: the app replaces the inventory sheet)
  - Phase 2: At the bar (gate: used weekly to pick drinks)
  - Phase 3: Collector extras (gate: decide personal vs public product)
- Only work on issues in the current milestone, and only build what an issue's
  acceptance criteria ask for. Read the issue (and any "Depends on"/"Blocked by"
  notes) before starting.

The model leaves room for later features (global products/recipes, Pour, category
requirements on ingredients), but don't write code for them until their issue is picked up.

## Decisions

Settled owner decisions, newest first: `one line -- owner, YYYY-MM-DD, #issue`.

- Dependabot never proposes framework major versions (Django). A monthly check
  (`framework-majors.yml`) opens an "Investigate" issue when one ships; the upgrade waits
  until every requirement supports it -- owner, 2026-12-24, #85
- License myhomepour under AGPL-3.0, matching openrtsm -- owner, 2026-12-20, #53
- Testing plan: fast PR checks (lint, security scan, `makemigrations --check`), full
  nightly (tests, coverage, E2E) -- owner, 2026-12-19, #53
- Self-host on DEEPSPACE9 over Tailscale, private on the tailnet; going public is a
  separate future decision -- owner, 2026-12-20, #14
- Never delete bottles: finished and gifted bottles are hidden from the default list,
  never deleted -- owner, 2026-12-14, #7
- Fill level is the source of truth on `remaining_ml`; the label is always derived,
  never stored -- owner, 2026-12-14, #1
- Product vs Bottle: proof, barrel and fill level belong to the Bottle, never the
  Product -- owner, 2026-12-14, #1
- Server-rendered templates + HTMX, no JS build step -- owner, 2026-12-14, #1

## Weekly sprint workflow

This repo runs as its own weekly team: every sprint delivers one feature here, plus bug fixes. Sprints run
Sunday to Saturday. Plan: [Weekly sprint operating plan](https://claude.ai/artifact/GjpS1pUptKwSeBeiXcQSRn).

**Labels**
- `sprint:current`: in this week's sprint. `sprint:next`: refined and Ready for a coming sprint
  (refine as far ahead as you like). Tickets can still join a sprint mid-week, Ready or not:
  new features, bugs or chores. If one arrives without "Done when", write the acceptance
  criteria as your first step and ask if any are unclear.
- `sprint-goal`: the week's one feature. Bugs and chores in the sprint don't carry it.
- `source:nightly`: opened by a failed nightly run. These come before feature work.
- `blocked`: waiting on another issue. `flaky`: a quarantined test.
- `needs-chris`: you have a question only Chris can answer. Adding it alerts him.
- `risk:high`: Chris reviews the PR before merge.

**How a run works** (a run starts when Chris comments `@claude` on an issue, or assigns it)
1. Read this file and the whole issue first, including "Blocked by" and "Don't change".
   If a criterion needs a product decision, or anything in "When to stop and ask" below
   applies, ask (see below) and stop.
2. Comment a short plan on the issue: approach, files, tests to add.
3. Branch `<type>/<issue-number>-<short-slug>` from an up-to-date main.
4. Write the tests for each acceptance criterion first, then the code. Stay in scope:
   anything else you find becomes a new issue, not part of this PR.
5. Run lint and the tests (see Commands). Open a PR with `Closes #<n>` and fill in the
   PR template, mapping each criterion to its test. Don't merge it; Chris merges.
   Open the PR yourself with `gh pr create` and confirm it exists with `gh pr view`: a
   "Create PR" link in your comment doesn't count. If `gh pr create` fails, put the error
   in the status comment's `Blockers:`.
6. Finish with a status comment on the issue, in exactly this shape. The daily standup
   is built from these comments:

   ```
   **Status (YYYY-MM-DD)**
   Done: what changed, with the PR link
   Next: the next step for this issue, or "ready for review"
   Blockers: none, or the question and who must answer it
   ```

**When to stop and ask.** User-visible behavior the issue doesn't cover, weakening a
security, audit or privacy protection, a paid service, a dependency with a non-permissive
license, a migration that can't be rolled back, or acceptance criteria that conflict.
To ask: post one comment that starts `Question for @liljoker919:` with the question and
the options you see (with your recommendation), add the `needs-chris` label (the Needs
Chris alert workflow notifies him), end with the status comment (`Blockers:` = the
question), and stop. Don't guess on these. Chris answers on the thread and comments
`@claude` to resume.

**Nightly runs.** The test workflows also run on a schedule (07:17 UTC). The Nightly
report workflow logs each result on the "Nightly status" issue and opens a
`source:nightly` bug on failure. Never loosen an assertion or delete a test to turn a
nightly green.

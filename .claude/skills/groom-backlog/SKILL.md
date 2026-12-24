---
name: groom-backlog
description: Groom this repo's GitHub backlog so issues are Ready for a Claude run or a steered session. Use when asked to groom, refine or triage the backlog, to make an issue Ready, to prepare the next sprint (sprint:next), at the Wednesday refinement check, or before Sunday sprint planning.
---

# Groom the backlog

Grooming turns open issues into tickets a Claude run can finish in one PR without guessing. Chris is product owner: he decides scope, priority and sprint membership. Claude is sprint lead: it gets tickets Ready, splits big ones, finds blockers, and brings Chris the decisions only he can make, each with options and a recommendation.

Read CLAUDE.md first (Weekly sprint workflow, Rules, Decisions). This skill follows it; where they differ, CLAUDE.md wins.

## When

- **Wednesday:** refine the next sprint's candidates.
- **Saturday or before Sunday planning:** a final pass on `sprint:next`, plus a capacity check.
- **On request:** "groom the backlog", "make #N ready", "what's ready for next sprint?"
- **When a ticket joins a sprint mid-week without "Done when":** write its acceptance criteria first (CLAUDE.md).

## 1. Gather

Use the GitHub REST API (`gh api`). Page with `per_page=100&page=N`, because `--paginate` can stop after one page. Skip pull requests: an issue with a `pull_request` key is a PR.

- Open issues with `sprint:next`, `sprint:current` or `blocked`, and issues with no sprint label updated in the last 60 days.
- Open `source:nightly` bugs. These come before feature work.
- Issues and PRs closed in the last 14 days, to spot stale tickets and cleared blockers.
- The roadmap source named in CLAUDE.md (milestones, or the work-order issue), to know what comes next.

Work through issues in this order: `source:nightly`, then candidates for next sprint's `sprint-goal`, then `sprint:next`, then the rest.

## 2. Check each issue against Ready

An issue is **Ready** when all of these hold:

| Check | Ready means |
|---|---|
| Problem | One or two sentences: what's wrong or missing, as the user sees it |
| Where it shows up | URLs or screens, plus the files to check, including shared partials and includes. **Check that each path exists on `main`.** Fix moved or renamed paths. |
| Done when | Numbered and observable. A reviewer can check each one in the diff or on the page, and each one maps to a test. No "improve", "clean up" or "as needed". |
| Don't change | Explicit boundaries: data, models, migrations, pipelines, other templates |
| Test plan | The tests that prove each Done-when item (see "This repo" for required kinds) |
| Blocked by | Every blocker named. Check each one: still open means the `blocked` label; closed means take the label off and say so. |
| Size | S or M. An L is split before it's Ready (step 4). |
| Risk | Set. High risk (auth, money, customer or personal data, migrations that can't roll back, security) gets the `risk:high` label. |
| Decisions | No open product decision. Anything under CLAUDE.md "When to stop and ask" is settled on the issue, dated, before Ready. |
| Fits one PR | One branch and one PR. No "and also" work. |
| Not stale | Not already done by another PR, and not superseded by a later decision or issue |

## 3. Fix what Claude can fix

- **Fill in missing sections** from the issue's own text, the code and dated decisions, using the issue form's headings. Edit the body only to add or restructure; never change Chris's words, numbers or decisions. When the edit is more than adding sections, put the earlier text under a collapsed "Original" section at the end.
- **Write acceptance criteria** when there are none, from what the issue clearly asks. If the criteria need a product choice, ask (step 5); don't pick one.
- **Correct paths**, link related issues, and add `Blocked by` where the code shows a dependency.
- **Duplicates:** comment on the newer issue linking the older one and propose closing it. Don't close it.
- **Stale or done:** comment with the evidence (the PR or commit) and propose closing. Don't close it.
- After each edit, add a short comment on what changed and why, ending with the footer below.

## 4. Split big tickets

An L, or a ticket that needs more than one PR, becomes a parent plus children:

- The parent keeps the goal, the decisions and the overall "Done when" (for example, "all children merged"). It carries `sprint-goal` if it's the sprint's feature.
- Each child is one PR. Its body starts `Part of #<parent>.`, has every Ready section, and names its `Blocked by` siblings.
- Edit the parent's body to list the children in order. The order should show what can run in parallel.

## 5. Questions for Chris

- **Ask only what blocks Ready.** For each question, give the options you see and your recommendation, in plain words, with what each option costs or changes.
- **Batch:** one comment per issue that starts `Question for @liljoker919:`. Add `needs-chris` only to issues that block the next sprint, since each label sends him an alert.
- In a live session, ask in the chat instead, then record his answer on the issue as a dated decision: `**Decision (owner, YYYY-MM-DD):** …`. Settled, dated decisions also go in CLAUDE.md "Decisions" when they apply beyond the one issue.

## 6. Labels

- **Ready:** add `sprint:next`, unless Chris has already placed it.
- **Blocked:** `blocked`. Remove it when the blocker closes.
- **High risk:** `risk:high`.
- **Leave to Chris:** `sprint:current` and `sprint-goal`. Propose them; he sets them at planning, unless he asks you to.
- See "This repo" for repo-specific labels.

## 7. Capacity check (before planning)

Count what the last sprint closed (issues closed with `sprint:current` in the last 7 days). Propose a next sprint of **one goal plus 2 to 3 smaller items**, adjusted to that count. Count Chris's hands-on steps (server commands, settings, secrets, merges) as load too: list them so he can plan his time. Put deadline items in the sprint first (security fixes, a dated cutover).

## 8. Report

End with a short report, in the chat when someone is present, or as a comment on the "Nightly status" issue when unattended:

| Issue | State | What changed / what's needed |
|---|---|---|
| #N | Ready / Needs Chris / Split / Blocked / Propose close | one line |

Then: the proposed next sprint (goal plus items), Chris's hands-on steps, and the open questions.

## Never

- Write "@claude" in an issue body or comment, or assign an issue. Either one starts a run.
- Close, merge, delete, or remove `sprint:current`.
- Change a dated decision, or decide a product question.
- Weaken a security, audit, privacy or test requirement to make a ticket smaller.
- Add work Chris didn't ask for. File it as a new issue, without `sprint:next`, and mention it in the report.

Every comment and issue Claude writes ends with:

```

---
_Generated by [Claude Code](https://claude.ai/code)_
```

## This repo
- **Issue form:** `.github/ISSUE_TEMPLATE/story.yml` (Problem, Where it shows up, Done when, Don't change, Test plan, Blocked by, Size, Risk, Notes for Claude) and `bug.yml`.
- **Order:** only the current milestone (phases: https://github.com/liljoker919/myhomepour/milestones). An issue outside it isn't Ready for a sprint, however complete it is.
- **Done when must respect the Rules in CLAUDE.md:** household scoping (reads scope to the user's households, creates stamp `request.household`), never delete bottles, fill is derived from `remaining_ml`, and status and fill changes go through `inventory/rules.py`. Name the household-scoping test in the Test plan for any new view or form.
- **Pages:** every page works as a plain GET without JavaScript, and htmx partials follow the `_*.html` pattern. Say so in Done when for UI tickets.
- **Go-live:** issues that need the production server wait on #77 (`blocked`).
- **Public repo:** never put real inventory data in an issue.

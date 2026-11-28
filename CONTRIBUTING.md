# Contributing to Runns

## Branches

- `main` is production. Render and Vercel deploy it on every push. It only receives pull requests from `dev` (enforced by `pr-target-check`).
- `dev` is the default branch, created from `main`. All development lands here.
- Build each phase on `feat/phase-N-<name>` from `dev` and open a pull request into `dev`. Smaller fixes use `fix/<topic>` or `chore/<topic>` the same way.
- Pull requests are reviewed and merged by the founder.
- Releasing: open the PR with **base `main`, compare `dev`**. GitHub pre-selects `dev` as the base (it is the default branch), so switch it, use `make promote`, or open https://github.com/Ofektom/runns/compare/main...dev.
- Never merge `main` into `dev`: `dev` is always ahead. After each release, `sync-dev` fast-forwards `dev` onto `main` so GitHub's merge commit doesn't make `main` look ahead. `pr-target-check` fails a PR from `main` into `dev`, and any PR into `main` that is not from `dev`.

## Commits

[Conventional Commits](https://www.conventionalcommits.org/), small and focused:

```
feat(api): add admin user management
fix(web): keep the session after reload
docs: record the hosting decision
chore: bump procrastinate
```

Types: `feat`, `fix`, `docs`, `test`, `refactor`, `chore`, `ci`, `build`, `perf`. Scope is `api`, `web`, `deploy` or a domain (`orders`, `ledger`, …).

## Phases: spec, approval, build, handoff

1. claude.ai writes the phase prompt (`docs/PHASES.md` explains the loop).
2. Claude Code writes `docs/specs/phase-N-<name>.md` from `docs/specs/_TEMPLATE.md` and stops for the founder's approval.
3. After approval, build on the phase branch. Tests come with the code; lint and type checks stay clean; schema changes come with a migration and a downgrade; API changes come with `make types`.
4. Write `docs/handoff/phase-N-handoff.md` from `docs/handoff/_TEMPLATE.md` in the same pull request, with deviations and open decisions listed.
5. Add a line to `docs/CHANGELOG.md`.

`docs/system-design.md` and `docs/wireframes/` are design inputs owned by claude.ai; record proposed changes in the handoff instead of editing them silently.

## Rules that are easy to break

The full list is in `CLAUDE.md`. In short: money is integer kobo; balances change only through ledger journals; webhooks verify signatures, persist, defer a job in the same transaction and return; business numbers live in `settings`/`fee_rules`; secrets only from the environment; the word "escrow" never appears in user-facing copy (`pnpm check:copy`).

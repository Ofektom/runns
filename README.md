# Runns

Runns is a WhatsApp-first open-market shopping and errand delivery service for Uyo, Akwa Ibom State. Customers send a market list on WhatsApp; a verified agent shops Itam or Akpan Andem market and a rider delivers it. Customers need no app and no account, and their money is held safe until they confirm delivery. Agents and riders use the WhatsApp bot or a free mobile web portal; the team runs the day from an admin dashboard.

This repository holds both apps:

| Path | What |
| --- | --- |
| `backend/` | FastAPI API with an in-process Postgres job worker (procrastinate), Python 3.12, uv |
| `web/` | Next.js (App Router, TypeScript): admin dashboard, agent portal, tracking page, landing page |
| `deploy/`, `render.yaml` | How production runs: Render (API), Vercel (web and DNS), Supabase (Postgres + PostGIS), Cloudinary (media), Cloudflare R2 (backups). `docs/runbooks/move-to-vps.md` for the later move |
| `scripts/` | `backup_to_r2.sh`, `restore_from_r2.sh` |
| `docs/` | System design, wireframes, phase plan, specs and handoffs. Start with `docs/README.md` |

## Quick start

Needs Docker, [uv](https://docs.astral.sh/uv/) and Node 22 with corepack (pnpm).

```bash
make setup                      # backend + web dependencies, pre-commit hooks
printf 'OWNER_EMAIL=you@example.com\nOWNER_PASSWORD=choose-12-plus-chars\n' > backend/.env
# local values come from docker-compose.yml; backend/.env only needs the owner for `make seed`
make up                         # postgres+postgis (port 5433), seaweedfs (S3), api (+worker), web
make migrate
make seed                       # prints the owner's TOTP enrolment URI once
```

Then open http://localhost:3000/admin/sign-in, sign in with the owner email and password, and enter the code from your authenticator app. The API docs are at http://localhost:8000/docs.

| Command | Does |
| --- | --- |
| `make test` | Backend tests (against the compose database) and web smoke tests |
| `make lint` | ruff, mypy --strict, eslint, tsc |
| `make types` | Regenerate `backend/openapi.json` and the web API types |
| `make backup` | Stream a database backup to object storage now |
| `make down` | Stop the stack |

`backend/.env.example` lists the live (Render) settings without secrets, ready to paste into Render; the generated secrets live only in the git-ignored `backend/.env.render` and `backend/.env.production`. Render is production (no staging) until a VPS such as Vultr.

On macOS 12, Playwright's bundled Chromium is unsupported: run the web smoke tests with `E2E_CHANNEL=chrome pnpm test:e2e` (uses an installed Google Chrome).

## How work is done

Work happens in phases (`docs/PHASES.md`): a spec is approved before building, each phase is built on `feat/phase-N-<name>` and merged into `dev` by pull request, and `main` (production) only receives pull requests from `dev`. See `CONTRIBUTING.md`.

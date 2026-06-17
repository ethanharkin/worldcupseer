# Deploying worldcupseer to a VPS (so you can use it on holiday)

A small always-on Linux box runs the whole app in Docker; **Tailscale** makes it
reachable from your phone over a private network — no public exposure, no domain,
no login code, no CORS. Nothing here depends on your laptop or home being on.

## Architecture

```
  your phone ──(Tailscale, private)──► VPS
                                        ├─ frontend (Next.js, :3000, localhost-only)
                                        │     └─ proxies /api/* ─► backend
                                        ├─ backend  (FastAPI, internal only)
                                        └─ scheduler (same image; runs the 2 refresh
                                                       jobs on cron via supercronic)
        SQLite DB → host bind mount ./data  (persists, easy to back up)
        Secrets   → host .env (never baked into an image)
```

Only the frontend port is published, and only to `127.0.0.1`. Tailscale is the
sole way in.

---

## 0. Prerequisites

- A VPS: **Ubuntu 24.04, amd64, ≥ 4 GB RAM** recommended (the Python data stack
  loads in two containers; 2 GB can work but is tight). Hetzner CX22 (~€4.5/mo)
  or a DigitalOcean/Vultr equivalent are fine.
- A free **Tailscale** account (https://tailscale.com) and the Tailscale app on
  your phone.
- Your existing API keys (already in your local `.env`).

---

## 1. Provision the VPS and log in

Create the server, then from your machine:

```bash
ssh root@YOUR_VPS_IP
```

(Use a non-root sudo user if you prefer; prefix the docker commands with `sudo`.)

## 2. Install Docker

```bash
curl -fsSL https://get.docker.com | sh
docker --version && docker compose version
```

## 3. Install Tailscale on the VPS

```bash
curl -fsSL https://tailscale.com/install.sh | sh
tailscale up        # opens a login URL — authenticate with your account
```

In the Tailscale **admin console → Settings → Features**, enable **HTTPS
Certificates** and **MagicDNS** (needed for the `https://…ts.net` URL in step 8).

## 4. Get the code onto the VPS

```bash
git clone <YOUR_REPO_URL> worldcupseer   # or: scp -r the project up
cd worldcupseer
```

## 5. Configure secrets (`.env`)

Create `.env` in the repo root with your real keys. Easiest is to copy your local
one up (run this on your **local** machine):

```bash
scp .env root@YOUR_VPS_IP:~/worldcupseer/.env
```

…or on the VPS: `cp .env.example .env` then edit in your `API_FOOTBALL_KEY`,
`ODDS_API_KEY`, `ANTHROPIC_API_KEY`, etc. (`DATABASE_URL`, ports and
`NEXT_PUBLIC_API_BASE` from `.env` are ignored in the container — compose sets the
right values — so you only need the keys/budgets/staking settings.)

## 6. Bring your data across (keep your history + bets)

The DB lives on a host bind mount at `./data`. Copy your current SQLite file up so
you keep all ingested data, bets and CLV (run on your **local** machine):

```bash
ssh root@YOUR_VPS_IP "mkdir -p ~/worldcupseer/data"
scp data/worldcupseer.db root@YOUR_VPS_IP:~/worldcupseer/data/worldcupseer.db
```

(Starting fresh instead? Skip this — the schema is created on first boot, then run
the one-off ingests in step 9's note.)

## 7. Build and start everything

```bash
cd ~/worldcupseer
docker compose up -d --build      # first build is slow (compiles the data stack)
docker compose ps                 # backend healthy, scheduler + frontend up
```

Quick internal check:

```bash
curl -fsS localhost:3000 >/dev/null && echo "frontend OK"
docker compose exec backend curl -fsS localhost:8000/health
```

> First-time-only ingests (only if you started with an empty DB): the group draw
> and Elo aren't in the 30-min cron because they rarely change —
> `docker compose exec backend python cli.py groups` and
> `... python cli.py elo` (and `... team-form`). If you copied your DB in step 6,
> these are already present.

## 8. Expose it on your tailnet (private HTTPS)

```bash
tailscale serve --bg 3000
tailscale serve status      # shows the https://<machine>.<tailnet>.ts.net URL
```

This serves the app over HTTPS to **your devices only**. Do **not** use
`tailscale funnel` — that would make it public.

## 9. Use it from your phone

1. Install **Tailscale** on your phone and sign in with the same account.
2. Open the `https://<machine>.<tailnet>.ts.net` URL from step 8.

That's it — the bracket, boards and edges work as on your desktop (the UI is a bit
cramped on a phone but fully functional).

---

## Day-to-day

```bash
docker compose logs -f scheduler     # watch the refresh jobs (every 15/30 min)
docker compose logs -f backend       # API logs
docker compose restart               # restart everything
docker compose pull && docker compose up -d --build   # after a git pull
```

**Back up the DB** (it's just one file):
```bash
cp ~/worldcupseer/data/worldcupseer.db ~/worldcupseer.db.bak
```

---

## Important notes

- **Turn off your local Windows scheduled tasks** (or just leave the laptop off)
  while the VPS is live. Otherwise two instances ingest with the same API keys —
  doubling budget spend — and your laptop's DB diverges from the cloud one (the
  cloud is now the source of truth). Re-enable them when you're back if you want to
  go local again, after copying the cloud DB back down.
- **API budgets** keep being spent by the cloud cron exactly as they are now
  (`API_FOOTBALL_DAILY_BUDGET` / `ODDS_API_DAILY_BUDGET` from `.env` still apply,
  tracked in the cloud DB).
- **Times are UTC** in the container, so the cron lines run on UTC — fine for the
  every-15/30-min cadence.
- **Security:** the app still has no in-app login, but it's only reachable over
  your private tailnet, so that's acceptable for single-user use. Keep `.env` off
  git (it already is) and never run `tailscale funnel`.
- **Cost:** ~€4.5–7/mo for the VPS; Tailscale is free for personal use.

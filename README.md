![DiscoStream Logo](./resources/header.svg)

A lightweight, self-hosted tool that automatically records Twitch streams and packages them into browser-friendly `.mp4` files. Manage streamers, schedule recording windows, and trigger one-off "record next live" captures — all from a clean web dashboard.

![FastAPI](https://img.shields.io/badge/FastAPI-0.110-009688)
![Python](https://img.shields.io/badge/Python-3.11-3776AB)
![Docker](https://img.shields.io/badge/Docker-ready-2496ED)

## ✨ Features

- **Automated 720p capture** — records Twitch streams via [Streamlink](https://streamlink.github.io/) with a smart quality fallback cascade (`720p → best → worst`).
- **FFmpeg remuxing** — packages the captured transport stream into a `.mp4` with `+faststart` for instant browser playback.
- **Scheduled recording windows** — set per-streamer day-of-week and time ranges (e.g. Mon–Fri 18:00–20:00); streams that go live inside a window are captured automatically.
- **Recordings browser** — expand any streamer to see every recorded stream with date, stream name, duration, and file size, plus one-click **Download** and **Delete** buttons.
- **Soft-delete with purge** — deleting a recording removes it from your library immediately, while the file is kept on disk for a 24-hour grace period before a background job permanently removes it (accidental deletes are recoverable from disk).
- **"Record Next Live" override** — one-click flag to record the next time a channel goes live, regardless of schedule.
- **Twitch OAuth support** — optionally store an OAuth token to record subscriber/Turbo-only streams.
- **Live status polling** — checks every 60 seconds whether any monitored channel is live and reacts instantly.
- **Web dashboard** — register/remove streamers, manage schedules, and see live status at a glance, built with Tailwind CSS + Alpine.js.
- **Persistent storage** — all state kept in SQLite, survives restarts and container rebuilds.
- **Docker ready** — run it in one command with pre-configured timezone and volume mounts.

## 🚀 Quick Start with Docker

### Prerequisites

- Docker and Docker Compose
- The image includes headless Chromium for Twitch client-integrity checks. The build verifies that Streamlink can launch it without contacting Twitch.

The default Docker setup runs Chromium under a dedicated unprivileged account with its internal sandbox disabled (`--no-sandbox`) because Docker restricts namespace creation. Keep the container isolated and use this browser only for Streamlink. The app retains its existing permissions on the database and recordings.
- [FFmpeg](https://ffmpeg.org/) is installed **inside the container automatically** — nothing to install on the host.

### 1. Clone and configure

```bash
git clone https://github.com/your-username/DiscoStream.git
cd DiscoStream
```

### 2. Adjust `docker-compose.yml`

Set your local timezone and the host directory where recordings should land:

```yaml
services:
  disco-stream:
    environment:
      - TZ=America/Los_Angeles   # <-- your timezone
    volumes:
      - ./data:/data             # SQLite database + runtime state
      - /home/you/recordings:/recordings   # <-- your recordings folder
```

### 3. Run it

```bash
docker compose up -d --build
```

Open [http://localhost:8000](http://localhost:8000), add a few streamers, and start archiving.

To repeat the offline browser check in a running container, run `docker compose exec disco-stream python /app/check_browser.py`. A successful check prints the headless Chromium user agent. Twitch can still reject a playback request independently of browser startup.

## 🛠 Manual Setup (without Docker)

### Prerequisites

- Python 3.11+
- [FFmpeg](https://ffmpeg.org/) on your `PATH`
- [Streamlink](https://streamlink.github.io/) (installed via pip)

### Install and run

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

export RECORDINGS_DIR=/path/to/recordings
export DATABASE_DIR=/path/to/data

uvicorn app.main:app --host 0.0.0.0 --port 8000
```

## 🧠 How It Works

```
┌──────────────┐     ┌──────────────┐     ┌──────────────┐
│  Web Dashboard │────▶│   Scheduler  │────▶│  Capture Engine │
│  (FastAPI + Jinja)  │   (APScheduler,   │   (Streamlink →  │
└──────────────┘     │    polls 60s)  │   │    FFmpeg)      │
                     └──────────────┘     └───────┬────────┘
                        │  SQLite (streamers,      │
                        │  schedules, settings)    ▼
                     └──────────────┘     ┌──────────────────┐
                                          │ /recordings/<user>│
                                          │  YYYY-MM-DD_<title>.mp4 │
                                          └──────────────────┘
```

1. **Scheduler** polls every 60 seconds, checking each registered streamer's live status via Streamlink.
2. If a channel is live **and** either a schedule window matches or the "Record Next Live" flag is set, a capture thread starts.
3. The **capture engine** records the stream to a temporary `.ts` file, then FFmpeg remuxes it (stream copy — no re-encode, no quality loss) into a `.mp4` with `+faststart`.
4. Recordings land in `/recordings/<username>/YYYY-MM-DD_<title>.mp4` and are indexed in SQLite (duration via ffprobe) so the dashboard can list and download them on demand.
5. A background **purge job** runs hourly, permanently removing any recording that was soft-deleted more than 24 hours ago.

### Recording file layout

```
recordings/
└── shroud/
    ├── 2026-08-03_The_Great_Grind.mp4
    └── 2026-08-04_Pubg_Wins.mp4
```

## 📁 Project Structure

```
DiscoStream/
├── app/
│   ├── main.py            # FastAPI app + routes
│   ├── scheduler.py       # APScheduler polling + trigger logic
│   ├── capture_engine.py  # Streamlink capture + FFmpeg remux pipeline
│   ├── db.py              # SQLite helpers (streamers, schedules, settings, recordings)
│   └── templates/
│       ├── index.html     # Dashboard UI (Tailwind + Alpine.js)
│       └── favicon.svg    # Browser tab icon
├── resources/             # Repo assets (README header image)
├── data/                  # SQLite database (persisted via volume)
├── docker-compose.yml
├── Dockerfile             # python:3.11-slim + FFmpeg
└── requirements.txt
```

## 🔑 Optional: Twitch OAuth Token

To record subscriber/Turbo-only streams, paste your OAuth token in the dashboard's *Twitch OAuth Authentication* section. It's stored in SQLite and injected into every Streamlink request as an `Authorization: OAuth <token>` header.

> Generate a token at https://twitchtokengenerator.com/ or via the Twitch API. Keep it private — it grants access to your account.

## ⚙️ Configuration

| Environment Variable | Default        | Description                                   |
|----------------------|----------------|-----------------------------------------------|
| `RECORDINGS_DIR`     | `/recordings`  | Root output directory for completed `.mp4`s   |
| `DATABASE_DIR`       | `/data`        | Directory holding the SQLite database (`app.db`) |
| `TZ`                 | —              | Timezone used for scheduling (set in compose) |

## 🧰 Tech Stack

- **[FastAPI](https://fastapi.tiangolo.com/)** + **Jinja2** — API and web dashboard
- **[Streamlink](https://streamlink.github.io/)** — stream capture and live-status checks
- **[FFmpeg](https://ffmpeg.org/)** — `.ts → .mp4` remuxing
- **[APScheduler](https://apscheduler.readthedocs.io/)** — background polling and scheduling
- **SQLite** — persistent storage
- **Tailwind CSS + Alpine.js** — dashboard UI
- **Docker / Docker Compose** — one-command deployment

## 🗺 Roadmap

- [ ] Support non-Twitch platforms (YouTube, Kick) via Streamlink's plugin system
- [x] Recording file browser in the dashboard
- [ ] Recover/restore recordings during the soft-delete grace period
- [ ] VOD/segment cleanup and retention policies
- [ ] Webhook/discord notifications when recordings complete
- [ ] Per-streamer quality settings

## 📄 License

This project is for personal archiving use. Ensure you comply with each platform's Terms of Service regarding stream recording.

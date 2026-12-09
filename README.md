# telegram-pdf-link-bot

A small Telegram bot that turns a file you send it into a public download link. One container runs a Kurigram (MTProto) bot and a FastAPI download site in the same process, with SQLite and the files on one disk.

```
you ──file──▶ bot ──▶ /data/files/<token>.pdf
                      /data/pdfbot.db   (token → name, size, owner, expiry)
                            │
                            ▼
        https://your-app.example/f/<token>             download page
        https://your-app.example/f/<token>/download    the file (Range ok)
```

## What it does

Send the bot a document as a **file** and it answers with a link. Anyone holding the link can open a small download page and get the file, no account needed.

## Features

- **Up to 2 GB per file.** The bot speaks MTProto, so it is not limited to the 20 MB the cloud Bot API allows for `getFile`.
- **Links that expire.** `DEFAULT_TTL_HOURS` defaults to 168 (7 days). Set it to `0` for links that never expire. A cleanup loop removes expired rows and their bytes every 10 minutes.
- **`/files` and `/delete`.** Users can list their own links with the time left, and delete one. A deleted link stops working immediately.
- **Per-user limits.** One upload at a time per user, 30 uploads per hour, plus an optional allow-list of Telegram user ids.
- **Quiet after a restart.** Updates older than 10 minutes are ignored, so a redeploy does not make the bot answer a backlog of old messages.
- **Private by default.** The download page sends `noindex`, has no listing, and the download response is served with a locked-down CSP. Only the person with the link can find the file.
- **Small surface.** Three runtime dependencies, SQLite for metadata, bytes on disk, one Dockerfile.

The bot's chat replies are in Egyptian Arabic. All of the strings are in `app/bot.py` if you want another language.

## How a link looks

The bot replies in the chat:

```
✅ جاهز
📄 lecture-3.pdf · 4.2 MB
🔗 https://your-app.fly.dev/f/8Kq2rTb0xVn4mQpA
بينتهي بعد 7 أيام
```

And the link opens a page with the file name, its size, the expiry time, and a Download button. There is nothing else on it: no listing, no sign-in, no index.

## Limits worth knowing

- **2 GB per file.** That is MTProto's ceiling for bots. 4 GB needs a premium user account, which a bot is not.
- **7-day links by default.** Change `DEFAULT_TTL_HOURS`, or set `0` to keep files forever.
- **Disk grows with use.** Every stored file sits on `DATA_DIR` until it expires or is deleted. Size the volume for the largest files you expect times how many stay inside the TTL window.
- **Links are public.** Anyone with a link can download. There is no password, and no revocation beyond `/delete`.
- **One session.** Run a single instance per bot token. Two instances polling the same bot race for updates.

## Quick start

You need a bot token and MTProto application credentials. A bot token alone cannot open an MTProto session.

1. Talk to [@BotFather](https://t.me/BotFather), run `/newbot`, and copy the token.
2. Open <https://my.telegram.org> → API development tools and copy `API_ID` and `API_HASH`.

Then:

```sh
git clone https://github.com/<you>/telegram-pdf-link-bot.git
cd telegram-pdf-link-bot

python3.13 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env          # fill in BOT_TOKEN, API_ID, API_HASH
export $(grep -v '^#' .env | xargs)

export DATA_DIR=./data BASE_URL=http://localhost:8080
python -m app.main
```

Open `http://localhost:8080/healthz`, send the bot a PDF, and it answers with a link.

### Environment variables

Everything comes from the environment. `.env.example` lists the same names with comments.

| variable | default | meaning |
| --- | --- | --- |
| `BOT_TOKEN` | required | from [@BotFather](https://t.me/BotFather) |
| `API_ID` | required | from my.telegram.org |
| `API_HASH` | required | from my.telegram.org |
| `BASE_URL` | `https://$FLY_APP_NAME.fly.dev`, else `http://localhost:$PORT` | prefix of the links the bot sends |
| `DATA_DIR` | `/data` | SQLite database, uploaded files, and the MTProto session |
| `PORT` | `8080` | web port |
| `DEFAULT_TTL_HOURS` | `168` | link lifetime in hours, `0` = never expire |
| `MAX_FILE_MB` | `2000` | upload cap in MB, hard ceiling 2000 |
| `ALLOWED_USER_IDS` | empty (anyone) | comma-separated Telegram user ids allowed to use the bot |

### Tests

No token, no network:

```sh
pip install httpx
python tests/smoke.py
```

The smoke test covers the routes, `Range` requests, expiry, owner-only delete, and that the bot's handlers wire up.

## Deploy on Fly.io

`fly.toml` is set up for one always-on machine and one volume. A polling bot has to stay awake, so autostop is off.

```sh
fly apps create your-app-name        # then set it in fly.toml
fly volumes create data --size 3 --region cdg -a your-app-name
fly secrets set BOT_TOKEN=... API_ID=... API_HASH=... -a your-app-name --stage
fly deploy -a your-app-name
fly logs -a your-app-name            # wait for "bot @name up; links at ..."
```

Anything else works too, as long as one process stays up and `DATA_DIR` survives restarts. Without a persistent disk the database and the files go away with the container.

## Bot commands

| command | what it does |
| --- | --- |
| `/start` | short help: send a file as a **file**, not as a photo or video |
| `/files` | your links with their expiry and the `/delete` command for each |
| `/delete <token>` | delete a file you own; the link stops working at once |

Any other message gets a short hint, and photos or videos get a note to send the document as a file instead.

## Why MTProto instead of the Bot API

The cloud Bot API refuses `getFile` above 20 MB. Speaking MTProto, which is what [Kurigram](https://github.com/Kurigram/kurigram) does, raises a bot's download ceiling to 2 GB. That is the whole reason for the dependency. If 20 MB is enough for you, an `aiogram` version is smaller and needs no `API_ID`/`API_HASH`.

## Layout

```
app/config.py    settings from the environment
app/store.py     SQLite rows and files on disk, TTL expiry
app/web.py       /healthz, /, /f/<token>, /f/<token>/download
app/bot.py       handlers: /start, /files, /delete, documents
app/main.py      uvicorn and the Kurigram client in one event loop
tests/smoke.py   offline tests: routes, Range, expiry, delete, handler wiring
Dockerfile       python:3.13-slim, runs as an unprivileged user
fly.toml         one machine, one volume, health check on /healthz
```

## License

No license file yet. Add one if you want others to reuse the code.

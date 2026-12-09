"""Public web side: the download page and the download itself."""

import html
import os
from datetime import datetime, timezone

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse

from .store import TOKEN_RE, FileRow, Store, human_size

NOINDEX = {"X-Robots-Tag": "noindex, nofollow"}

CSS = """
:root{color-scheme:light dark;--bg:#f6f7f9;--card:#fff;--ink:#15181d;--muted:#666f7a;--line:#e3e6ea;--accent:#1f6feb}
@media (prefers-color-scheme:dark){:root{--bg:#101317;--card:#181c22;--ink:#eef1f5;--muted:#9aa4b0;--line:#272d35;--accent:#4c8dff}}
*{box-sizing:border-box}
body{margin:0;min-height:100vh;display:grid;place-items:center;padding:24px;
  background:var(--bg);color:var(--ink);
  font:16px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,"Helvetica Neue",Arial,sans-serif}
.card{width:100%;max-width:440px;background:var(--card);border:1px solid var(--line);
  border-radius:16px;padding:28px 24px;text-align:center}
.badge{display:inline-block;font-size:12px;font-weight:600;letter-spacing:.06em;text-transform:uppercase;
  color:var(--accent);border:1px solid var(--line);border-radius:999px;padding:4px 10px;margin-bottom:18px}
h1{font-size:19px;line-height:1.35;margin:0 0 8px;word-break:break-word}
p{margin:0;color:var(--muted);font-size:14px}
.meta{margin-top:6px;font-variant-numeric:tabular-nums}
.btn{display:block;margin:22px 0 0;padding:14px 18px;border-radius:12px;background:var(--accent);
  color:#fff;text-decoration:none;font-weight:600}
.btn:active{opacity:.85}
.foot{margin-top:18px;font-size:12px;color:var(--muted)}
"""


def _when(ts: int) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%d %b %Y, %H:%M UTC")


def render_page(row: FileRow) -> str:
    name = html.escape(row.name)
    expiry = (
        f"expires {_when(row.expires_at)}"
        if row.expires_at
        else "no expiry"
    )
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex,nofollow">
<title>{name}</title>
<style>{CSS}</style>
</head>
<body>
<main class="card">
  <span class="badge">Shared file</span>
  <h1 dir="auto">{name}</h1>
  <p class="meta">{human_size(row.size)} &middot; {expiry}</p>
  <a class="btn" href="/f/{row.token}/download">Download</a>
  <p class="foot">Anyone with this link can download the file.</p>
</main>
</body>
</html>"""


def render_landing() -> str:
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex,nofollow">
<title>File link</title>
<style>{CSS}</style>
</head>
<body>
<main class="card">
  <span class="badge">File link</span>
  <h1>Nothing to see here</h1>
  <p>This server hands out download links for files sent to a Telegram bot.</p>
</main>
</body>
</html>"""


def render_missing() -> str:
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex,nofollow">
<title>Link not found</title>
<style>{CSS}</style>
</head>
<body>
<main class="card">
  <span class="badge">Not found</span>
  <h1>This link is gone</h1>
  <p>The file expired, was deleted, or the link was never valid.</p>
</main>
</body>
</html>"""


def create_app(store: Store) -> FastAPI:
    app = FastAPI(
        title="PDF link bot",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )

    def lookup(token: str) -> FileRow:
        row = store.get(token) if TOKEN_RE.match(token) else None
        if row is None or row.expired():
            raise HTTPException(status_code=404)
        return row

    @app.get("/healthz")
    async def healthz() -> dict:
        return {"status": "ok"}

    @app.get("/", response_class=HTMLResponse)
    async def landing(request: Request) -> HTMLResponse:
        return HTMLResponse(render_landing(), headers=NOINDEX)

    @app.get("/f/{token}", response_class=HTMLResponse)
    async def file_page(token: str, request: Request) -> HTMLResponse:
        try:
            row = lookup(token)
        except HTTPException:
            return HTMLResponse(render_missing(), status_code=404, headers=NOINDEX)
        return HTMLResponse(render_page(row), headers=NOINDEX)

    @app.get("/f/{token}/download")
    async def download(token: str) -> FileResponse:
        row = lookup(token)
        path = store.path_for(row)
        if not os.path.isfile(path):
            raise HTTPException(status_code=404)
        return FileResponse(
            path,
            media_type=row.mime or "application/octet-stream",
            filename=row.name,
            headers={
                **NOINDEX,
                "Cache-Control": "private, no-cache",
                "Content-Security-Policy": "default-src 'none'; sandbox",
            },
        )

    return app

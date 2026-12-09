"""Local smoke test: no Telegram, no network. Run: python tests/smoke.py"""

import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi.testclient import TestClient  # noqa: E402

from app.store import Store  # noqa: E402
from app.web import create_app  # noqa: E402

PAYLOAD = b"%PDF-1.4\n" + b"x" * 5000 + b"\n%%EOF\n"


def main() -> int:
    data_dir = tempfile.mkdtemp(prefix="pdfbot-test-")
    store = Store(data_dir)
    client = TestClient(create_app(store))

    assert client.get("/healthz").json() == {"status": "ok"}, "healthz"
    assert client.get("/").status_code == 200, "landing"

    row = store.add(
        name="محاضرة 3 - الأنسجة.pdf",
        ext=".pdf",
        size=len(PAYLOAD),
        mime="application/pdf",
        user_id=42,
        chat_id=42,
        ttl_seconds=3600,
    )
    with open(store.path_for(row), "wb") as fh:
        fh.write(PAYLOAD)

    page = client.get(f"/f/{row.token}")
    assert page.status_code == 200, page.status_code
    assert "noindex" in page.headers.get("x-robots-tag", ""), "noindex header"
    assert "pdf" in page.text.lower(), "page mentions the file"

    dl = client.get(f"/f/{row.token}/download")
    assert dl.status_code == 200, dl.status_code
    assert dl.content == PAYLOAD, "download bytes match"
    assert dl.headers["content-type"].startswith("application/pdf"), dl.headers["content-type"]
    cd = dl.headers["content-disposition"]
    assert "attachment" in cd, cd
    assert "filename*=utf-8''" in cd.lower(), cd  # non-ASCII name survives

    part = client.get(f"/f/{row.token}/download", headers={"Range": "bytes=0-99"})
    assert part.status_code == 206, f"range status {part.status_code}"
    assert len(part.content) == 100, f"range length {len(part.content)}"
    assert part.headers["content-range"] == f"bytes 0-99/{len(PAYLOAD)}", part.headers

    assert client.get("/f/doesnotexistatall").status_code == 404
    assert client.get("/f/../etc/passwd").status_code == 404
    assert client.get(f"/f/{row.token}/download/../../etc/passwd").status_code == 404

    # another user cannot delete it
    assert store.delete_owned(row.token, 999) is None
    assert store.get(row.token) is not None

    # expiry hides it and cleans it up
    store._db.execute(
        "UPDATE files SET expires_at = ? WHERE token = ?", (int(time.time()) - 5, row.token)
    )
    store._db.commit()
    assert client.get(f"/f/{row.token}").status_code == 404, "expired link hidden"
    assert store.expire() == 1, "expire deletes the row"
    assert not os.path.exists(store.path_for(row)), "expire deletes the bytes"

    # owner delete works
    row2 = store.add(
        name="x.pdf", ext=".pdf", size=10, mime="application/pdf",
        user_id=7, chat_id=7, ttl_seconds=0,
    )
    open(store.path_for(row2), "wb").write(b"0123456789")
    assert store.delete_owned(row2.token, 7) is not None
    assert store.get(row2.token) is None

    # the bot module builds without touching the network
    from app import bot as bot_mod
    from app.config import Config

    cfg = Config(
        bot_token="123:TEST", api_id=6, api_hash="0" * 32,
        base_url="http://localhost:8080", data_dir=data_dir,
        port=8080, default_ttl_hours=168, max_file_mb=1900, allowed_user_ids=frozenset(),
    )
    tg_client = bot_mod.build(cfg, store)
    handlers = sum(len(v) for v in tg_client.dispatcher.groups.values())
    assert handlers == 6, f"expected 6 handlers, got {handlers}"

    print("ok: web routes, range requests, expiry, delete, bot wiring")
    print("data dir:", data_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

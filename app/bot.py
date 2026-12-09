"""Telegram side: take a document, hand back a link.

MTProto through Kurigram (the Pyrogram fork), so files up to ~2 GB work
instead of the 20 MB the cloud Bot API allows.
"""

import asyncio
import html
import logging
import os
import time
from collections import deque
from datetime import datetime, timezone

from pyrogram import Client, filters
from pyrogram.enums import ParseMode
from pyrogram.handlers import MessageHandler
from pyrogram.types import BotCommand, Message

from .config import Config
from .store import FileRow, Store, human_size

log = logging.getLogger(__name__)

# One upload at a time per user, and a ceiling per hour.
_per_user_locks: dict[int, asyncio.Lock] = {}
_recent: dict[int, deque[float]] = {}
UPLOADS_PER_HOUR = 30

# Updates older than this are leftovers from before the bot was running
# (a dead webhook, a redeploy). Answering them would spam the chat.
STALE_SECONDS = 600


def _lock_for(user_id: int) -> asyncio.Lock:
    lock = _per_user_locks.get(user_id)
    if lock is None:
        lock = asyncio.Lock()
        _per_user_locks[user_id] = lock
    return lock


def _allowed(uid: int, cfg: Config) -> bool:
    return not cfg.allowed_user_ids or uid in cfg.allowed_user_ids


def _over_rate(uid: int) -> bool:
    now = time.time()
    q = _recent.setdefault(uid, deque())
    while q and now - q[0] > 3600:
        q.popleft()
    if len(q) >= UPLOADS_PER_HOUR:
        return True
    q.append(now)
    return False


def _stale(message: Message) -> bool:
    stamp = getattr(message, "date", None)
    if stamp is None:
        return False
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - stamp).total_seconds() > STALE_SECONDS


def _ar_after(n: int, one: str, two: str, few: str, many: str) -> str:
    if n == 1:
        return f"بعد {one}"
    if n == 2:
        return f"بعد {two}"
    if 3 <= n <= 10:
        return f"بعد {n} {few}"
    return f"بعد {n} {many}"


def _expiry_line(row: FileRow) -> str:
    if row.expires_at is None:
        return "مش هينتهي"
    left = max(0, row.expires_at - int(time.time()))
    if left >= 86400:
        return "بينتهي " + _ar_after(left // 86400, "يوم", "يومين", "أيام", "يوم")
    if left >= 3600:
        return "بينتهي " + _ar_after(left // 3600, "ساعة", "ساعتين", "ساعات", "ساعة")
    return "بينتهي " + _ar_after(max(1, left // 60), "دقيقة", "دقيقتين", "دقايق", "دقيقة")


def _link(cfg: Config, token: str) -> str:
    return f"{cfg.base_url}/f/{token}"


BOT_COMMANDS = [
    BotCommand("start", "ابدأ"),
    BotCommand("files", "ملفاتك وروابطها"),
    BotCommand("delete", "امسح ملف"),
]


def build(cfg: Config, store: Store) -> Client:
    workdir = os.path.join(cfg.data_dir, "session")
    os.makedirs(workdir, exist_ok=True)

    client = Client(
        name="pdfbot",
        api_id=cfg.api_id,
        api_hash=cfg.api_hash,
        bot_token=cfg.bot_token,
        workdir=workdir,
        parse_mode=ParseMode.HTML,
        sleep_threshold=30,
    )

    async def on_start(client: Client, message: Message) -> None:
        if _stale(message):
            return
        if not _allowed(message.from_user.id, cfg):
            await message.reply_text("البوت ده مش متاح لك.")
            return
        await message.reply_text(
            "ابعتلي ملف PDF كـ <b>file</b> وأنا أعملك رابط تحميل تبعته لأي حد.\n\n"
            "/files — ملفاتك والروابط\n"
            "/delete — تمسح ملف"
        )

    async def on_files(client: Client, message: Message) -> None:
        if _stale(message):
            return
        rows = store.list_user(message.from_user.id)
        if not rows:
            await message.reply_text("مفيش ملفات عندك لسه. ابعتلي PDF.")
            return
        lines = [f"عندك <b>{len(rows)}</b> ملف:"]
        for row in rows:
            state = "منتهي" if row.expired() else _expiry_line(row)
            lines.append(
                f"\n📄 <code>{html.escape(row.name)}</code>\n"
                f"{_link(cfg, row.token)}\n"
                f"<i>{state}</i> · <code>/delete {row.token}</code>"
            )
        await message.reply_text("\n".join(lines))

    async def on_delete(client: Client, message: Message) -> None:
        if _stale(message):
            return
        parts = (message.text or "").split(maxsplit=1)
        token = parts[1].strip() if len(parts) > 1 else ""
        if not token:
            await message.reply_text("اكتب: <code>/delete TOKEN</code> — التوكن في /files")
            return
        row = store.delete_owned(token, message.from_user.id)
        if row is None:
            await message.reply_text("مالقيتش ملف بالتوكن ده عندك.")
            return
        await message.reply_text(
            f"اتحذف: <code>{html.escape(row.name)}</code>، والرابط بقى مش شغال."
        )

    async def on_document(client: Client, message: Message) -> None:
        if _stale(message):
            return
        uid = message.from_user.id
        if not _allowed(uid, cfg):
            await message.reply_text("البوت ده مش متاح لك.")
            return

        doc = message.document
        size = doc.file_size or 0
        name = (doc.file_name or f"file_{doc.file_unique_id}").strip()
        ext = os.path.splitext(name)[1].lower()[:12]
        if not ext or not ext.replace(".", "").isalnum():
            ext = ""

        if size and size > cfg.max_file_mb * 1024 * 1024:
            await message.reply_text(
                f"الملف {human_size(size)}، والحد الأقصى {cfg.max_file_mb} ميجا.\n"
                "لو الملف أكبر، اقسمه الأول."
            )
            return

        if _over_rate(uid):
            await message.reply_text("رفعت ملفات كتير في آخر ساعة. جرّب تاني بعد شوية.")
            return

        status = await message.reply_text("⏳ بنزّل الملف…")
        tmp_path = os.path.join(store.tmp_dir, f"{doc.file_unique_id}{ext}")

        async with _lock_for(uid):
            try:
                got = await message.download(file_name=tmp_path)
                if not got or not os.path.exists(tmp_path):
                    raise RuntimeError("download produced no file")
                real_size = os.path.getsize(tmp_path)

                ttl = cfg.default_ttl_hours * 3600
                row = store.add(
                    name=name,
                    ext=ext,
                    size=real_size,
                    mime=doc.mime_type,
                    user_id=uid,
                    chat_id=message.chat.id,
                    ttl_seconds=ttl,
                )
                os.replace(tmp_path, store.path_for(row))
            except Exception:
                log.exception("upload failed")
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass
                await status.edit_text(
                    "مش عرفت أنزّل الملف. جرّب تبعته تاني."
                )
                return

        await status.edit_text(
            f"✅ جاهز\n"
            f"📄 <code>{html.escape(row.name)}</code> · {human_size(row.size)}\n"
            f"🔗 {_link(cfg, row.token)}\n"
            f"<i>{_expiry_line(row)}</i>",
        )

    async def on_other_media(client: Client, message: Message) -> None:
        if _stale(message):
            return
        await message.reply_text(
            "ابعت الملف نفسه كـ <b>file</b> (مش صورة أو فيديو) عشان الرابط يشتغل."
        )

    async def on_anything(client: Client, message: Message) -> None:
        if _stale(message):
            return
        await message.reply_text("ابعتلي ملف PDF كـ file.")

    client.add_handler(
        MessageHandler(
            on_start, filters.command(["start", "help"])
        )
    )
    client.add_handler(
        MessageHandler(on_files, filters.command("files"))
    )
    client.add_handler(
        MessageHandler(on_delete, filters.command("delete"))
    )
    client.add_handler(
        MessageHandler(on_document, filters.document)
    )
    client.add_handler(
        MessageHandler(
            on_other_media,
            filters.photo | filters.video | filters.audio | filters.voice | filters.video_note,
        )
    )
    client.add_handler(MessageHandler(on_anything, filters.all))

    return client

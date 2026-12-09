"""One process: uvicorn serves the links, Kurigram (MTProto) answers Telegram."""

import asyncio
import logging

import uvicorn

from . import bot as bot_mod
from . import config, web
from .store import Store

log = logging.getLogger("pdfbot")


async def _cleanup_loop(store: Store) -> None:
    while True:
        try:
            gone = await asyncio.to_thread(store.expire)
            if gone:
                log.info("expired %s file(s)", gone)
        except Exception:
            log.exception("cleanup failed")
        await asyncio.sleep(600)


async def main() -> None:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    # Kurigram is chatty at INFO; keep our own lines readable.
    logging.getLogger("pyrogram").setLevel(logging.WARNING)

    cfg = config.load()
    if not cfg.bot_token:
        raise SystemExit("BOT_TOKEN is not set")
    if not cfg.api_id or not cfg.api_hash:
        raise SystemExit(
            "API_ID and API_HASH are not set. MTProto needs them; get them from "
            "https://my.telegram.org -> API development tools."
        )

    store = Store(cfg.data_dir)
    app = web.create_app(store)
    client = bot_mod.build(cfg, store)

    server = uvicorn.Server(
        uvicorn.Config(
            app,
            host="0.0.0.0",
            port=cfg.port,
            log_level="info",
            access_log=False,
            # Fly terminates TLS in front of us.
            proxy_headers=True,
            forwarded_allow_ips="*",
        )
    )

    cleaner = asyncio.create_task(_cleanup_loop(store))
    try:
        await client.start()
        me = await client.get_me()
        await client.set_bot_commands(bot_mod.BOT_COMMANDS)
        log.info("bot @%s up; links at %s", me.username, cfg.base_url)
        await server.serve()
    finally:
        cleaner.cancel()
        try:
            await client.stop()
        except Exception:
            pass


if __name__ == "__main__":
    asyncio.run(main())

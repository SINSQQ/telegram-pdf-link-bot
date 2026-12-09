"""Settings, read once from the environment."""

import os
from dataclasses import dataclass

# MTProto (what Kurigram speaks) will hand a bot files up to 2 GB.
MT_DOWNLOAD_CAP_MB = 2000


def _int(name: str, default: int) -> int:
    raw = (os.getenv(name) or "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


@dataclass(frozen=True)
class Config:
    bot_token: str
    api_id: int
    api_hash: str
    base_url: str
    data_dir: str
    port: int
    default_ttl_hours: int
    max_file_mb: int
    allowed_user_ids: frozenset[int]


def load() -> Config:
    app_name = (os.getenv("FLY_APP_NAME") or "").strip()
    port = _int("PORT", 8080)

    base_url = (os.getenv("BASE_URL") or "").strip()
    if not base_url:
        base_url = f"https://{app_name}.fly.dev" if app_name else f"http://localhost:{port}"
    if not base_url.startswith(("http://", "https://")):
        base_url = "https://" + base_url

    allowed = frozenset(
        int(part)
        for part in (os.getenv("ALLOWED_USER_IDS") or "").replace(" ", "").split(",")
        if part.strip().isdigit()
    )

    max_file_mb = _int("MAX_FILE_MB", MT_DOWNLOAD_CAP_MB)
    max_file_mb = max(1, min(max_file_mb, MT_DOWNLOAD_CAP_MB))

    return Config(
        bot_token=(os.getenv("BOT_TOKEN") or "").strip(),
        api_id=_int("API_ID", 0),
        api_hash=(os.getenv("API_HASH") or "").strip(),
        base_url=base_url.rstrip("/"),
        data_dir=(os.getenv("DATA_DIR") or "/data").rstrip("/"),
        port=port,
        default_ttl_hours=max(0, _int("DEFAULT_TTL_HOURS", 168)),
        max_file_mb=max_file_mb,
        allowed_user_ids=allowed,
    )

"""Configuration is loaded explicitly, never during module import."""

import json
from dataclasses import dataclass, field
from ipaddress import ip_address
from pathlib import Path
import re
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent


def camera_url(value: str) -> str:
    value = value.strip()
    if "://" not in value:
        value = "ws://" + value
    try:
        url = urlsplit(value)
        host = url.hostname
        if (url.scheme not in ("ws", "wss") or not host or url.username is not None
                or url.fragment or url.port == 0 or url.netloc.endswith(":")
                or any(c.isspace() for c in value)):
            raise ValueError
        if ":" in host or re.fullmatch(r"[0-9.]+", host):
            ip_address(host)
        elif not all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
                     for label in host.split(".")):
            raise ValueError
    except ValueError:
        raise ValueError("Enter a camera hostname or IP with optional port and path.") from None
    return value


@dataclass(frozen=True)
class Settings:
    camera: str = "ws://esp32.local"
    model_dir: Path = ROOT
    token: str = field(default="", repr=False)
    chat: str = field(default="", repr=False)
    photos: bool = False
    write_key: str = field(default="", repr=False)


def load_settings(path=ROOT / "local_settings.json"):
    if not path.exists():
        return Settings()
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        raise ValueError("Cannot read local_settings.json. Check permissions and JSON syntax.") from None
    if not isinstance(data, dict):
        raise ValueError("local_settings.json must contain a JSON object.")

    def enabled(name):
        value = data.get(name, False)
        if type(value) is not bool:
            raise ValueError(f"{name} must be true or false.")
        return value

    def string(name, default=""):
        value = data.get(name, default)
        if not isinstance(value, str) or not value.strip() or "\x00" in value:
            raise ValueError(f"Set {name} in local_settings.json.")
        return value.strip()

    token = chat = key = ""
    photos = False
    if enabled("telegram_enabled"):
        token = string("telegram_bot_token")
        if not re.fullmatch(r"[0-9]+:[a-zA-Z0-9_-]+", token):
            raise ValueError("Check telegram_bot_token in local_settings.json.")
        chat = string("telegram_chat_id")
        photos = enabled("telegram_photos")
    if enabled("thingspeak_enabled"):
        key = string("thingspeak_write_key")
        if not re.fullmatch(r"[A-Za-z0-9]+", key):
            raise ValueError("Check thingspeak_write_key in local_settings.json.")
    return Settings(camera_url(string("camera_url", Settings.camera)),
                    path.parent / string("model_dir", "."), token, chat, photos, key)

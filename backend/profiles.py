"""TV channel state, favorite channel presets, and Bluetooth payload profiles."""

from __future__ import annotations

import json
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any, Literal

CONFIG_PATH = Path(__file__).resolve().parent.parent / "profiles_config.json"

PayloadFormat = Literal["text", "json", "hex"]

DEFAULT_CHANNELS: dict[int, str] = {
    1: "News 24",
    2: "National Geographic",
    3: "Discovery HD",
    4: "Sports One",
    5: "Premier Sports",
    6: "Cinema Classics",
    7: "Action Movies",
    8: "Sci-Fi Hub",
    9: "Comedy Central",
    10: "Music Hits",
    11: "Kids World",
    12: "Food & Travel",
    14: "Nature 4K",
    18: "Tech & Science",
    24: "World News",
    42: "Documentary+",
    101: "HD Showcase",
    105: "Live Cricket / Football",
}

DEFAULT_FAVORITES: list[dict[str, Any]] = [
    {"channel": 1, "name": "News 24"},
    {"channel": 3, "name": "Discovery HD"},
    {"channel": 4, "name": "Sports One"},
    {"channel": 7, "name": "Action Movies"},
    {"channel": 10, "name": "Music Hits"},
    {"channel": 14, "name": "Nature 4K"},
]

DEFAULT_KEY_MAP: dict[str, str] = {
    "POWER": "KEY_POWER",
    "INPUT": "KEY_SOURCE",
    "MUTE": "KEY_MUTE",
    "CH_UP": "KEY_CHUP",
    "CH_DOWN": "KEY_CHDOWN",
    "VOL_UP": "KEY_VOLUP",
    "VOL_DOWN": "KEY_VOLDOWN",
    "PREV_CH": "KEY_PRECH",
    "INFO": "KEY_INFO",
    "GUIDE": "KEY_GUIDE",
    "UP": "KEY_UP",
    "DOWN": "KEY_DOWN",
    "LEFT": "KEY_LEFT",
    "RIGHT": "KEY_RIGHT",
    "OK": "KEY_ENTER",
    "BACK": "KEY_RETURN",
    "HOME": "KEY_HOME",
    "MENU": "KEY_MENU",
    "EXIT": "KEY_EXIT",
    "REWIND": "KEY_REWIND",
    "PLAY_PAUSE": "KEY_PLAYPAUSE",
    "FAST_FORWARD": "KEY_FF",
    "STOP": "KEY_STOP",
    "RED": "KEY_RED",
    "GREEN": "KEY_GREEN",
    "YELLOW": "KEY_YELLOW",
    "BLUE": "KEY_BLUE",
    "DIGIT_0": "KEY_0",
    "DIGIT_1": "KEY_1",
    "DIGIT_2": "KEY_2",
    "DIGIT_3": "KEY_3",
    "DIGIT_4": "KEY_4",
    "DIGIT_5": "KEY_5",
    "DIGIT_6": "KEY_6",
    "DIGIT_7": "KEY_7",
    "DIGIT_8": "KEY_8",
    "DIGIT_9": "KEY_9",
    "CH_SET": "CH:{channel}",
}

# Known Smart TV BLE advertisement / manufacturer hints
TV_BRAND_HINTS: dict[int, str] = {
    0x0075: "Samsung TV",
    0x00C4: "LG Electronics",
    0x012D: "Sony TV",
    0x00E0: "Google / Android TV",
    0x0171: "Amazon / Fire TV",
    0x038F: "Xiaomi / Mi TV",
}


def detect_tv_brand(name: str | None, manufacturer_ids: list[int] | None = None) -> str | None:
    """Heuristically identify a Smart TV or IR bridge from BLE name or manufacturer ID."""
    lower = (name or "").lower()
    keywords = [
        ("samsung", "Samsung TV"),
        ("lg", "LG webOS TV"),
        ("webos", "LG webOS TV"),
        ("bravia", "Sony Bravia"),
        ("sony", "Sony TV"),
        ("android tv", "Android TV"),
        ("google tv", "Google TV"),
        ("fire tv", "Fire TV"),
        ("roku", "Roku TV"),
        ("hisense", "Hisense TV"),
        ("tcl", "TCL TV"),
        ("mi tv", "Xiaomi Mi TV"),
        ("esp32", "ESP32 IR Bridge"),
        ("ir-bridge", "BT-IR Bridge"),
        ("hc-05", "HC-05 Serial Bridge"),
        ("hc-06", "HC-06 Serial Bridge"),
        ("tv", "Smart TV"),
    ]
    for needle, label in keywords:
        if needle in lower:
            return label
    for m_id in manufacturer_ids or []:
        if m_id in TV_BRAND_HINTS:
            return TV_BRAND_HINTS[m_id]
    return None


@dataclass
class TVState:
    """Tracks virtual/mirrored TV state displayed on the remote's OLED readout."""

    power: bool = True
    channel: int = 3
    previous_channel: int = 1
    volume: int = 24
    muted: bool = False
    input_source: str = "HDMI 1 / TV"
    digit_buffer: str = ""
    channels: dict[int, str] = field(default_factory=lambda: dict(DEFAULT_CHANNELS))

    INPUT_SOURCES = ("HDMI 1 / TV", "HDMI 2", "HDMI 3", "Live TV / Tuner", "USB / Media")

    def channel_name(self, ch: int | None = None) -> str:
        target = self.channel if ch is None else ch
        return self.channels.get(target, f"Channel {target}")

    def apply_command(self, command: str, value: int | None = None) -> dict[str, Any]:
        """Update mirrored TV state for a remote button press and return event metadata."""
        cmd = command.upper().strip()
        info: dict[str, Any] = {"command": cmd, "applied": True}

        if cmd == "POWER":
            self.power = not self.power
            self.digit_buffer = ""
            info["note"] = "TV Powered ON" if self.power else "TV Standby"
            return info

        if not self.power:
            info["applied"] = False
            info["note"] = "TV is in standby (press Power to wake)"
            return info

        if cmd == "CH_UP":
            self.digit_buffer = ""
            self.previous_channel = self.channel
            self.channel = 1 if self.channel >= 999 else self.channel + 1
            info["note"] = f"Channel {self.channel} ({self.channel_name()})"
        elif cmd == "CH_DOWN":
            self.digit_buffer = ""
            self.previous_channel = self.channel
            self.channel = 999 if self.channel <= 1 else self.channel - 1
            info["note"] = f"Channel {self.channel} ({self.channel_name()})"
        elif cmd == "PREV_CH":
            self.digit_buffer = ""
            self.channel, self.previous_channel = self.previous_channel, self.channel
            info["note"] = f"Returned to Channel {self.channel}"
        elif cmd == "CH_SET" and value is not None:
            ch = max(1, min(999, int(value)))
            self.digit_buffer = ""
            if ch != self.channel:
                self.previous_channel = self.channel
                self.channel = ch
            info["note"] = f"Tuned to Channel {self.channel} ({self.channel_name()})"
        elif cmd.startswith("DIGIT_") and len(cmd) == 7 and cmd[-1].isdigit():
            digit = cmd[-1]
            if len(self.digit_buffer) >= 3:
                self.digit_buffer = digit
            else:
                self.digit_buffer += digit
            info["note"] = f"Entering channel: {self.digit_buffer}_"
        elif cmd == "OK" and self.digit_buffer:
            ch = max(1, min(999, int(self.digit_buffer)))
            self.previous_channel = self.channel
            self.channel = ch
            self.digit_buffer = ""
            info["note"] = f"Tuned to Channel {self.channel} ({self.channel_name()})"
        elif cmd == "COMMIT_DIGITS" and self.digit_buffer:
            ch = max(1, min(999, int(self.digit_buffer)))
            self.previous_channel = self.channel
            self.channel = ch
            self.digit_buffer = ""
            info["note"] = f"Auto-tuned to Channel {self.channel} ({self.channel_name()})"
        elif cmd == "VOL_UP":
            self.muted = False
            self.volume = min(100, self.volume + 2)
            info["note"] = f"Volume {self.volume}%"
        elif cmd == "VOL_DOWN":
            self.muted = False
            self.volume = max(0, self.volume - 2)
            info["note"] = f"Volume {self.volume}%"
        elif cmd == "MUTE":
            self.muted = not self.muted
            info["note"] = "Audio Muted" if self.muted else f"Audio Unmuted ({self.volume}%)"
        elif cmd == "INPUT":
            idx = self.INPUT_SOURCES.index(self.input_source) if self.input_source in self.INPUT_SOURCES else 0
            self.input_source = self.INPUT_SOURCES[(idx + 1) % len(self.INPUT_SOURCES)]
            info["note"] = f"Input: {self.input_source}"
        else:
            info["note"] = f"Sent {cmd}"

        return info

    def to_dict(self) -> dict[str, Any]:
        return {
            "power": self.power,
            "channel": self.channel,
            "channel_name": self.channel_name(),
            "previous_channel": self.previous_channel,
            "volume": self.volume,
            "muted": self.muted,
            "input_source": self.input_source,
            "digit_buffer": self.digit_buffer,
        }


@dataclass
class RemoteConfig:
    """Persisted favorite channels and Bluetooth command payload configuration."""

    payload_format: PayloadFormat = "text"
    append_newline: bool = True
    selected_characteristic_uuid: str | None = None
    favorites: list[dict[str, Any]] = field(default_factory=lambda: list(DEFAULT_FAVORITES))
    key_map: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_KEY_MAP))

    @classmethod
    def load(cls, path: Path = CONFIG_PATH) -> "RemoteConfig":
        if not path.exists():
            return cls()
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            cfg = cls()
            if raw.get("payload_format") in ("text", "json", "hex"):
                cfg.payload_format = raw["payload_format"]
            if isinstance(raw.get("append_newline"), bool):
                cfg.append_newline = raw["append_newline"]
            if isinstance(raw.get("selected_characteristic_uuid"), str) or raw.get("selected_characteristic_uuid") is None:
                cfg.selected_characteristic_uuid = raw.get("selected_characteristic_uuid")
            if isinstance(raw.get("favorites"), list) and raw["favorites"]:
                cfg.favorites = raw["favorites"]
            if isinstance(raw.get("key_map"), dict):
                cfg.key_map.update(raw["key_map"])
            return cfg
        except Exception:
            return cls()

    def save(self, path: Path = CONFIG_PATH) -> None:
        path.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")

    def encode_payload(self, command: str, value: int | None = None) -> tuple[bytes, str]:
        """Encode a remote command into raw bytes and a human-readable representation."""
        cmd = command.upper().strip()
        template = self.key_map.get(cmd, cmd)
        if value is not None:
            mapped = template.replace("{channel}", str(value))
        else:
            mapped = template

        if self.payload_format == "hex":
            cleaned = "".join(mapped.split()).replace("0x", "").replace(",", "")
            try:
                raw_bytes = bytes.fromhex(cleaned)
                if not raw_bytes:
                    raise ValueError("Empty hex payload")
                return raw_bytes, raw_bytes.hex(" ").upper()
            except ValueError:
                # Fallback to UTF-8 if user left default text key name in hex mode
                raw_bytes = mapped.encode("utf-8")
                return raw_bytes, raw_bytes.hex(" ").upper()

        if self.payload_format == "json":
            obj: dict[str, Any] = {"command": cmd, "keycode": mapped}
            if value is not None:
                obj["channel"] = int(value)
            text = json.dumps(obj, separators=(",", ":"))
            if self.append_newline:
                text += "\n"
            return text.encode("utf-8"), text.strip()

        text = mapped + ("\n" if self.append_newline else "")
        return text.encode("utf-8"), mapped

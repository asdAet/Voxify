from dataclasses import dataclass
from pathlib import Path
import os

from .languages import DEFAULT_LANGUAGE_VOICES, parse_language_voice_map


def _bool_env(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _int_env(name: str, default: int) -> int:
    value = os.getenv(name)
    if value is None or value.strip() == "":
        return default
    return int(value)


def _csv_env(name: str) -> tuple[str, ...]:
    value = os.getenv(name, "")
    return tuple(item.strip() for item in value.split(",") if item.strip())


@dataclass(frozen=True)
class Settings:
    host: str
    port: int
    data_dir: Path
    voices_dir: Path
    default_voice: str
    auto_download_default: bool
    preload_voices: tuple[str, ...]
    language_voices: dict[str, str]
    api_key: str
    max_loaded_voices: int
    max_voice_bytes: int
    download_timeout_seconds: int
    ffmpeg_path: str

    @classmethod
    def from_env(cls) -> "Settings":
        data_dir = Path(os.getenv("PIPER_DATA_DIR", "/data")).resolve()
        return cls(
            host=os.getenv("PIPER_HOST", "0.0.0.0"),
            port=_int_env("PIPER_PORT", 5000),
            data_dir=data_dir,
            voices_dir=(data_dir / "voices").resolve(),
            default_voice=os.getenv("PIPER_DEFAULT_VOICE", "ru_RU-ruslan-medium"),
            auto_download_default=_bool_env("PIPER_AUTO_DOWNLOAD_DEFAULT", True),
            preload_voices=_csv_env("PIPER_PRELOAD_VOICES"),
            language_voices={
                **DEFAULT_LANGUAGE_VOICES,
                **parse_language_voice_map(os.getenv("PIPER_LANGUAGE_VOICES", "")),
            },
            api_key=os.getenv("PIPER_API_KEY", "").strip(),
            max_loaded_voices=max(1, _int_env("PIPER_MAX_LOADED_VOICES", 1)),
            max_voice_bytes=max(1_000_000, _int_env("PIPER_MAX_VOICE_BYTES", 524_288_000)),
            download_timeout_seconds=max(10, _int_env("PIPER_DOWNLOAD_TIMEOUT_SECONDS", 600)),
            ffmpeg_path=os.getenv("PIPER_FFMPEG_PATH", "ffmpeg"),
        )

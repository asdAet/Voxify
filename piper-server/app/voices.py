from pathlib import Path
from typing import Any
import json
import os
import re
import uuid

import httpx
from fastapi import HTTPException, UploadFile, status

from .contracts import VOICE_ID_PATTERN
from .languages import language_from_voice_id

VOICE_ID_RE = re.compile(VOICE_ID_PATTERN)
LANGUAGE_RE = re.compile(r"^[a-z]{2}_[A-Z]{2}$")


class VoiceRepository:
    def __init__(self, voices_dir: Path, max_voice_bytes: int, download_timeout_seconds: int):
        self.voices_dir = voices_dir
        self.max_voice_bytes = max_voice_bytes
        self.download_timeout_seconds = download_timeout_seconds
        self.voices_dir.mkdir(parents=True, exist_ok=True)

    def model_path(self, voice_id: str) -> Path:
        return self.voices_dir / (self._safe_voice_id(voice_id) + ".onnx")

    def config_path(self, voice_id: str) -> Path:
        return self.voices_dir / (self._safe_voice_id(voice_id) + ".onnx.json")

    def metadata_path(self, voice_id: str) -> Path:
        return self.voices_dir / (self._safe_voice_id(voice_id) + ".meta.json")

    def exists(self, voice_id: str) -> bool:
        return self.model_path(voice_id).is_file() and self.config_path(voice_id).is_file()

    def require_exists(self, voice_id: str) -> None:
        if not self.exists(voice_id):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"voice not found: {voice_id}")

    def list_voices(self) -> dict[str, dict[str, Any]]:
        voices: dict[str, dict[str, Any]] = {}
        for model_path in sorted(self.voices_dir.glob("*.onnx")):
            voice_id = model_path.name[:-5]
            config_path = self.config_path(voice_id)
            if not config_path.is_file():
                continue
            config = self._read_json(config_path)
            speaker_map = config.get("speaker_id_map") or {}
            metadata = self._read_metadata(voice_id)
            voices[voice_id] = {
                "id": voice_id,
                "language": metadata.get("language") or self._language_from_config(config) or language_from_voice_id(voice_id),
                "num_speakers": int(config.get("num_speakers") or len(speaker_map) or 1),
                "speakers": sorted(speaker_map.keys()),
                "sample_rate": ((config.get("audio") or {}).get("sample_rate")),
            }
        return voices

    def select_voice_for_language(self, language: str, preferred_voices: dict[str, str], fallback_voice: str) -> str:
        voices = self.list_voices()
        preferred_voice = preferred_voices.get(language)
        if preferred_voice and preferred_voice in voices:
            return preferred_voice

        for voice_id, voice in voices.items():
            if voice.get("language") == language:
                return voice_id

        language_family = language.split("_", 1)[0]
        for voice_id, voice in voices.items():
            voice_language = voice.get("language") or ""
            if voice_language.split("_", 1)[0] == language_family:
                return voice_id

        if fallback_voice in voices:
            return fallback_voice

        if voices:
            return sorted(voices.keys())[0]

        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="no voices installed")

    def install_official_voice(self, voice_id: str, overwrite: bool = False) -> None:
        voice_id = self._safe_voice_id(voice_id)
        if self.exists(voice_id) and not overwrite:
            return

        try:
            from piper.download_voices import download_voice
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"piper downloader is unavailable: {exc}") from exc

        try:
            download_voice(voice_id, self.voices_dir, force_redownload=overwrite)
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"failed to download voice {voice_id}: {exc}") from exc

        self.require_exists(voice_id)
        self._validate_voice_files(voice_id)
        self._write_metadata(voice_id, language=language_from_voice_id(voice_id))

    def install_from_urls(self, voice_id: str, model_url: str, config_url: str, overwrite: bool, language: str | None) -> None:
        voice_id = self._safe_voice_id(voice_id)
        language = self._safe_language(language)
        self._ensure_can_write_voice(voice_id, overwrite)

        model_path = self.model_path(voice_id)
        config_path = self.config_path(voice_id)
        temp_model = self._temp_path(model_path)
        temp_config = self._temp_path(config_path)

        try:
            self._download_file(model_url, temp_model)
            self._download_file(config_url, temp_config)
            self._validate_config_file(temp_config)
            os.replace(temp_model, model_path)
            os.replace(temp_config, config_path)
            self._validate_voice_files(voice_id)
            self._write_metadata(voice_id, language=language or language_from_voice_id(voice_id))
        except Exception:
            self._remove_quietly(temp_model)
            self._remove_quietly(temp_config)
            raise

    async def install_from_uploads(
        self,
        voice_id: str,
        model: UploadFile,
        config: UploadFile,
        overwrite: bool,
        language: str | None,
    ) -> None:
        voice_id = self._safe_voice_id(voice_id)
        language = self._safe_language(language)
        self._ensure_can_write_voice(voice_id, overwrite)

        model_path = self.model_path(voice_id)
        config_path = self.config_path(voice_id)
        temp_model = self._temp_path(model_path)
        temp_config = self._temp_path(config_path)

        try:
            await self._copy_upload(model, temp_model)
            await self._copy_upload(config, temp_config)
            self._validate_config_file(temp_config)
            os.replace(temp_model, model_path)
            os.replace(temp_config, config_path)
            self._validate_voice_files(voice_id)
            self._write_metadata(voice_id, language=language or language_from_voice_id(voice_id))
        except Exception:
            self._remove_quietly(temp_model)
            self._remove_quietly(temp_config)
            raise

    def delete_voice(self, voice_id: str) -> None:
        voice_id = self._safe_voice_id(voice_id)
        self.require_exists(voice_id)
        self._remove_quietly(self.model_path(voice_id))
        self._remove_quietly(self.config_path(voice_id))
        self._remove_quietly(self.metadata_path(voice_id))

    def _safe_voice_id(self, voice_id: str) -> str:
        if not VOICE_ID_RE.match(voice_id or ""):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="invalid voice id")
        return voice_id

    def _safe_language(self, language: str | None) -> str | None:
        if language is None or language == "":
            return None
        if not LANGUAGE_RE.match(language):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="invalid language code")
        return language

    def _ensure_can_write_voice(self, voice_id: str, overwrite: bool) -> None:
        if self.exists(voice_id) and not overwrite:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"voice already exists: {voice_id}")

    def _validate_voice_files(self, voice_id: str) -> None:
        if self.model_path(voice_id).stat().st_size <= 0:
            raise HTTPException(status_code=400, detail="voice model is empty")
        self._validate_config_file(self.config_path(voice_id))

    def _validate_config_file(self, path: Path) -> None:
        config = self._read_json(path)
        if not isinstance(config.get("audio"), dict):
            raise HTTPException(status_code=400, detail="voice config has no audio section")
        if "sample_rate" not in config["audio"]:
            raise HTTPException(status_code=400, detail="voice config has no audio.sample_rate")

    def _read_json(self, path: Path) -> dict[str, Any]:
        try:
            with path.open("r", encoding="utf-8") as file:
                data = json.load(file)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"invalid JSON config: {path.name}") from exc
        if not isinstance(data, dict):
            raise HTTPException(status_code=400, detail="voice config must be a JSON object")
        return data

    def _read_metadata(self, voice_id: str) -> dict[str, Any]:
        path = self.metadata_path(voice_id)
        if not path.is_file():
            return {}
        try:
            with path.open("r", encoding="utf-8") as file:
                data = json.load(file)
        except Exception:
            return {}
        return data if isinstance(data, dict) else {}

    def _write_metadata(self, voice_id: str, language: str | None) -> None:
        metadata = {}
        if language:
            metadata["language"] = language
        with self.metadata_path(voice_id).open("w", encoding="utf-8") as file:
            json.dump(metadata, file, ensure_ascii=False, indent=2, sort_keys=True)

    def _language_from_config(self, config: dict[str, Any]) -> str | None:
        language = config.get("language")
        if isinstance(language, dict):
            code = language.get("code")
            region = language.get("region")
            if code and region:
                return str(code).lower() + "_" + str(region).upper()
        if isinstance(language, str) and "_" in language:
            parts = language.split("_", 1)
            return parts[0].lower() + "_" + parts[1].upper()
        return None

    def _download_file(self, url: str, target: Path) -> None:
        with httpx.Client(follow_redirects=True, timeout=self.download_timeout_seconds) as client:
            with client.stream("GET", url) as response:
                response.raise_for_status()
                written = 0
                with target.open("wb") as file:
                    for chunk in response.iter_bytes(chunk_size=1024 * 1024):
                        if not chunk:
                            continue
                        written += len(chunk)
                        if written > self.max_voice_bytes:
                            raise HTTPException(status_code=413, detail="voice file exceeds configured limit")
                        file.write(chunk)

    async def _copy_upload(self, upload: UploadFile, target: Path) -> None:
        written = 0
        with target.open("wb") as file:
            while True:
                chunk = await upload.read(1024 * 1024)
                if not chunk:
                    break
                written += len(chunk)
                if written > self.max_voice_bytes:
                    raise HTTPException(status_code=413, detail="voice file exceeds configured limit")
                file.write(chunk)

    def _temp_path(self, final_path: Path) -> Path:
        return final_path.with_name(final_path.name + "." + uuid.uuid4().hex + ".tmp")

    def _remove_quietly(self, path: Path) -> None:
        try:
            path.unlink(missing_ok=True)
        except Exception:
            pass

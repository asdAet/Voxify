from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, HttpUrl

VOICE_ID_PATTERN = r"^[A-Za-z0-9_.-]{1,128}$"
LANGUAGE_PATTERN = r"^(auto|[a-z]{2}_[A-Z]{2})$"


class SynthesisRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=5000)
    voice: str | None = Field(default=None, pattern=VOICE_ID_PATTERN)
    language: str = Field(default="auto", pattern=LANGUAGE_PATTERN)
    format: Literal["ogg", "wav"] = "ogg"
    speaker: str | None = Field(default=None, max_length=128)
    speaker_id: int | None = Field(default=None, ge=0)
    length_scale: float | None = Field(default=None, gt=0.0, le=5.0)
    noise_scale: float | None = Field(default=None, ge=0.0, le=2.0)
    noise_w_scale: float | None = Field(default=None, ge=0.0, le=2.0)
    sentence_silence: float = Field(default=0.0, ge=0.0, le=10.0)
    volume: float = Field(default=1.0, gt=0.0, le=5.0)
    normalize_audio: bool = True


class VoiceDownloadRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    voice: str = Field(pattern=VOICE_ID_PATTERN)


class VoiceFromUrlRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    voice: str = Field(pattern=VOICE_ID_PATTERN)
    language: str | None = Field(default=None, pattern=r"^[a-z]{2}_[A-Z]{2}$")
    model_url: HttpUrl
    config_url: HttpUrl
    overwrite: bool = False


class VoiceResponse(BaseModel):
    voice: str
    status: str

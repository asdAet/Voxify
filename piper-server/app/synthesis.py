from collections import OrderedDict
from io import BytesIO
import subprocess
import threading
import wave

from fastapi import HTTPException, status
from piper import PiperVoice, SynthesisConfig

from .contracts import SynthesisRequest
from .voices import VoiceRepository


class VoiceCache:
    def __init__(self, repository: VoiceRepository, max_loaded_voices: int):
        self.repository = repository
        self.max_loaded_voices = max_loaded_voices
        self._voices: OrderedDict[str, PiperVoice] = OrderedDict()
        self._lock = threading.RLock()

    def get(self, voice_id: str) -> PiperVoice:
        with self._lock:
            if voice_id in self._voices:
                voice = self._voices.pop(voice_id)
                self._voices[voice_id] = voice
                return voice

            self.repository.require_exists(voice_id)
            voice = PiperVoice.load(str(self.repository.model_path(voice_id)))
            self._voices[voice_id] = voice

            while len(self._voices) > self.max_loaded_voices:
                self._voices.popitem(last=False)

            return voice

    def evict(self, voice_id: str) -> None:
        with self._lock:
            self._voices.pop(voice_id, None)


class SynthesisService:
    def __init__(self, cache: VoiceCache, ffmpeg_path: str):
        self.cache = cache
        self.ffmpeg_path = ffmpeg_path
        self._synthesis_lock = threading.RLock()

    def synthesize(self, request: SynthesisRequest) -> tuple[bytes, str]:
        with self._synthesis_lock:
            wav_bytes = self._synthesize_wav(request)

        if request.format == "wav":
            return wav_bytes, "audio/wav"

        return self._convert_wav_to_ogg(wav_bytes), "audio/ogg"

    def _synthesize_wav(self, request: SynthesisRequest) -> bytes:
        if request.voice is None:
            raise HTTPException(status_code=400, detail="voice was not resolved")
        voice = self.cache.get(request.voice)
        speaker_id = self._resolve_speaker_id(voice, request)
        synthesis_config = SynthesisConfig(
            speaker_id=speaker_id,
            length_scale=request.length_scale,
            noise_scale=request.noise_scale,
            noise_w_scale=request.noise_w_scale,
            normalize_audio=request.normalize_audio,
            volume=request.volume,
        )

        output = BytesIO()
        with wave.open(output, "wb") as wav_file:
            voice.synthesize_wav(
                request.text,
                wav_file,
                syn_config=synthesis_config,
                sentence_silence=request.sentence_silence,
            )

        return output.getvalue()

    def _resolve_speaker_id(self, voice: PiperVoice, request: SynthesisRequest) -> int | None:
        num_speakers = int(getattr(voice.config, "num_speakers", 1) or 1)
        speaker_id_map = getattr(voice.config, "speaker_id_map", None) or {}

        if request.speaker is not None:
            if request.speaker not in speaker_id_map:
                raise HTTPException(status_code=400, detail=f"unknown speaker: {request.speaker}")
            return int(speaker_id_map[request.speaker])

        if request.speaker_id is not None:
            if request.speaker_id >= num_speakers:
                raise HTTPException(status_code=400, detail=f"speaker_id out of range: {request.speaker_id}")
            return request.speaker_id

        if num_speakers > 1:
            return 0

        return None

    def _convert_wav_to_ogg(self, wav_bytes: bytes) -> bytes:
        command = [
            self.ffmpeg_path,
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "wav",
            "-i",
            "pipe:0",
            "-ac",
            "1",
            "-ar",
            "48000",
            "-c:a",
            "libopus",
            "-b:a",
            "32k",
            "-application",
            "voip",
            "-vbr",
            "on",
            "-f",
            "ogg",
            "pipe:1",
        ]

        process = subprocess.run(
            command,
            input=wav_bytes,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
            timeout=120,
        )

        if process.returncode != 0:
            error = process.stderr.decode("utf-8", errors="replace")[:500]
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"ffmpeg conversion failed: {error}",
            )

        return process.stdout

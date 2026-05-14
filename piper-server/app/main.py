from contextlib import asynccontextmanager
import logging

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
import uvicorn

from .config import Settings
from .contracts import SynthesisRequest, VoiceDownloadRequest, VoiceFromUrlRequest, VoiceResponse
from .languages import SUPPORTED_LANGUAGES, detect_language
from .security import require_api_key
from .synthesis import SynthesisService, VoiceCache
from .voices import VoiceRepository

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("voxify.piper")

settings = Settings.from_env()
repository = VoiceRepository(
    voices_dir=settings.voices_dir,
    max_voice_bytes=settings.max_voice_bytes,
    download_timeout_seconds=settings.download_timeout_seconds,
)
voice_cache = VoiceCache(repository=repository, max_loaded_voices=settings.max_loaded_voices)
synthesis_service = SynthesisService(cache=voice_cache, ffmpeg_path=settings.ffmpeg_path)


def authorized(request: Request) -> None:
    require_api_key(request, settings)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings.voices_dir.mkdir(parents=True, exist_ok=True)

    if settings.auto_download_default:
        _download_startup_voice(settings.default_voice, required=True)

    for voice in dict.fromkeys(settings.preload_voices):
        if voice == settings.default_voice:
            continue
        _download_startup_voice(voice, required=False)
    yield


def _download_startup_voice(voice: str, required: bool) -> None:
    if repository.exists(voice):
        return

    logger.info("downloading startup voice: %s", voice)
    try:
        repository.install_official_voice(voice, overwrite=False)
    except Exception:
        if required:
            raise
        logger.exception("failed to preload optional voice: %s", voice)


app = FastAPI(
    title="Voxify Piper Server",
    version="1.0.0",
    lifespan=lifespan,
)


@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content={"error": exc.detail})


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    return JSONResponse(status_code=422, content={"error": exc.errors()})


@app.get("/health")
def health() -> dict[str, object]:
    return {
        "status": "ok",
        "default_voice": settings.default_voice,
        "voices": len(repository.list_voices()),
    }


@app.get("/voices", dependencies=[Depends(authorized)])
def list_voices() -> dict[str, object]:
    return {
        "default_voice": settings.default_voice,
        "voices": repository.list_voices(),
    }


@app.get("/languages", dependencies=[Depends(authorized)])
def list_languages() -> dict[str, object]:
    voices = repository.list_voices()
    return {
        "supported": SUPPORTED_LANGUAGES,
        "defaults": settings.language_voices,
        "installed": {
            language: sorted(
                voice_id
                for voice_id, voice in voices.items()
                if voice.get("language") == language
            )
            for language in sorted({voice.get("language") for voice in voices.values() if voice.get("language")})
        },
    }


@app.post("/voices/download", response_model=VoiceResponse, dependencies=[Depends(authorized)])
def download_voice(request: VoiceDownloadRequest) -> VoiceResponse:
    repository.install_official_voice(request.voice, overwrite=False)
    return VoiceResponse(voice=request.voice, status="ready")


@app.post("/voices/from-url", response_model=VoiceResponse, dependencies=[Depends(authorized)])
def add_voice_from_url(request: VoiceFromUrlRequest) -> VoiceResponse:
    repository.install_from_urls(
        voice_id=request.voice,
        model_url=str(request.model_url),
        config_url=str(request.config_url),
        overwrite=request.overwrite,
        language=request.language,
    )
    voice_cache.evict(request.voice)
    return VoiceResponse(voice=request.voice, status="ready")


@app.post("/voices/upload", response_model=VoiceResponse, dependencies=[Depends(authorized)])
async def upload_voice(
    voice: str = Form(...),
    language: str | None = Form(None),
    overwrite: bool = Form(False),
    model: UploadFile = File(...),
    config: UploadFile = File(...),
) -> VoiceResponse:
    await repository.install_from_uploads(
        voice_id=voice,
        model=model,
        config=config,
        overwrite=overwrite,
        language=language,
    )
    voice_cache.evict(voice)
    return VoiceResponse(voice=voice, status="ready")


@app.delete("/voices/{voice}", response_model=VoiceResponse, dependencies=[Depends(authorized)])
def delete_voice(voice: str) -> VoiceResponse:
    repository.delete_voice(voice)
    voice_cache.evict(voice)
    return VoiceResponse(voice=voice, status="deleted")


@app.post("/synthesize", dependencies=[Depends(authorized)])
def synthesize(request: SynthesisRequest) -> Response:
    language_choice = detect_language(request.text, request.language)
    voice = request.voice or repository.select_voice_for_language(
        language=language_choice.code,
        preferred_voices=settings.language_voices,
        fallback_voice=settings.default_voice,
    )
    resolved_request = request.model_copy(update={"voice": voice, "language": language_choice.code})
    audio, media_type = synthesis_service.synthesize(resolved_request)
    extension = "ogg" if media_type == "audio/ogg" else "wav"
    return Response(
        content=audio,
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{voice}.{extension}"',
            "X-Voxify-Language": language_choice.code,
            "X-Voxify-Language-Source": language_choice.source,
            "X-Voxify-Voice": voice,
        },
    )


if __name__ == "__main__":
    uvicorn.run(app, host=settings.host, port=settings.port, log_level="info")

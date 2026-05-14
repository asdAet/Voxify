from fastapi import HTTPException, Request, status

from .config import Settings


def require_api_key(request: Request, settings: Settings) -> None:
    if not settings.api_key:
        return

    expected = "Bearer " + settings.api_key
    if request.headers.get("authorization", "") != expected:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="invalid or missing API key",
        )

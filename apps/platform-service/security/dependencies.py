import hmac
import os

from fastapi import Header, HTTPException, status


def require_token_issuer_admin(
    x_platform_admin_key: str | None = Header(default=None),
) -> None:
    expected = os.environ.get("PLATFORM_TOKEN_ISSUER_ADMIN_KEY")
    if not expected:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Token issuer is not configured",
        )
    if x_platform_admin_key is None or not hmac.compare_digest(
        x_platform_admin_key, expected
    ):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Unauthorized")

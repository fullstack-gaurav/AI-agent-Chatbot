import os
from datetime import UTC, datetime, timedelta

import jwt

from security.models import TokenIssueRequest, TokenResponse
from security.policies import permissions_for_roles

ISSUER = os.environ.get("PLATFORM_JWT_ISSUER", "platform-service")
AUDIENCE = os.environ.get("PLATFORM_JWT_AUDIENCE", "agent-runtime")


def issue_access_token(request: TokenIssueRequest) -> TokenResponse:
    secret = os.environ.get("PLATFORM_JWT_SECRET")
    if not secret:
        raise RuntimeError("PLATFORM_JWT_SECRET must be configured")

    lifetime_seconds = int(os.environ.get("PLATFORM_JWT_TTL_SECONDS", "900"))
    now = datetime.now(UTC)
    permissions = permissions_for_roles(request.roles)
    payload = {
        "sub": str(request.user_id),
        "tenant_id": request.tenant_id,
        "roles": sorted(set(request.roles)),
        "permissions": sorted(permissions),
        "iss": ISSUER,
        "aud": AUDIENCE,
        "iat": now,
        "exp": now + timedelta(seconds=lifetime_seconds),
    }
    token = jwt.encode(payload, secret, algorithm="HS256")
    return TokenResponse(
        access_token=token,
        expires_in=lifetime_seconds,
        permissions=sorted(permissions),
    )

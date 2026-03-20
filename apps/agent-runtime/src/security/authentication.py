import os
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from security.principal import Principal

_bearer = HTTPBearer(auto_error=False)


def get_principal(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> Principal:
    """Verify a platform-issued JWT and return its trusted identity claims."""
    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Bearer token is required",
            headers={"WWW-Authenticate": "Bearer"},
        )

    secret = os.environ.get("PLATFORM_JWT_SECRET")
    if not secret:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="JWT verification is not configured",
        )

    try:
        claims = jwt.decode(
            credentials.credentials,
            secret,
            algorithms=["HS256"],
            audience=os.environ.get("PLATFORM_JWT_AUDIENCE", "agent-runtime"),
            issuer=os.environ.get("PLATFORM_JWT_ISSUER", "platform-service"),
            options={"require": ["sub", "tenant_id", "roles", "permissions", "exp", "iat"]},
        )
        return Principal(
            user_id=int(claims["sub"]),
            tenant_id=claims["tenant_id"],
            roles=frozenset(claims["roles"]),
            permissions=frozenset(claims["permissions"]),
        )
    except (jwt.PyJWTError, KeyError, TypeError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired access token",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

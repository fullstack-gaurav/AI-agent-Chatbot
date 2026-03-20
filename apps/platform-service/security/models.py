from pydantic import BaseModel, Field


class TokenIssueRequest(BaseModel):
    """Trusted internal request to mint a short-lived access token.

    This is deliberately not a login/password schema. In production this
    endpoint should be called only after the platform's SSO/IdP flow has
    authenticated the user.
    """

    user_id: int = Field(gt=0)
    tenant_id: str = Field(min_length=1, max_length=128)
    roles: list[str] = Field(min_length=1)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    permissions: list[str]

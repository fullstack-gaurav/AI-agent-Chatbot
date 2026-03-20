from pydantic import BaseModel, Field


class Principal(BaseModel):
    """Trusted identity derived from a verified platform access token."""

    user_id: int = Field(gt=0)
    tenant_id: str = Field(min_length=1, max_length=128)
    roles: frozenset[str] = Field(default_factory=frozenset)
    permissions: frozenset[str] = Field(default_factory=frozenset)

from fastapi import APIRouter, Depends, HTTPException, status

from security.dependencies import require_token_issuer_admin
from security.models import TokenIssueRequest, TokenResponse
from security.tokens import issue_access_token

router = APIRouter(prefix="/v1/auth", tags=["Authentication"])


@router.post("/internal/token", response_model=TokenResponse)
def issue_token(
    request: TokenIssueRequest,
    _: None = Depends(require_token_issuer_admin),
) -> TokenResponse:
    try:
        return issue_access_token(request)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
from fastapi import Depends, HTTPException, status

from runtime.hooks import AgentHooks, RunContext, ToolCall, ToolDecision
from security.authentication import get_principal
from security.principal import Principal


class AuthorizationError(PermissionError):
    """The authenticated principal is not allowed to perform an action."""


TOOL_PERMISSIONS: dict[str, str] = {
    "service_health": "kubernetes.service.read",
    "service_restart": "kubernetes.service.restart",
    "personal_detail": "user.profile.read",
}


def require_permission(permission: str):
    """FastAPI dependency factory for a route-level authorization check."""

    def dependency(principal: Principal = Depends(get_principal)) -> Principal:
        if permission not in principal.permissions:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Missing permission: {permission}",
            )
        return principal

    return dependency


def require_owner(principal: Principal, owner: Principal | None) -> None:
    if owner is None or (
        principal.user_id != owner.user_id or principal.tenant_id != owner.tenant_id
    ):
        raise AuthorizationError("You do not have access to this run")


class RBACPermissionHook(AgentHooks):
    """Deny tool calls unless platform policy grants their exact permission."""

    def before_tool(self, ctx: RunContext, call: ToolCall) -> ToolDecision:
        permission = TOOL_PERMISSIONS.get(call.name)
        if permission is None:
            return ToolDecision.deny(f"Tool {call.name!r} has no authorization policy")
        if permission not in ctx.principal.permissions:
            return ToolDecision.deny(
                f"Missing permission {permission!r} for tool {call.name!r}"
            )
        return ToolDecision.allow()

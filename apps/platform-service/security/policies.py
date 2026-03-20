"""Platform-wide role-to-permission policy.

The token issuer derives permissions from roles; callers cannot submit an
arbitrary permission list and mint a more privileged token.
"""

ROLE_PERMISSIONS: dict[str, frozenset[str]] = {
    "viewer": frozenset({"agent.run.create", "agent.run.read"}),
    "analyst": frozenset(
        {
            "agent.run.create",
            "agent.run.read",
            "user.profile.read",
        }
    ),
    "risk_manager": frozenset(
        {
            "agent.run.create",
            "agent.run.read",
            "agent.tool.approve",
            "user.profile.read",
        }
    ),
    "platform_operator": frozenset(
        {
            "agent.run.create",
            "agent.run.read",
            "agent.run.resume",
            "agent.run.cancel",
            "agent.tool.approve",
            "kubernetes.service.read",
        }
    ),
    "admin": frozenset(
        {
            "agent.run.create",
            "agent.run.read",
            "agent.run.resume",
            "agent.run.cancel",
            "agent.tool.approve",
            "user.profile.read",
            "kubernetes.service.read",
            "kubernetes.service.restart",
        }
    ),
}


def permissions_for_roles(roles: list[str]) -> frozenset[str]:
    unknown = set(roles) - set(ROLE_PERMISSIONS)
    if unknown:
        raise ValueError(f"Unknown roles: {sorted(unknown)}")

    permissions: set[str] = set()
    for role in roles:
        permissions.update(ROLE_PERMISSIONS[role])
    return frozenset(permissions)

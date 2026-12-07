"""FastAPI Server-Side Authorization Dependencies for AgnoGuard.

Enforces fine-grained permission checks, tenant isolation, and role requirements
on API routes.
"""

from collections.abc import Callable
from fastapi import Depends, HTTPException, Request, status

from .roles import EnterpriseRole, Permission, has_permission
from ..security import User, current_user


def require_permission(permission: Permission) -> Callable:
    """Dependency that enforces a specific enterprise permission."""

    def _dependency(user: User = Depends(current_user)) -> User:
        user_role = user.role
        if not has_permission(user_role, permission):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Permission Denied: User role '{user_role}' lacks required permission '{permission.value}'.",
            )
        return user

    return _dependency


def require_role(allowed_roles: list[EnterpriseRole] | list[str]) -> Callable:
    """Dependency that restricts an endpoint to specified roles."""
    roles_set = {r.value if isinstance(r, EnterpriseRole) else r for r in allowed_roles}
    # Always allow platform_admin
    roles_set.add(EnterpriseRole.PLATFORM_ADMIN.value)
    roles_set.add("admin")

    def _dependency(user: User = Depends(current_user)) -> User:
        if user.role not in roles_set:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Access Denied: Endpoint requires one of roles: {sorted(list(roles_set))}. Current role: '{user.role}'.",
            )
        return user

    return _dependency


def verify_tenant_boundary(user: User, resource_org_id: str | None) -> None:
    """Enforces tenant isolation boundary. Platform admins can access all organizations."""
    if user.role in (EnterpriseRole.PLATFORM_ADMIN.value, "admin"):
        return

    user_org = getattr(user, "organization_id", None) or getattr(user, "organization_name", None) or "org_default"
    if resource_org_id and user_org != resource_org_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Cross-Tenant Access Violation: User from tenant '{user_org}' cannot access resources belonging to tenant '{resource_org_id}'.",
        )

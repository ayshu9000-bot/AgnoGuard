"""AgnoGuard IAM Package: Authentication, RBAC, and OIDC Integration."""

from .dependencies import require_permission, require_role, verify_tenant_boundary
from .oidc import OIDCProvider, OIDCTokenClaims
from .roles import EnterpriseRole, Permission, ROLE_PERMISSIONS, has_permission

__all__ = [
    "EnterpriseRole",
    "Permission",
    "ROLE_PERMISSIONS",
    "has_permission",
    "OIDCProvider",
    "OIDCTokenClaims",
    "require_permission",
    "require_role",
    "verify_tenant_boundary",
]

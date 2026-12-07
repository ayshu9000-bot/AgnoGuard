"""AgnoGuard Enterprise Role-Based Access Control (RBAC) & Permissions.

Defines the 9 enterprise roles and fine-grained permission matrix for production deployments.
"""

from enum import Enum
from typing import Literal


class EnterpriseRole(str, Enum):
    PLATFORM_ADMIN = "platform_admin"
    ORG_ADMIN = "org_admin"
    PROJECT_MANAGER = "project_manager"
    QA_ENGINEER = "qa_engineer"
    SECURITY_ENGINEER = "security_engineer"
    DEVOPS_ENGINEER = "devops_engineer"
    RELEASE_APPROVER = "release_approver"
    AUDITOR = "auditor"
    VIEWER = "viewer"


class Permission(str, Enum):
    # Tenant & Project Management
    MANAGE_ORGANIZATIONS = "manage_organizations"
    MANAGE_USERS = "manage_users"
    MANAGE_PROJECTS = "manage_projects"
    VIEW_PROJECTS = "view_projects"

    # Capability Execution
    RUN_QA_CHECKS = "run_qa_checks"
    RUN_SECURITY_SCANS = "run_security_scans"
    RUN_DEVOPS_CHECKS = "run_devops_checks"

    # Governance & Approval
    EXECUTE_ASSESSMENT = "execute_assessment"
    APPROVE_RELEASE = "approve_release"
    APPROVE_ROLLBACK = "approve_rollback"
    EXECUTE_DEPLOYMENT = "execute_deployment"

    # Auditing & Evidence
    VIEW_EVIDENCE = "view_evidence"
    EXPORT_PASSPORT = "export_passport"
    VIEW_AUDIT_LOGS = "view_audit_logs"
    VERIFY_TAMPER = "verify_tamper"


# Fine-grained role to permission mapping
ROLE_PERMISSIONS: dict[EnterpriseRole, set[Permission]] = {
    EnterpriseRole.PLATFORM_ADMIN: set(Permission),  # All permissions
    EnterpriseRole.ORG_ADMIN: {
        Permission.MANAGE_USERS,
        Permission.MANAGE_PROJECTS,
        Permission.VIEW_PROJECTS,
        Permission.RUN_QA_CHECKS,
        Permission.RUN_SECURITY_SCANS,
        Permission.RUN_DEVOPS_CHECKS,
        Permission.EXECUTE_ASSESSMENT,
        Permission.APPROVE_RELEASE,
        Permission.APPROVE_ROLLBACK,
        Permission.EXECUTE_DEPLOYMENT,
        Permission.VIEW_EVIDENCE,
        Permission.EXPORT_PASSPORT,
        Permission.VIEW_AUDIT_LOGS,
        Permission.VERIFY_TAMPER,
    },
    EnterpriseRole.PROJECT_MANAGER: {
        Permission.MANAGE_PROJECTS,
        Permission.VIEW_PROJECTS,
        Permission.EXECUTE_ASSESSMENT,
        Permission.VIEW_EVIDENCE,
        Permission.EXPORT_PASSPORT,
        Permission.VERIFY_TAMPER,
    },
    EnterpriseRole.QA_ENGINEER: {
        Permission.VIEW_PROJECTS,
        Permission.RUN_QA_CHECKS,
        Permission.EXECUTE_ASSESSMENT,
        Permission.VIEW_EVIDENCE,
        Permission.VERIFY_TAMPER,
    },
    EnterpriseRole.SECURITY_ENGINEER: {
        Permission.VIEW_PROJECTS,
        Permission.RUN_SECURITY_SCANS,
        Permission.EXECUTE_ASSESSMENT,
        Permission.VIEW_EVIDENCE,
        Permission.VERIFY_TAMPER,
    },
    EnterpriseRole.DEVOPS_ENGINEER: {
        Permission.VIEW_PROJECTS,
        Permission.RUN_DEVOPS_CHECKS,
        Permission.EXECUTE_ASSESSMENT,
        Permission.EXECUTE_DEPLOYMENT,
        Permission.VIEW_EVIDENCE,
        Permission.VERIFY_TAMPER,
    },
    EnterpriseRole.RELEASE_APPROVER: {
        Permission.VIEW_PROJECTS,
        Permission.APPROVE_RELEASE,
        Permission.APPROVE_ROLLBACK,
        Permission.VIEW_EVIDENCE,
        Permission.EXPORT_PASSPORT,
        Permission.VIEW_AUDIT_LOGS,
        Permission.VERIFY_TAMPER,
    },
    EnterpriseRole.AUDITOR: {
        Permission.VIEW_PROJECTS,
        Permission.VIEW_EVIDENCE,
        Permission.EXPORT_PASSPORT,
        Permission.VIEW_AUDIT_LOGS,
        Permission.VERIFY_TAMPER,
    },
    EnterpriseRole.VIEWER: {
        Permission.VIEW_PROJECTS,
        Permission.VIEW_EVIDENCE,
    },
}


def has_permission(role: str | EnterpriseRole, permission: Permission) -> bool:
    """Checks whether a role possesses a given permission."""
    try:
        r = EnterpriseRole(role)
    except ValueError:
        # Backward compatibility fallback for legacy roles
        if role == "admin":
            return True
        if role == "tester":
            return permission in (
                Permission.VIEW_PROJECTS,
                Permission.RUN_QA_CHECKS,
                Permission.RUN_SECURITY_SCANS,
                Permission.RUN_DEVOPS_CHECKS,
                Permission.EXECUTE_ASSESSMENT,
                Permission.VIEW_EVIDENCE,
            )
        return permission in (Permission.VIEW_PROJECTS, Permission.VIEW_EVIDENCE)

    return permission in ROLE_PERMISSIONS.get(r, set())

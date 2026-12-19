from fastapi import Depends, status
from ..models.auth import APIUser
from ..utils.errors import raise_api_error
from .auth_handler import get_current_active_user

# Define permissions for each role
ROLE_PERMISSIONS = {
    "admin": [
        "create_users",
        "view_users",
        "create_workers",
        "view_workers",
        "update_workers",
        "delete_workers",
        "create_time_records",
        "view_all_time_records",
        "view_worker_time_records",
        "manage_pause_types",
        "view_pause_types",
        "view_change_requests",
        "manage_change_requests",
        "create_change_requests",
        "create_companies",
        "view_companies",
        "update_companies",
        "delete_companies",
        "create_work_centers",
        "view_work_centers",
        "update_work_centers",
        "delete_work_centers",
        "view_incidents",
        "manage_incidents",
        "view_settings",
        "update_settings",
        "view_backups",
        "manage_backups",
        "view_reports",
        "export_reports",
        "manage_inspection",
        "manage_sms_config",
        "manage_kiosks",
        "manage_worker_pins",
        "view_sms_logs",
        "view_sms_dashboard",
        "view_absences",
        "create_absences",
        "manage_absences",
        "manage_absence_policies",
        "view_shift_plans",
        "manage_shift_plans",
        "view_own_shift_plans"
    ],
    "inspector": [
        "view_reports",
        "export_reports",
        "view_companies",
        "view_work_centers",
    ],
    "tracker": [
        "create_time_records",
        "create_change_requests",
        "view_pause_types",
        "create_absences",
        "view_own_shift_plans"
    ]
}

def has_permission(user: APIUser, permission: str) -> bool:
    """Check if user has a specific permission based on their role"""
    user_permissions = ROLE_PERMISSIONS.get(user.role, [])
    return permission in user_permissions

class PermissionChecker:
    """Dependency class to check permissions"""
    def __init__(self, required_permission: str):
        self.required_permission = required_permission
    
    async def __call__(self, current_user: APIUser = Depends(get_current_active_user)):
        if not has_permission(current_user, self.required_permission):
            raise_api_error(
                status_code=status.HTTP_403_FORBIDDEN,
                error_code="auth.insufficient_permissions",
                message=f"Not enough permissions. Required: {self.required_permission}",
            )
        return current_user

# Convenience functions for common permissions
def require_admin(current_user: APIUser = Depends(get_current_active_user)):
    """Dependency that requires admin role"""
    if current_user.role != "admin":
        raise_api_error(
            status_code=status.HTTP_403_FORBIDDEN,
            error_code="auth.admin_required",
            message="Admin access required",
        )
    return current_user

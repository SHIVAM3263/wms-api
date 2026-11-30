"""Role-based permissions. These are the source of truth; the UI only mirrors them."""

from rest_framework.permissions import BasePermission

from .models import Role


class HasRole(BasePermission):
    allowed_roles: tuple[str, ...] = ()
    message = "Your role does not permit this action."

    def has_permission(self, request, view):
        user = request.user
        return bool(user and user.is_authenticated and user.role in self.allowed_roles)


class IsAdminRole(HasRole):
    allowed_roles = (Role.ADMIN,)
    message = "Only admins can manage users."


class CanOperateStock(HasRole):
    """Load / unload: technicians and admins."""

    allowed_roles = (Role.TECHNICIAN, Role.ADMIN)
    message = "Only technicians and admins can load or unload pallets."


class CanViewDashboard(HasRole):
    """Auditor dashboard and movement history: auditors and admins."""

    allowed_roles = (Role.AUDITOR, Role.ADMIN)
    message = "Only auditors and admins can view the dashboard."

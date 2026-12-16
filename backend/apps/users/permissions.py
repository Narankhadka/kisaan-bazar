from rest_framework.permissions import BasePermission


class IsAdmin(BasePermission):
    """A public role value alone must never authorize staff operations."""

    def has_permission(self, request, view):
        user = request.user
        return (
            user.is_authenticated and user.is_active
            and user.is_staff and user.role == "ADMIN"
        )

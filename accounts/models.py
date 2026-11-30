from django.contrib.auth.models import AbstractUser
from django.db import models


class Role(models.TextChoices):
    ADMIN = "admin", "Admin"
    AUDITOR = "auditor", "Auditor"
    TECHNICIAN = "technician", "Technician"


class User(AbstractUser):
    """Application user. Exactly one role per user; access is revoked with is_active."""

    role = models.CharField(max_length=16, choices=Role.choices, default=Role.AUDITOR)

    class Meta:
        ordering = ["username"]

    @property
    def is_admin_role(self) -> bool:
        return self.role == Role.ADMIN

    def __str__(self) -> str:
        return f"{self.username} ({self.role})"


class AuthToken(models.Model):
    """Bearer token for the SPA. Only a SHA-256 digest of the key is stored.

    A user may hold several tokens (one per browser session), so signing out
    in one tab does not sign out the user's other sessions.
    """

    digest = models.CharField(max_length=64, unique=True)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="auth_tokens")
    created = models.DateTimeField(auto_now_add=True)

    def __str__(self) -> str:
        return f"token for {self.user.username} @ {self.created:%Y-%m-%d %H:%M}"

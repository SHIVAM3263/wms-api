from datetime import timedelta

from django.conf import settings
from django.utils import timezone
from rest_framework import exceptions
from rest_framework.authentication import TokenAuthentication

from .models import AuthToken
from .tokens import hash_key


class ExpiringTokenAuthentication(TokenAuthentication):
    """`Authorization: Token <key>` auth against hashed, expiring AuthToken rows.

    Tokens expire AUTH_TOKEN_TTL_HOURS after issue. Inactive users are rejected,
    so deactivating a user revokes access on their very next request.
    """

    keyword = "Token"

    def authenticate_credentials(self, key):
        try:
            token = AuthToken.objects.select_related("user").get(digest=hash_key(key))
        except AuthToken.DoesNotExist:
            raise exceptions.AuthenticationFailed("Invalid or expired session. Please sign in again.")
        if not token.user.is_active:
            token.delete()
            raise exceptions.AuthenticationFailed("This account has been deactivated.")
        if token.created < timezone.now() - timedelta(hours=settings.AUTH_TOKEN_TTL_HOURS):
            token.delete()
            raise exceptions.AuthenticationFailed("Session expired. Please sign in again.")
        return token.user, token

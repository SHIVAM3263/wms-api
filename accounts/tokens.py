import hashlib
import secrets

from .models import AuthToken, User


def hash_key(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def issue_token(user: User) -> str:
    """Create a new session token and return the raw key (shown to the client once)."""
    key = secrets.token_hex(32)
    AuthToken.objects.create(user=user, digest=hash_key(key))
    return key


def revoke_all(user: User) -> None:
    AuthToken.objects.filter(user=user).delete()

from django.contrib.auth import password_validation
from rest_framework import serializers

from .models import Role, User

# Roles an admin may assign through the API. Admin accounts are provisioned by
# the seed command / createsuperuser only, so an admin cannot accidentally
# create, demote or lock out another admin (or themselves) from the UI.
ASSIGNABLE_ROLES = (Role.AUDITOR, Role.TECHNICIAN)


class UserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ["id", "username", "first_name", "last_name", "role", "is_active", "last_login", "date_joined"]
        read_only_fields = fields


class LoginSerializer(serializers.Serializer):
    username = serializers.CharField(max_length=150, trim_whitespace=True)
    password = serializers.CharField(max_length=128, trim_whitespace=False, write_only=True)


def _validate_password(password: str, user: User | None = None) -> str:
    try:
        password_validation.validate_password(password, user=user)
    except Exception as exc:  # django.core.exceptions.ValidationError
        raise serializers.ValidationError(list(getattr(exc, "messages", [str(exc)])))
    return password


class UserCreateSerializer(serializers.ModelSerializer):
    password = serializers.CharField(write_only=True, trim_whitespace=False, max_length=128)
    role = serializers.ChoiceField(choices=[(r.value, r.label) for r in ASSIGNABLE_ROLES])

    class Meta:
        model = User
        fields = ["username", "first_name", "last_name", "role", "password"]

    def validate_username(self, value: str) -> str:
        value = value.strip()
        if len(value) < 3:
            raise serializers.ValidationError("Username must be at least 3 characters.")
        if User.objects.filter(username__iexact=value).exists():
            raise serializers.ValidationError("A user with that username already exists.")
        return value

    def validate(self, attrs):
        candidate = User(username=attrs["username"], first_name=attrs.get("first_name", ""),
                         last_name=attrs.get("last_name", ""))
        _validate_password(attrs["password"], candidate)
        return attrs

    def create(self, validated_data):
        password = validated_data.pop("password")
        user = User(**validated_data)
        user.set_password(password)
        user.save()
        return user


class UserUpdateSerializer(serializers.ModelSerializer):
    role = serializers.ChoiceField(choices=[(r.value, r.label) for r in ASSIGNABLE_ROLES], required=False)

    class Meta:
        model = User
        fields = ["first_name", "last_name", "role", "is_active"]


class SetPasswordSerializer(serializers.Serializer):
    password = serializers.CharField(write_only=True, trim_whitespace=False, max_length=128)

    def validate_password(self, value):
        return _validate_password(value, self.context.get("target"))

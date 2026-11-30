from django.contrib.auth import authenticate
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from .models import Role, User
from .permissions import IsAdminRole
from .serializers import (
    LoginSerializer,
    SetPasswordSerializer,
    UserCreateSerializer,
    UserSerializer,
    UserUpdateSerializer,
)
from .tokens import issue_token, revoke_all


class LoginView(APIView):
    authentication_classes: list = []
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "login"

    def post(self, request):
        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = authenticate(
            request,
            username=serializer.validated_data["username"],
            password=serializer.validated_data["password"],
        )
        # ModelBackend returns None for inactive users too: one generic message
        # avoids revealing which usernames exist or are deactivated.
        if user is None:
            return Response(
                {"detail": "Invalid username or password."}, status=status.HTTP_401_UNAUTHORIZED
            )
        key = issue_token(user)
        user.last_login = timezone.now()
        user.save(update_fields=["last_login"])
        return Response({"token": key, "user": UserSerializer(user).data})


class LogoutView(APIView):
    def post(self, request):
        if request.auth is not None:
            request.auth.delete()  # only this session's token
        return Response(status=status.HTTP_204_NO_CONTENT)


class MeView(APIView):
    def get(self, request):
        return Response(UserSerializer(request.user).data)


def _editable_target(request, pk: int) -> User:
    target = get_object_or_404(User, pk=pk)
    if target.role == Role.ADMIN:
        raise PermissionDenied("Admin accounts cannot be modified from the application.")
    return target


class UserListCreateView(APIView):
    permission_classes = [IsAdminRole]

    def get(self, request):
        return Response(UserSerializer(User.objects.all(), many=True).data)

    def post(self, request):
        serializer = UserCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        return Response(UserSerializer(user).data, status=status.HTTP_201_CREATED)


class UserDetailView(APIView):
    permission_classes = [IsAdminRole]

    def get(self, request, pk: int):
        return Response(UserSerializer(get_object_or_404(User, pk=pk)).data)

    @transaction.atomic
    def patch(self, request, pk: int):
        target = _editable_target(request, pk)
        serializer = UserUpdateSerializer(target, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        # Revoking access or changing role invalidates existing sessions so the
        # new permissions apply immediately rather than at token expiry.
        if "is_active" in serializer.validated_data or "role" in serializer.validated_data:
            revoke_all(user)
        return Response(UserSerializer(user).data)


class UserSetPasswordView(APIView):
    permission_classes = [IsAdminRole]

    @transaction.atomic
    def post(self, request, pk: int):
        target = _editable_target(request, pk)
        serializer = SetPasswordSerializer(data=request.data, context={"target": target})
        serializer.is_valid(raise_exception=True)
        target.set_password(serializer.validated_data["password"])
        target.save(update_fields=["password"])
        revoke_all(target)
        return Response(status=status.HTTP_204_NO_CONTENT)

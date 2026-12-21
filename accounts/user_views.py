"""Users management. Owner only (checked by IsOwner on every view)."""
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from core.activity import log_activity
from core.demo import NOT_IN_DEMO, NotInDemo, is_demo_account
from core.models import ActivityLog
from core.permissions import IsOwner

from .models import User
from .serializers import (
    ResetPasswordSerializer, SetActiveSerializer, UserCreateSerializer, UserEditSerializer, user_json,
)

Action = ActivityLog.Action


def _not_yourself(request, user):
    """The Owner manages OTHER people here. Own details are changed in My Profile.
    This also guarantees there is always at least one active Owner left."""
    if user.pk == request.user.pk:
        return Response({"detail": "You cannot do this on your own account."}, status=status.HTTP_400_BAD_REQUEST)
    return None


def _demo_account(user):
    """In the demo, the sample accounts cannot be edited, deactivated or locked out."""
    if is_demo_account(user):
        return Response({"detail": NOT_IN_DEMO}, status=status.HTTP_403_FORBIDDEN)
    return None


class UserListCreateView(APIView):
    permission_classes = [IsOwner]

    def get(self, request):
        return Response({"users": [user_json(u) for u in User.objects.all()]})

    def post(self, request):
        data = UserCreateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        d = data.validated_data
        user = User(username=d["username"], name=d["name"], email=d["email"], phone=d["phone"], role=d["role"])
        user.set_password(d["temp_password"])
        user.must_change_password = True  # they choose their own password at first login
        user.save()
        log_activity(request.user, Action.USER_ADDED,
                     f"{user.name} added as {user.get_role_display()} (username {user.username})")
        return Response({"user": user_json(user)}, status=status.HTTP_201_CREATED)


class UserDetailView(APIView):
    permission_classes = [IsOwner]

    def patch(self, request, pk):
        user = get_object_or_404(User, pk=pk)
        if (blocked := _not_yourself(request, user) or _demo_account(user)):
            return blocked
        data = UserEditSerializer(user, data=request.data)
        data.is_valid(raise_exception=True)
        d = data.validated_data
        old_role, old_email = user.get_role_display(), user.email
        details_changed = (user.name, user.email, user.phone) != (d["name"], d["email"], d["phone"])
        user.name, user.email, user.phone, user.role = d["name"], d["email"], d["phone"], d["role"]
        user.save()
        if user.get_role_display() != old_role:
            log_activity(request.user, Action.ROLE_CHANGED,
                         f"{user.name}: {old_role} → {user.get_role_display()}", warn=True)
        if user.email != old_email:
            # The password reset code goes to this address, so the change is highlighted.
            log_activity(request.user, Action.PROFILE_UPDATED,
                         f"{user.name}'s email changed from {old_email} to {user.email}", warn=True)
        elif details_changed:
            log_activity(request.user, Action.PROFILE_UPDATED, f"{user.name}'s details updated")
        return Response({"user": user_json(user)})


class UserSetActiveView(APIView):
    permission_classes = [IsOwner]

    def post(self, request, pk):
        user = get_object_or_404(User, pk=pk)
        if (blocked := _not_yourself(request, user) or _demo_account(user)):
            return blocked
        data = SetActiveSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        active = data.validated_data["active"]
        if user.is_active != active:
            user.is_active = active
            user.save()
            if active:
                log_activity(request.user, Action.USER_ACTIVATED, f"{user.name} activated")
            else:
                log_activity(request.user, Action.USER_DEACTIVATED, f"{user.name} deactivated", warn=True)
        return Response({"user": user_json(user)})


class UserResetPasswordView(APIView):
    """Give a user a new temporary password. They must set their own at the next login."""

    permission_classes = [IsOwner, NotInDemo]  # nobody's password is changed from the demo

    def post(self, request, pk):
        user = get_object_or_404(User, pk=pk)
        if (blocked := _not_yourself(request, user)):
            return blocked
        data = ResetPasswordSerializer(data=request.data, context={"user": user})
        data.is_valid(raise_exception=True)
        user.set_password(data.validated_data["temp_password"])
        user.must_change_password = True
        user.save()  # the new password also logs the user out of any open session
        log_activity(request.user, Action.PASSWORD_RESET, f"Temporary password set for {user.name}", warn=True)
        return Response({"user": user_json(user)})

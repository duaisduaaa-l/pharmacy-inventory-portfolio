from django.urls import path

from . import user_views, views

urlpatterns = [
    # Login and password
    path("auth/login/", views.LoginView.as_view()),
    path("auth/logout/", views.LogoutView.as_view()),
    path("auth/set-password/", views.SetFirstPasswordView.as_view()),
    path("auth/change-password/", views.ChangePasswordView.as_view()),
    path("auth/forgot/request/", views.ForgotRequestView.as_view()),
    path("auth/forgot/verify/", views.ForgotVerifyView.as_view()),
    # My Profile
    path("auth/me/", views.MeView.as_view()),
    path("auth/me/photo/", views.MyPhotoView.as_view()),
    path("users/<int:pk>/photo/", views.UserPhotoView.as_view()),
    # Users management (Owner only)
    path("users/", user_views.UserListCreateView.as_view()),
    path("users/<int:pk>/", user_views.UserDetailView.as_view()),
    path("users/<int:pk>/set-active/", user_views.UserSetActiveView.as_view()),
    path("users/<int:pk>/reset-password/", user_views.UserResetPasswordView.as_view()),
]

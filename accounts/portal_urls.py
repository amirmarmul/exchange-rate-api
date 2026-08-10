from django.urls import path
from . import portal

urlpatterns = [
    path('', portal.landing, name='landing'),
    path('status/', portal.status_page, name='status-page'),
    path('mcp/', portal.mcp_page, name='mcp-page'),
    path('llms.txt', portal.llms_txt, name='llms-txt'),
    path('accounts/register/', portal.register_page, name='portal-register'),
    path('accounts/login/', portal.login_page, name='portal-login'),
    path('accounts/login/confirm/<str:token>/', portal.login_confirm, name='portal-login-confirm'),
    path('accounts/dashboard/', portal.dashboard, name='portal-dashboard'),
    path('accounts/profile/', portal.update_profile, name='portal-update-profile'),
    path('accounts/regenerate-key/', portal.regenerate_key, name='portal-regenerate-key'),
    path('accounts/logout/', portal.logout_view, name='portal-logout'),
]

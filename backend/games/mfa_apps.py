from django.contrib.admin.apps import AdminConfig


class GamingAdminConfig(AdminConfig):
    default_site = "games.mfa_admin.GamingAdminSite"

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import TestCase
from django.urls import reverse


class AdminThemeTests(TestCase):
    def test_theme_applies_to_login_and_remains_scoped_to_the_admin(self):
        login = self.client.get(reverse("admin:login"))
        self.assertContains(login, "admin/css/gaming_novasoft.css")
        self.assertContains(login, "Gaming-NovaSoft-logo.svg")
        self.assertContains(login, "<h1>Iniciar sesión</h1>", html=True)
        self.assertNotContains(self.client.get(reverse("games:catalog")), "admin/css/gaming_novasoft.css")

    def test_dashboard_cards_respect_model_and_cover_permissions(self):
        user = get_user_model().objects.create_user(username="catalog-reader-theme", is_staff=True)
        user.user_permissions.add(Permission.objects.get(
            content_type__app_label="games", codename="view_game",
        ))
        self.client.force_login(user)
        dashboard = self.client.get(reverse("admin:index"))
        games_url = reverse("admin:games_game_changelist")
        self.assertContains(dashboard, f'<h3><a href="{games_url}">Videojuegos</a></h3>', html=True)
        self.assertNotContains(dashboard, f'<h3><a href="{games_url}">Portadas</a></h3>', html=True)
        self.assertNotContains(dashboard, reverse("admin:games_gamedemo_changelist"))
        add_url = reverse("admin:games_game_add")
        self.assertNotContains(dashboard, add_url)
        self.assertEqual(self.client.get(add_url).status_code, 403)

        user.user_permissions.add(Permission.objects.get(
            content_type__app_label="games", codename="add_game",
        ))
        dashboard = self.client.get(reverse("admin:index"))
        self.assertContains(dashboard, f'class="admin-card-action" href="{add_url}"')
        self.assertContains(dashboard, '<span class="admin-card-action-icon" aria-hidden="true">+</span>', html=True)
        self.assertEqual(self.client.get(add_url).status_code, 200)

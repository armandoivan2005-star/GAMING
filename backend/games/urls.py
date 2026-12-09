from django.urls import path

from . import views


app_name = "games"

urlpatterns = [
    path("", views.catalog, name="catalog"),
    path("robots.txt", views.robots, name="robots"),
    path("sitemap.xml", views.sitemap, name="sitemap"),
    path("juegos/<slug:slug>/", views.detail, name="detail"),
    path("juegos/<slug:slug>/portada/", views.cover, name="cover"),
    path("juegos/<slug:slug>/descargas/<int:version_id>/", views.installer, name="installer"),
]

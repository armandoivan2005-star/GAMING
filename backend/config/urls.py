from django.contrib import admin
from django.urls import include, path

admin.site.site_header = "Gaming NovaSoft"
admin.site.site_title = "Gaming NovaSoft Admin"
admin.site.index_title = "Catálogo de videojuegos"
admin.site.site_url = "/"

urlpatterns = [
    path("admin/", admin.site.urls),
    path("", include("games.urls")),
]

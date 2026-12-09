import django.core.validators
import games.models
from django.db import migrations, models


def apply_original_artwork(apps, schema_editor):
    game = apps.get_model("games", "Game")
    entries = {
        "mishiro": (
            "MISHIRO", "y los Pecesitos Matemáticos", "blue",
            "Mishiro, un gato aventurero, en un mundo pixel art.",
        ),
        "don-julio": (
            "Don Julio", "El Último Machetazo", "warm",
            "Don Julio empuña un machete frente a criaturas sobrenaturales.",
        ),
    }
    for slug, (display_name, subtitle, theme, cover_alt) in entries.items():
        games = game.objects.using(schema_editor.connection.alias).filter(slug=slug)
        games.update(display_name=display_name, theme=theme, cover=slug, cover_alt=cover_alt)
        games.filter(subtitle="").update(subtitle=subtitle)


class Migration(migrations.Migration):
    dependencies = [("games", "0001_initial")]

    operations = [
        migrations.AddField(
            model_name="game", name="display_name",
            field=models.CharField(blank=True, max_length=80, verbose_name="nombre corto de cartelera"),
        ),
        migrations.AddField(
            model_name="game", name="cover",
            field=models.CharField(
                blank=True, choices=[("mishiro", "Mishiro"), ("don-julio", "Don Julio")],
                max_length=32, verbose_name="portada local",
            ),
        ),
        migrations.AddField(
            model_name="game", name="cover_alt",
            field=models.CharField(blank=True, max_length=180, verbose_name="texto alternativo de portada"),
        ),
        migrations.AddField(
            model_name="game", name="theme",
            field=models.CharField(
                choices=[("default", "NovaSoft"), ("blue", "Azul"), ("warm", "Cálido")],
                default="default", blank=True, max_length=12, verbose_name="tema visual",
            ),
        ),
        migrations.AlterField(
            model_name="distributionchannel", name="external_url",
            field=models.URLField(
                blank=True, max_length=500, verbose_name="URL externa",
                help_text="Usa HTTPS. Los canales disponibles necesitan una URL. Android se distribuye mediante Google Play.",
                validators=[django.core.validators.URLValidator(schemes=["https"]), games.models.validate_url_without_credentials],
            ),
        ),
        migrations.RunPython(apply_original_artwork, migrations.RunPython.noop),
    ]

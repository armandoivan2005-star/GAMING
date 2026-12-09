from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("games", "0004_web_demos")]

    operations = [
        migrations.CreateModel(
            name="AdminLoginBucket",
            fields=[
                ("key", models.CharField(max_length=64, primary_key=True, serialize=False)),
                ("expires_at", models.DateTimeField(db_index=True)),
                ("attempts", models.PositiveIntegerField(default=0)),
            ],
        ),
    ]

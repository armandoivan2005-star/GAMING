from django.core.management.base import BaseCommand, CommandError
from django.db.models import Q
from django.utils import timezone

from games.admin_login import account_identity, bucket_key, ip_identity
from games.models import AdminLoginBucket


class Command(BaseCommand):
    help = "Limpia límites de acceso específicos o elimina contadores vencidos."

    def add_arguments(self, parser):
        parser.add_argument("--clear-user")
        parser.add_argument("--clear-ip")
        parser.add_argument("--prune", action="store_true")

    def handle(self, *args, **options):
        keys = []
        if options["clear_user"]:
            keys.append(bucket_key("account", account_identity(options["clear_user"])))
        if options["clear_ip"]:
            try:
                keys.append(bucket_key("ip", ip_identity(options["clear_ip"])))
            except ValueError:
                raise CommandError("Indica una dirección IP válida.") from None
        if not (keys or options["prune"]):
            raise CommandError("Indica --clear-user, --clear-ip o --prune.")
        matching = Q(pk__in=keys)
        if options["prune"]:
            matching |= Q(expires_at__lte=timezone.now())
        count, _ = AdminLoginBucket.objects.filter(matching).delete()
        self.stdout.write(f"Contadores eliminados: {count}")

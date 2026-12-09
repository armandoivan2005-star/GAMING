import re
from datetime import timedelta
from getpass import GetPassWarning, getpass
from uuid import uuid4
from warnings import catch_warnings, simplefilter

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone
from django.utils.crypto import constant_time_compare
from django.views.decorators.debug import sensitive_variables

from games import mfa
from games.mfa_models import AdminMFA


class Command(BaseCommand):
    help = "Habilita la recuperación asistida para una cuenta MFA existente. Requiere verificación de identidad."

    def add_arguments(self, parser):
        parser.add_argument("--user", required=True)
        parser.add_argument("--reference", required=True)
        parser.add_argument("--identity-verified", action="store_true")

    @sensitive_variables()
    def handle(self, *args, **options):
        reference = options["reference"]
        if not options["identity_verified"] or not re.fullmatch(r"[A-Z]{2,8}-[0-9]{1,24}", reference):
            raise CommandError("Verifica la identidad por el canal interno e indica la referencia de auditoría.")
        user = get_user_model().objects.filter(username=options["user"], is_staff=True, is_active=True).first()
        if not user or not AdminMFA.objects.filter(user=user).exists():
            raise CommandError("La cuenta activa no tiene MFA configurada.")
        try:
            with catch_warnings():
                simplefilter("error", GetPassWarning)
                code = getpass("Código provisional generado con un gestor seguro: ")
                confirm = getpass("Vuelve a introducir el código provisional: ")
        except (GetPassWarning, EOFError):
            raise CommandError("Usa una terminal interactiva con entrada oculta.") from None
        if not mfa.RECOVERY_PATTERN.fullmatch(code) or not constant_time_compare(code, confirm):
            raise CommandError("Los códigos no coinciden o el formato no es válido.")
        with transaction.atomic():
            device = AdminMFA.objects.select_for_update().get(user=user)
            device.codes.all().delete()
            mfa.recovery_entry(device, code).save()
            device.encrypted_seed = ""
            device.generation = uuid4()
            device.last_step = -1
            device.assistance_until = timezone.now() + timedelta(minutes=15)
            device.save(update_fields=["encrypted_seed", "generation", "last_step", "assistance_until"])
            mfa.audit("mfa.assisted_recovery", user.pk, reference)
        self.stdout.write("Recuperación registrada. El código caduca en 15 minutos y solo permite enrolar un dispositivo.")

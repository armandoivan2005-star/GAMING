from uuid import uuid4

from django.conf import settings
from django.db import models


class AdminMFA(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, primary_key=True)
    encrypted_seed = models.TextField()
    generation = models.UUIDField(default=uuid4)
    last_step = models.BigIntegerField(default=-1)
    assistance_until = models.DateTimeField(null=True)


class AdminRecoveryCode(models.Model):
    device = models.ForeignKey(AdminMFA, on_delete=models.CASCADE, related_name="codes")
    selector = models.CharField(max_length=12, unique=True)
    digest = models.CharField(max_length=128)


class AdminSecurityEvent(models.Model):
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    event = models.CharField(max_length=40)
    reference = models.CharField(max_length=40, blank=True)
    occurred_at = models.DateTimeField(auto_now_add=True, db_index=True)

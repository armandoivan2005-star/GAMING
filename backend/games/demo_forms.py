from django import forms

from .demo_archive import inspect_upload
from .media_forms import MediaForm
from .media_storage import MediaError
from .models import GameDemo


class DemoMediaForm(MediaForm):
    demo_upload = forms.FileField(
        label="Paquete ZIP", required=False, widget=forms.ClearableFileInput(attrs={"accept": ".zip"}),
        help_text="Adjunta una exportación Web. Guarda primero y valida después desde el listado de demos.",
    )

    class Meta:
        model = GameDemo
        fields = "__all__"

    def clean_demo_upload(self):
        upload = self.cleaned_data.get("demo_upload")
        if upload:
            if not self.media_request.user.has_perm("games.upload_demo"):
                raise forms.ValidationError("Tu cuenta no tiene permiso para subir ZIP.")
            if self.instance.package_key:
                raise forms.ValidationError("La revisión ya tiene un paquete. Crea otra revisión para sustituirlo.")
            try:
                inspect_upload(upload)
            except MediaError as error:
                raise forms.ValidationError(str(error)) from error
        return upload

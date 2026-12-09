from django import forms

from .media_storage import cover_format, validate_installer
from .models import Game, GameCover, GameVersion, PublicationStatus


class MediaForm(forms.ModelForm):
    def __init__(self, *args, media_request, **kwargs):
        self.media_request = media_request
        super().__init__(*args, **kwargs)

    def clean(self):
        cleaned = super().clean()
        error = getattr(self.media_request, "media_upload_error", "")
        if error:
            raise forms.ValidationError(error)
        return cleaned


class GameMediaForm(MediaForm):
    cover_upload = forms.FileField(
        label="Subir portada", required=False,
        widget=forms.ClearableFileInput(attrs={"accept": ".png,.jpg,.jpeg,.webp"}),
        help_text="Añade una versión al historial. Puedes conservar la portada activa.",
    )
    activate_uploaded_cover = forms.BooleanField(label="Activar la portada que estoy subiendo", required=False)

    class Meta:
        model = Game
        fields = "__all__"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if "current_cover" in self.fields:
            self.fields["current_cover"].queryset = (
                GameCover.objects.filter(game=self.instance) if self.instance.pk else GameCover.objects.none()
            )

    def clean_cover_upload(self):
        upload = self.cleaned_data.get("cover_upload")
        if upload:
            self.cover_suffix = cover_format(upload)
        return upload

    def clean(self):
        cleaned = super().clean()
        user = self.media_request.user
        if self.files.get("cover_upload") is not None and not user.has_perm("games.upload_gamecover"):
            raise forms.ValidationError("Tu cuenta no tiene permiso para subir portadas.")
        if cleaned.get("activate_uploaded_cover") and not cleaned.get("cover_upload"):
            raise forms.ValidationError("Selecciona un archivo para activar una portada nueva.")
        return cleaned


class VersionMediaForm(MediaForm):
    installer_upload = forms.FileField(
        label="Subir instalador Windows", required=False,
        widget=forms.ClearableFileInput(attrs={"accept": ".exe"}),
        help_text="Guarda primero como borrador. La publicación es una acción aparte en el listado de versiones.",
    )

    class Meta:
        model = GameVersion
        fields = "__all__"

    def clean_installer_upload(self):
        upload = self.cleaned_data.get("installer_upload")
        if upload:
            validate_installer(upload)
        return upload

    def clean(self):
        cleaned = super().clean()
        if self.files.get("installer_upload") is None:
            return cleaned
        if not self.media_request.user.has_perm("games.upload_installer"):
            raise forms.ValidationError("Tu cuenta no tiene permiso para subir instaladores.")
        platform = cleaned.get("platform")
        if not platform or platform.code != "windows" or not platform.is_active:
            raise forms.ValidationError("Selecciona la plataforma Windows activa.")
        if self.instance.installer_key or (
            self.instance.pk and self.instance.status != PublicationStatus.DRAFT
        ) or cleaned.get("status") != PublicationStatus.DRAFT or cleaned.get("published_at"):
            raise forms.ValidationError("Adjunta el archivo únicamente a una versión pendiente que todavía no tiene instalador.")
        return cleaned

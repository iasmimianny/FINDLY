"""Serializers do app de itens.

Separação leitura/escrita:

- ``FoundItemSerializer`` / ``LostReportSerializer``: representação pública
  (inclui ``public_code``, status e fotos).
- ``*WriteSerializer``: campos editáveis. ``to_representation`` devolve a versão
  completa, para que ``POST``/``PATCH`` já retornem o recurso atualizado.
- ``ItemPhotoUploadSerializer``: recebe o multipart e delega o processamento ao
  ``services.photo_service``.
"""

from __future__ import annotations

from datetime import timedelta

from django.utils import timezone
from rest_framework import serializers

from apps.users.models import User
from services.photo_service import PhotoValidationError, process_upload, validate_upload

from .models import (
    Category,
    FoundItem,
    ItemPhoto,
    ItemStatus,
    LostReport,
    LostReportStatus,
)

# Tolera pequenos desvios de relógio entre cliente e servidor.
FUTURE_TOLERANCE = timedelta(minutes=5)


class ReporterSerializer(serializers.ModelSerializer):
    """Dados públicos de quem cadastrou (sem e-mail/telefone)."""

    class Meta:
        model = User
        fields = ("id", "full_name")
        read_only_fields = fields


class ItemPhotoSerializer(serializers.ModelSerializer):
    uploaded_by = serializers.PrimaryKeyRelatedField(read_only=True)
    image = serializers.SerializerMethodField()

    class Meta:
        model = ItemPhoto
        fields = ("id", "image", "uploaded_by", "created_at")
        read_only_fields = ("id", "uploaded_by", "created_at")

    def get_image(self, obj) -> str | None:
        if not obj.image:
            return None
        try:
            url = obj.image.url
        except Exception:
            return None
        # Retorna URL relativa para funcionar com proxy /media no frontend e evitar host interno.
        if url.startswith("http://") or url.startswith("https://"):
            from urllib.parse import urlsplit

            parts = urlsplit(url)
            return parts.path or url
        return url


class FoundItemSerializer(serializers.ModelSerializer):
    """Representação de um achado.

    Para usuários não relacionados, omite detalhes sensíveis usados em validação
    antifraude (descrição completa e local exato).
    """

    reported_by = ReporterSerializer(read_only=True)
    category_display = serializers.CharField(
        source="get_category_display", read_only=True
    )
    status_display = serializers.CharField(source="get_status_display", read_only=True)
    photos = ItemPhotoSerializer(many=True, read_only=True)

    class Meta:
        model = FoundItem
        fields = (
            "id",
            "public_code",
            "reported_by",
            "title",
            "description",
            "category",
            "category_display",
            "found_at",
            "found_location",
            "status",
            "status_display",
            "photos",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields

    def to_representation(self, instance):
        data = super().to_representation(instance)
        request = self.context.get("request")
        user = getattr(request, "user", None)
        privileged = bool(
            user
            and user.is_authenticated
            and (
                user.is_admin or user.is_operator or instance.reported_by_id == user.pk
            )
        )
        if not privileged:
            data["description"] = ""
            data["found_location"] = ""
        return data


class FoundItemWriteSerializer(serializers.ModelSerializer):
    """Criação/edição de achados (autor, operador ou admin)."""

    lost_report_code = serializers.SlugRelatedField(
        source="lost_report",
        slug_field="public_code",
        queryset=LostReport.objects.filter(status=LostReportStatus.ABERTO),
        required=False,
        write_only=True,
        error_messages={
            "does_not_exist": "O código informado não corresponde a um alerta aberto.",
        },
    )

    class Meta:
        model = FoundItem
        fields = (
            "title",
            "description",
            "category",
            "found_at",
            "found_location",
            "lost_report_code",
        )

    def validate_found_at(self, value):
        if value > timezone.now() + FUTURE_TOLERANCE:
            raise serializers.ValidationError(
                "A data do achado não pode estar no futuro."
            )
        return value

    def validate_lost_report_code(self, value):
        if self.instance is not None:
            raise serializers.ValidationError(
                "O vínculo com o alerta só pode ser definido no cadastro do achado."
            )
        return value

    def to_representation(self, instance):
        return FoundItemSerializer(instance, context=self.context).data


class FoundItemStatusSerializer(serializers.Serializer):
    """Corpo de ``POST /api/items/found/{code}/status/``."""

    status = serializers.ChoiceField(choices=ItemStatus.choices)


class LostReportSerializer(serializers.ModelSerializer):
    """Representação de um alerta de perda.

    Para usuários não relacionados, omite o local exato da perda (dado sensível
    usado na validação de propriedade). A descrição permanece visível a
    usuários autenticados.
    """

    owner = ReporterSerializer(read_only=True)
    category_display = serializers.CharField(
        source="get_category_display", read_only=True
    )
    status_display = serializers.CharField(source="get_status_display", read_only=True)

    class Meta:
        model = LostReport
        fields = (
            "id",
            "public_code",
            "owner",
            "title",
            "description",
            "category",
            "category_display",
            "lost_at",
            "lost_location",
            "contact_note",
            "status",
            "status_display",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields

    def to_representation(self, instance):
        data = super().to_representation(instance)
        request = self.context.get("request")
        user = getattr(request, "user", None)
        privileged = bool(
            user
            and user.is_authenticated
            and (user.is_admin or user.is_operator or instance.owner_id == user.pk)
        )
        if not privileged:
            data["lost_location"] = ""
        return data


class LostReportWriteSerializer(serializers.ModelSerializer):
    """Criação/edição de alertas de perda."""

    class Meta:
        model = LostReport
        fields = (
            "title",
            "description",
            "category",
            "lost_at",
            "lost_location",
            "contact_note",
        )

    def validate_lost_at(self, value):
        if value > timezone.now() + FUTURE_TOLERANCE:
            raise serializers.ValidationError(
                "A data da perda não pode estar no futuro."
            )
        return value

    def to_representation(self, instance):
        return LostReportSerializer(instance, context=self.context).data


class ItemPhotoUploadSerializer(serializers.Serializer):
    """Upload de uma foto (multipart/form-data)."""

    image = serializers.ImageField()

    def validate_image(self, value):
        try:
            validate_upload(value)
        except PhotoValidationError as exc:
            raise serializers.ValidationError(str(exc)) from exc
        return value

    def create(self, validated_data):
        item: FoundItem = self.context["item"]
        request = self.context["request"]
        processed = process_upload(validated_data["image"])
        return ItemPhoto.objects.create(
            item=item,
            image=processed,
            uploaded_by=request.user,
        )


__all__ = [
    "Category",
    "FoundItemSerializer",
    "FoundItemStatusSerializer",
    "FoundItemWriteSerializer",
    "ItemPhotoSerializer",
    "ItemPhotoUploadSerializer",
    "LostReportSerializer",
    "LostReportStatus",
    "LostReportWriteSerializer",
    "ReporterSerializer",
]

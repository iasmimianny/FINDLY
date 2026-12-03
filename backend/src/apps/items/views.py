"""Views do app de itens.

Rotas montadas em ``/api/items/`` (ver ``urls.py``):

- ``GET/POST /api/items/found/`` — listagem e cadastro de achados.
- ``GET/PATCH /api/items/found/{public_code}/`` — detalhe/edição.
- ``POST /api/items/found/{public_code}/status/`` — transição de status.
- ``POST /api/items/found/{public_code}/photos/`` — upload de foto.
- ``DELETE /api/items/found/{public_code}/photos/{photo_id}/`` — remover foto.
- ``GET/POST /api/items/lost/`` — alertas de perda.
- ``GET/PATCH /api/items/lost/{public_code}/`` — detalhe/edição.
- ``POST /api/items/lost/{public_code}/cancel/`` — cancelar alerta.
"""

from __future__ import annotations

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django_filters.rest_framework import DjangoFilterBackend
from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.filters import OrderingFilter, SearchFilter
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from apps.users.permissions import IsOperatorOrAdmin
from services import notification_service

from .filters import FoundItemFilter, LostReportFilter
from .models import FoundItem, ItemPhoto, ItemStatus, LostReport, LostReportStatus
from .permissions import (
    CanEditLostReport,
    CanManageItemPhotos,
    IsReporterOrOperatorOrAdmin,
)
from .serializers import (
    FoundItemSerializer,
    FoundItemStatusSerializer,
    FoundItemWriteSerializer,
    ItemPhotoSerializer,
    ItemPhotoUploadSerializer,
    LostReportSerializer,
    LostReportWriteSerializer,
)
from .services import InvalidStatusTransition, transition_found_item


class FoundItemSearchFilter(SearchFilter):
    """Evita inferência por busca em campos omitidos no mural público."""

    public_search_fields = ("title", "public_code")

    def get_search_fields(self, view, request):
        user = getattr(request, "user", None)
        # Alinhado ao BooleanWidget do django-filter: não aceitar "yes".
        mine = str(request.query_params.get("mine", "")).lower() in {"1", "true"}
        if (
            user
            and user.is_authenticated
            and (user.is_admin or user.is_operator or mine)
        ):
            return view.search_fields
        return list(self.public_search_fields)


class LostReportSearchFilter(SearchFilter):
    """Evita inferência do local exato de alertas de terceiros pela busca.

    O local só é pesquisável nos próprios alertas do usuário; operadores e
    administradores mantêm a busca completa.
    """

    public_search_fields = ("title", "description", "public_code")

    def _privileged(self, request) -> bool:
        user = getattr(request, "user", None)
        return bool(
            user and user.is_authenticated and (user.is_admin or user.is_operator)
        )

    def get_search_fields(self, view, request):
        if self._privileged(request):
            return view.search_fields
        return list(self.public_search_fields)

    def filter_queryset(self, request, queryset, view):
        term = request.query_params.get(self.search_param, "").strip()
        if not term or self._privileged(request):
            return super().filter_queryset(request, queryset, view)

        user = getattr(request, "user", None)
        public_q = Q()
        for field in self.public_search_fields:
            public_q |= Q(**{f"{field}__icontains": term})

        if user and user.is_authenticated:
            # O dono ainda pode localizar os próprios alertas pelo local.
            return queryset.filter(
                public_q | Q(owner=user, lost_location__icontains=term)
            )

        return queryset.filter(public_q)


@extend_schema_view(
    list=extend_schema(
        tags=["items"],
        summary="Listar itens encontrados",
        responses={200: FoundItemSerializer(many=True)},
    ),
    retrieve=extend_schema(
        tags=["items"],
        summary="Detalhar um item encontrado",
        responses={200: FoundItemSerializer},
    ),
    create=extend_schema(
        tags=["items"],
        summary="Cadastrar item encontrado",
        request=FoundItemWriteSerializer,
        responses={201: FoundItemSerializer},
    ),
    update=extend_schema(
        tags=["items"],
        summary="Editar item encontrado",
        request=FoundItemWriteSerializer,
        responses={200: FoundItemSerializer},
    ),
    partial_update=extend_schema(
        tags=["items"],
        summary="Editar parcialmente item encontrado",
        request=FoundItemWriteSerializer,
        responses={200: FoundItemSerializer},
    ),
)
class FoundItemViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.CreateModelMixin,
    mixins.UpdateModelMixin,
    viewsets.GenericViewSet,
):
    """Achados: cadastro pelo autor, edição e ciclo de vida.

    O autor edita o próprio item apenas enquanto ``REPORTADO``. Operadores e
    administradores podem editar e mudar o status. Não há exclusão: o ciclo de
    vida termina em ``DEVOLVIDO``, ``EXPIRADO`` ou ``ENCAMINHADO``.
    """

    queryset = FoundItem.objects.select_related("reported_by").prefetch_related(
        "photos"
    )

    lookup_field = "public_code"
    permission_classes = [IsAuthenticated]
    http_method_names = ["get", "post", "put", "patch", "delete", "head", "options"]

    filter_backends = [DjangoFilterBackend, FoundItemSearchFilter, OrderingFilter]
    filterset_class = FoundItemFilter
    search_fields = ["title", "description", "found_location", "public_code"]
    ordering_fields = ["created_at", "found_at", "title", "status"]
    ordering = ["-created_at"]

    def get_serializer_class(self):
        if self.action in {"create", "update", "partial_update"}:
            return FoundItemWriteSerializer

        if self.action == "change_status":
            return FoundItemStatusSerializer

        if self.action == "upload_photo":
            return ItemPhotoUploadSerializer

        return FoundItemSerializer

    def get_permissions(self):
        if self.action in {"update", "partial_update"}:
            return [IsAuthenticated(), IsReporterOrOperatorOrAdmin()]

        if self.action == "change_status":
            return [IsOperatorOrAdmin()]

        if self.action in {"upload_photo", "delete_photo"}:
            return [IsAuthenticated(), CanManageItemPhotos()]

        return [IsAuthenticated()]

    @transaction.atomic
    def perform_create(self, serializer):
        item = serializer.save(reported_by=self.request.user)

        from apps.audit.models import AuditAction
        from apps.audit.services import record_event
        from apps.operations.services import open_initial_custody

        record_event(
            item=item,
            action=AuditAction.CREATED,
            user=self.request.user,
            new_status=item.status,
        )

        # A posse física começa com quem cadastrou o achado; o evento CREATED já
        # cobre a criação (não geramos um segundo evento de custódia).
        open_initial_custody(item, self.request.user)

        # Avisa donos de alertas de perda compatíveis (agendado pós-commit).
        notification_service.notify_found_item_matches(item)

        # Avisa os funcionários sobre o novo objeto encontrado.
        notification_service.notify_staff_found_item_created(item)

    @extend_schema(
        tags=["items"],
        summary="Mudar o status do item",
        request=FoundItemStatusSerializer,
        responses={200: FoundItemSerializer},
    )
    @action(detail=True, methods=["post"], url_path="status")
    @transaction.atomic
    def change_status(self, request, public_code=None):
        """Aplica uma transição válida da máquina de estados."""

        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        target = serializer.validated_data["status"]
        if target not in {ItemStatus.EXPIRADO, ItemStatus.ENCAMINHADO}:
            raise ValidationError(
                {
                    "status": [
                        "Use a operação de custódia, aprovação ou retirada correspondente."
                    ]
                }
            )

        item = self.get_object()
        item = FoundItem.objects.select_for_update().get(pk=item.pk)
        from apps.operations.services import (
            close_item_operations,
            current_collection_point,
            require_point_responsibility,
        )

        if current_collection_point(item) is not None:
            require_point_responsibility(item, request.user)

        try:
            item = transition_found_item(
                item,
                target,
                user=request.user,
            )
            close_item_operations(item, note="Item encerrado pela equipe.")

        except InvalidStatusTransition as exc:
            raise ValidationError({"status": [str(exc)]}) from exc

        return Response(
            FoundItemSerializer(
                item,
                context=self.get_serializer_context(),
            ).data
        )

    @extend_schema(
        tags=["items"],
        summary="Enviar foto do item",
        request=ItemPhotoUploadSerializer,
        responses={201: ItemPhotoSerializer},
    )
    @action(
        detail=True,
        methods=["post"],
        url_path="photos",
        parser_classes=[MultiPartParser, FormParser],
    )
    def upload_photo(self, request, public_code=None):
        """Recebe uma imagem, remove EXIF e salva a versão comprimida."""

        item = self.get_object()
        max_photos = int(getattr(settings, "MAX_PHOTOS_PER_ITEM", 5))
        if item.photos.count() >= max_photos:
            raise ValidationError(
                {"image": [f"Este item já atingiu o limite de {max_photos} fotos."]}
            )

        serializer = self.get_serializer(
            data=request.data,
            context={**self.get_serializer_context(), "item": item},
        )

        serializer.is_valid(raise_exception=True)
        photo = serializer.save()

        return Response(
            ItemPhotoSerializer(
                photo,
                context=self.get_serializer_context(),
            ).data,
            status=status.HTTP_201_CREATED,
        )

    @extend_schema(
        tags=["items"],
        summary="Remover foto do item",
        responses={204: None},
    )
    @action(
        detail=True,
        methods=["delete"],
        url_path=r"photos/(?P<photo_id>[0-9]+)",
    )
    def delete_photo(self, request, public_code=None, photo_id=None):
        """Remove a foto do banco e do armazenamento."""

        item = self.get_object()

        photo = get_object_or_404(
            ItemPhoto,
            pk=photo_id,
            item=item,
        )

        photo.image.delete(save=False)
        photo.delete()

        return Response(status=status.HTTP_204_NO_CONTENT)


@extend_schema_view(
    list=extend_schema(
        tags=["items"],
        summary="Listar itens perdidos",
        responses={200: LostReportSerializer(many=True)},
    ),
    retrieve=extend_schema(
        tags=["items"],
        summary="Detalhar um item perdido",
        responses={200: LostReportSerializer},
    ),
    create=extend_schema(
        tags=["items"],
        summary="Registrar item perdido",
        request=LostReportWriteSerializer,
        responses={201: LostReportSerializer},
    ),
    update=extend_schema(
        tags=["items"],
        summary="Editar item perdido",
        request=LostReportWriteSerializer,
        responses={200: LostReportSerializer},
    ),
    partial_update=extend_schema(
        tags=["items"],
        summary="Editar parcialmente item perdido",
        request=LostReportWriteSerializer,
        responses={200: LostReportSerializer},
    ),
)
class LostReportViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.CreateModelMixin,
    mixins.UpdateModelMixin,
    viewsets.GenericViewSet,
):
    """Alertas de perda: o dono cria e mantém o alerta enquanto aberto."""

    queryset = LostReport.objects.select_related("owner")

    lookup_field = "public_code"
    permission_classes = [IsAuthenticated]
    http_method_names = ["get", "post", "put", "patch", "head", "options"]

    filter_backends = [DjangoFilterBackend, LostReportSearchFilter, OrderingFilter]
    filterset_class = LostReportFilter
    search_fields = ["title", "description", "lost_location", "public_code"]
    ordering_fields = ["created_at", "lost_at", "title", "status"]
    ordering = ["-created_at"]

    def get_serializer_class(self):
        if self.action in {"create", "update", "partial_update"}:
            return LostReportWriteSerializer

        return LostReportSerializer

    def get_permissions(self):
        if self.action in {"update", "partial_update", "cancel", "complete"}:
            return [IsAuthenticated(), CanEditLostReport()]

        return [IsAuthenticated()]

    @transaction.atomic
    def perform_create(self, serializer):
        report = serializer.save(owner=self.request.user)

        # Avisa o dono do alerta se já existirem achados compatíveis.
        notification_service.notify_lost_report_matches(report)

    @extend_schema(
        tags=["items"],
        summary="Cancelar alerta de perda",
        request=None,
        responses={200: LostReportSerializer},
    )
    @action(detail=True, methods=["post"], url_path="cancel")
    @transaction.atomic
    def cancel(self, request, public_code=None):
        """Marca o alerta como ``CANCELADO`` (ação do dono/admin)."""

        report = self.get_object()
        report = LostReport.objects.select_for_update().get(pk=report.pk)

        now = timezone.now()
        cancelled = LostReport.objects.filter(
            pk=report.pk,
            status=LostReportStatus.ABERTO,
        ).update(status=LostReportStatus.CANCELADO, updated_at=now)
        if not cancelled:
            raise ValidationError(
                {"status": ["Apenas alertas abertos podem ser cancelados."]}
            )

        report.status = LostReportStatus.CANCELADO
        report.updated_at = now

        return Response(
            LostReportSerializer(
                report,
                context=self.get_serializer_context(),
            ).data
        )

    @extend_schema(
        tags=["items"],
        summary="Concluir alerta de perda como encontrado",
        request=None,
        responses={200: LostReportSerializer},
    )
    @action(detail=True, methods=["post"], url_path="complete")
    @transaction.atomic
    def complete(self, request, public_code=None):
        report = self.get_object()
        report = LostReport.objects.select_for_update().get(pk=report.pk)
        if report.status != LostReportStatus.ABERTO:
            raise ValidationError(
                {"status": ["Apenas alertas abertos podem ser concluídos."]}
            )
        report.status = LostReportStatus.ENCONTRADO
        report.save(update_fields=["status", "updated_at"])
        return Response(
            LostReportSerializer(report, context=self.get_serializer_context()).data
        )

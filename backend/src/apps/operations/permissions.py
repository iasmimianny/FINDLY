"""Permissões do app de operações."""

from __future__ import annotations

from rest_framework.permissions import BasePermission


class CanViewCustody(BasePermission):
    """Histórico de custódia: autor do item, operador ou administrador."""

    message = "Apenas o autor, operadores ou administradores podem ver a custódia."

    def has_object_permission(self, request, view, obj) -> bool:
        user = request.user
        if not user or not user.is_authenticated:
            return False
        return user.is_admin or user.is_operator or obj.reported_by_id == user.pk


class CanViewClaim(BasePermission):
    """Detalhe do claim: autor do claim, operador responsável ou administrador."""

    message = (
        "Apenas o autor da reivindicação, operadores responsáveis ou administradores."
    )

    def has_object_permission(self, request, view, obj) -> bool:
        user = request.user
        if not user or not user.is_authenticated:
            return False
        if user.is_admin or obj.claimant_id == user.pk:
            return True
        if user.is_operator:
            item = obj.item
            cp_id = getattr(item, "collection_point_id", None)
            if cp_id and user.collection_points.filter(pk=cp_id).exists():
                return True
            return user.collection_points.filter(custody_records__item=item).exists()
        return False


class IsClaimantOrAdmin(BasePermission):
    """Cancelamento: apenas quem abriu o claim (ou administrador)."""

    message = "Apenas o autor da reivindicação pode cancelá-la."

    def has_object_permission(self, request, view, obj) -> bool:
        user = request.user
        if not user or not user.is_authenticated:
            return False
        return user.is_admin or obj.claimant_id == user.pk

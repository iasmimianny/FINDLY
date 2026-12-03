"""Testes da retirada via QR Code."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.audit.models import AuditAction, AuditEvent
from apps.items.models import FoundItem, ItemStatus, LostReport, LostReportStatus
from apps.operations.models import CustodyRecord, WithdrawalAuthority
from apps.operations.services import approve_claim, submit_claim, transfer_to_point

pytestmark = pytest.mark.django_db


def confirm_url() -> str:
    return reverse("operations:withdrawal-confirm")


def label_url(item) -> str:
    return reverse("operations:item-label", args=[item.public_code])


def test_confirm_requires_operator(api_client, auth_client):
    assert api_client.post(confirm_url(), {"token": "x"}).status_code == 401
    assert auth_client.post(confirm_url(), {"token": "x"}).status_code == 403


def test_confirm_requires_token(operator_client):
    response = operator_client.post(confirm_url(), {}, format="json")
    assert response.status_code == 400
    assert "token" in response.json()


def test_confirm_invalid_token(operator_client):
    response = operator_client.post(
        confirm_url(), {"token": "token-invalido"}, format="json"
    )
    assert response.status_code == 400
    assert "inválido" in response.json()["detail"].lower()


def test_confirm_valid_token_completes_withdrawal(
    operator_client, approved_claim, operator_user, point
):
    authority = WithdrawalAuthority.objects.get(claim=approved_claim)
    item = approved_claim.item

    response = operator_client.post(
        confirm_url(), {"token": authority.token}, format="json"
    )

    assert response.status_code == 200
    assert response.json()["detail"] == "Retirada confirmada."
    assert response.json()["item"]["status"] == ItemStatus.DEVOLVIDO

    item.refresh_from_db()
    assert item.status == ItemStatus.DEVOLVIDO

    authority.refresh_from_db()
    assert authority.used_at is not None

    active = CustodyRecord.objects.filter(item=item, ended_at__isnull=True)
    assert not active.exists()

    event = AuditEvent.objects.get(action=AuditAction.WITHDRAWAL_CONFIRMED)
    assert event.responsible == operator_user
    assert event.collection_point == point
    assert event.previous_status == ItemStatus.AGUARDANDO_RETIRADA
    assert event.new_status == ItemStatus.DEVOLVIDO
    assert event.metadata["claim"] == approved_claim.pk


def test_confirm_accepts_qr_payload(operator_client, approved_claim):
    authority = WithdrawalAuthority.objects.get(claim=approved_claim)
    payload = f"FINDLY:WITHDRAWAL:{authority.token}"

    response = operator_client.post(confirm_url(), {"token": payload}, format="json")

    assert response.status_code == 200
    approved_claim.item.refresh_from_db()
    assert approved_claim.item.status == ItemStatus.DEVOLVIDO


@pytest.mark.parametrize("returned_to_owner", [True, False])
def test_linked_report_leaves_open_mural_only_after_owner_withdraws(
    operator_client,
    auth_client,
    operator_user,
    common_user,
    other_user,
    point,
    found_payload,
    returned_to_owner,
):
    owner = common_user if returned_to_owner else other_user
    report = LostReport.objects.create(
        owner=owner,
        title=found_payload["title"],
        description=found_payload["description"],
        category=found_payload["category"],
        lost_at=timezone.now() - timedelta(days=1),
        lost_location=found_payload["found_location"],
    )
    created = operator_client.post(
        reverse("items:found-item-list"),
        {**found_payload, "lost_report_code": report.public_code},
        format="json",
    )
    assert created.status_code == 201, created.json()
    linked_item = FoundItem.objects.get(public_code=created.json()["public_code"])
    assert linked_item.lost_report_id == report.pk

    transfer_to_point(linked_item, point, user=operator_user)
    linked_item.refresh_from_db()
    claim = submit_claim(linked_item, common_user)
    approve_claim(claim, user=operator_user)
    mural_url = reverse("items:lost-report-list")
    open_reports = {"status": LostReportStatus.ABERTO, "search": report.public_code}
    assert auth_client.get(mural_url, open_reports).json()["count"] == 1

    authority = WithdrawalAuthority.objects.get(claim=claim)
    response = operator_client.post(
        confirm_url(), {"token": authority.token}, format="json"
    )
    assert response.status_code == 200, response.json()

    report.refresh_from_db()
    if returned_to_owner:
        assert report.status == LostReportStatus.ENCONTRADO
        assert auth_client.get(mural_url, open_reports).json()["count"] == 0
    else:
        assert report.status == LostReportStatus.ABERTO
        assert auth_client.get(mural_url, open_reports).json()["count"] == 1


def test_confirm_twice_is_rejected(operator_client, approved_claim):
    authority = WithdrawalAuthority.objects.get(claim=approved_claim)
    first = operator_client.post(
        confirm_url(), {"token": authority.token}, format="json"
    )
    assert first.status_code == 200

    second = operator_client.post(
        confirm_url(), {"token": authority.token}, format="json"
    )
    assert second.status_code == 400
    assert "já foi utilizado" in second.json()["detail"].lower()


def test_expired_token_is_rejected(operator_client, approved_claim):
    authority = WithdrawalAuthority.objects.get(claim=approved_claim)
    authority.expires_at = timezone.now() - timedelta(minutes=1)
    authority.save(update_fields=["expires_at"])

    response = operator_client.post(
        confirm_url(), {"token": authority.token}, format="json"
    )

    assert response.status_code == 400
    assert "expirou" in response.json()["detail"].lower()
    approved_claim.item.refresh_from_db()
    assert approved_claim.item.status == ItemStatus.AGUARDANDO_RETIRADA


def test_claim_must_be_approved(operator_client, pending_claim, operator_user):
    authority = WithdrawalAuthority.objects.create(
        claim=pending_claim,
        expires_at=timezone.now() + timedelta(hours=1),
        created_by=operator_user,
    )

    response = operator_client.post(
        confirm_url(), {"token": authority.token}, format="json"
    )

    assert response.status_code == 400
    assert "não está aprovada" in response.json()["detail"].lower()


def test_item_must_be_awaiting_pickup(operator_client, approved_claim, operator_user):
    authority = WithdrawalAuthority.objects.get(claim=approved_claim)
    item = approved_claim.item
    item.status = ItemStatus.EM_CUSTODIA
    item.save(update_fields=["status"])

    response = operator_client.post(
        confirm_url(), {"token": authority.token}, format="json"
    )

    assert response.status_code == 400
    assert "não está aguardando" in response.json()["detail"].lower()


def test_approve_claim_does_not_create_public_media(approved_claim):
    authority = WithdrawalAuthority.objects.get(claim=approved_claim)
    assert authority.token
    assert not authority.qr_image


def test_item_label_returns_png(auth_client, found_item):
    response = auth_client.get(label_url(found_item))

    assert response.status_code == 200
    assert response["Content-Type"] == "image/png"
    assert response.content[:8] == b"\x89PNG\r\n\x1a\n"


def test_item_label_permissions(other_client, operator_client, found_item):
    assert other_client.get(label_url(found_item)).status_code == 403
    assert operator_client.get(label_url(found_item)).status_code == 200


def test_item_label_requires_authentication(api_client, found_item):
    assert api_client.get(label_url(found_item)).status_code == 401


def test_claimant_can_read_own_active_token_and_unrelated_user_cannot(
    operator_client, auth_client, other_client, approved_claim
):
    # approved_claim.claimant is other_user (other_client)
    url = reverse("operations:claim-detail", args=[approved_claim.pk])
    operator_response = operator_client.get(url)

    assert operator_response.status_code == 200
    withdrawal = operator_response.json()["withdrawal"]
    assert withdrawal["is_valid"] is True
    assert withdrawal["token"] is None  # operador responsável não recebe token

    claimant_response = other_client.get(url)
    assert claimant_response.status_code == 200
    assert (
        claimant_response.json()["withdrawal"]["token"]
        == approved_claim.withdrawal.token
    )

    # usuário comum sem relação não deve acessar
    assert auth_client.get(url).status_code == 403


def test_terminal_item_cannot_be_claimed_after_withdrawal(
    operator_client, approved_claim, other_client
):
    authority = WithdrawalAuthority.objects.get(claim=approved_claim)
    operator_client.post(confirm_url(), {"token": authority.token}, format="json")

    response = other_client.post(
        reverse("operations:item-claims", args=[approved_claim.item.public_code]),
        {"message": "Quero reivindicar."},
        format="json",
    )
    assert response.status_code == 400


def test_direct_service_approval_requires_custody(
    found_item, operator_user, common_user
):
    from apps.operations.models import Claim
    from apps.operations.services import InvalidClaim

    claim = Claim.objects.create(item=found_item, claimant=common_user)
    with pytest.raises(InvalidClaim):
        approve_claim(claim, user=operator_user)


def test_staff_can_reissue_only_expired_authorization(
    approved_claim, operator_client, other_client
):
    authority = approved_claim.withdrawal
    old_token = authority.token
    url = reverse("operations:claim-reissue", args=[approved_claim.pk])
    assert other_client.post(url, {}, format="json").status_code == 403
    assert operator_client.post(url, {}, format="json").status_code == 400

    authority.expires_at = timezone.now() - timedelta(seconds=1)
    authority.save(update_fields=["expires_at"])
    response = operator_client.post(url, {}, format="json")
    assert response.status_code == 200
    assert response.json()["withdrawal"]["token"] is None
    authority.refresh_from_db()
    assert authority.token != old_token
    assert authority.is_valid
    assert AuditEvent.objects.filter(
        item=approved_claim.item, action=AuditAction.WITHDRAWAL_REISSUED
    ).exists()
    assert (
        operator_client.post(
            confirm_url(), {"token": old_token}, format="json"
        ).status_code
        == 400
    )
    assert (
        operator_client.post(
            confirm_url(), {"token": authority.token}, format="json"
        ).status_code
        == 200
    )

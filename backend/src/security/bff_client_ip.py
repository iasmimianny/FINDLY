"""Aplica IP real do cliente enviado pelo BFF apenas sob contrato confiável.

O BFF (Next.js server) chama o Django internamente. Para throttling/honeypot
não colapsarem no IP do BFF, o BFF envia:
- X-Findly-Client-IP: IP do cliente
- X-Findly-BFF-Secret: segredo compartilhado

Aceitamos somente quando:
- segredo configurado e corresponde;
- REMOTE_ADDR da conexão é confiável (BFF_TRUSTED_PROXIES/localhost);
- IP informado é válido.

Nunca confiar em X-Forwarded-For do cliente final.
"""

from __future__ import annotations

import ipaddress

from django.conf import settings


def _normalize_ip(raw: str | None) -> str | None:
    if not raw:
        return None
    value = raw.strip()
    if not value or any(ch.isspace() for ch in value) or len(value) > 255:
        return None
    if value.lower() == "localhost":
        value = "127.0.0.1"
    if value.startswith("[") and "]" in value:
        value = value[1 : value.index("]")]
    if "." in value and value.count(":") == 1:
        host, port = value.rsplit(":", 1)
        if port.isdigit():
            value = host
    try:
        return str(ipaddress.ip_address(value))
    except ValueError:
        return None


def _is_trusted_remote(remote: str | None) -> bool:
    ip = _normalize_ip(remote)
    if not ip:
        return False
    trusted = [
        str(x).strip()
        for x in getattr(settings, "BFF_TRUSTED_PROXIES", [])
        if str(x).strip()
    ]
    if not trusted:
        # fallback seguro para dev local
        trusted = ["127.0.0.1", "::1"]
    for entry in trusted:
        try:
            if "/" in entry:
                if ipaddress.ip_address(ip) in ipaddress.ip_network(
                    entry, strict=False
                ):
                    return True
            elif _normalize_ip(entry) == ip:
                return True
        except ValueError:
            continue
    return False


class BffClientIpMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        secret = getattr(settings, "BFF_SHARED_SECRET", "")
        if secret:
            provided = request.META.get(
                getattr(settings, "BFF_SECRET_HEADER", "HTTP_X_FINDLY_BFF_SECRET"), ""
            )
            remote = request.META.get("REMOTE_ADDR")
            client_raw = request.META.get(
                getattr(settings, "BFF_CLIENT_IP_HEADER", "HTTP_X_FINDLY_CLIENT_IP"), ""
            )
            client_ip = _normalize_ip(client_raw)
            if (
                provided
                and provided == secret
                and client_ip
                and _is_trusted_remote(remote)
            ):
                request.META["REMOTE_ADDR"] = client_ip
                # Remove any forwarded headers to avoid accidental trust downstream
                request.META.pop("HTTP_X_FORWARDED_FOR", None)
                request.META.pop("HTTP_X_REAL_IP", None)
                request.findly_bff_client_ip_trusted = True
        return self.get_response(request)

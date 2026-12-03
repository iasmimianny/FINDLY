"""Honeypot de segurança do Findly.

Objetivo
--------
1. **Esconder** o Django Admin em um caminho secreto (``DJANGO_ADMIN_URL``).
2. Transformar o clássico ``/admin/`` em uma **armadilha** que registra, conta
   e (opcionalmente) bloqueia quem tenta acessá-lo — incluindo a captura das
   credenciais digitadas no formulário falso.

Onde os eventos são gravados
----------------------------
- **Log dedicado**: ``logs/security.log`` (com rotação) + console.
- **Redis**: contadores por IP, blocklist e histórico para o management command
  ``python manage.py honeypot_report``.

O módulo **degrada com segurança**: se o Redis estiver indisponível, o acesso
continua sendo registrado no log e a resposta HTTP nunca quebra.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from datetime import UTC, datetime
from ipaddress import ip_address

from django.conf import settings
from django.http import HttpRequest, HttpResponse, HttpResponseNotFound
from django.views.decorators.csrf import csrf_exempt

logger = logging.getLogger("findly.security.honeypot")

# Chaves usadas no Redis (cache "default").
EVENTS_KEY = "honeypot:events"
BLOCKLIST_KEY = "honeypot:blocklist"  # legado
BLOCK_KEY = "honeypot:blocked:{ip}"
HITS_KEY = "honeypot:ip:{ip}:hits"


# ---------------------------------------------------------------------------
# Redis (tolerante a falhas de conexão)
# ---------------------------------------------------------------------------
def _redis():
    """Retorna o cliente Redis do cache ``default`` (django-redis)."""
    from django_redis import get_redis_connection

    return get_redis_connection("default")


# ---------------------------------------------------------------------------
# Identificação de rede
# ---------------------------------------------------------------------------
def _normalize_ip(raw: str | None) -> str | None:
    if not raw:
        return None
    candidate = raw.strip()
    if not candidate:
        return None
    # X-Forwarded-For pode conter múltiplos IPs; o chamador escolhe qual parte usar.
    if "," in candidate:
        candidate = candidate.split(",")[0].strip()
    # Endereços com porta ("1.2.3.4:1234" ou "[::1]:1234").
    if candidate.startswith("[") and "]" in candidate:
        candidate = candidate[1 : candidate.index("]")]
    elif candidate.count(":") == 1 and "." in candidate:
        host, _, port = candidate.rpartition(":")
        if port.isdigit():
            candidate = host
    try:
        return str(ip_address(candidate))
    except ValueError:
        return None


def get_client_ip(request: HttpRequest) -> str:
    """Extrai o IP do cliente de forma defensiva.

    Por padrão usa ``REMOTE_ADDR``. Só confia em ``X-Forwarded-For`` quando o
    remetente imediato (REMOTE_ADDR) está em ``HONEYPOT_TRUSTED_PROXIES``.
    Isso evita spoofing trivial do header por clientes diretos.
    """
    remote = _normalize_ip(request.META.get("REMOTE_ADDR")) or "0.0.0.0"
    trusted_proxies = {
        normalized
        for normalized in (
            _normalize_ip(ip)
            for ip in getattr(settings, "HONEYPOT_TRUSTED_PROXIES", ())
        )
        if normalized
    }
    if remote in trusted_proxies:
        forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
        for part in forwarded.split(","):
            normalized = _normalize_ip(part)
            if normalized:
                return normalized
        real_ip = _normalize_ip(request.META.get("HTTP_X_REAL_IP"))
        if real_ip:
            return real_ip
    return remote


def _is_private(ip: str) -> bool:
    try:
        addr = ip_address(ip)
    except ValueError:
        return False
    return addr.is_private or addr.is_loopback or addr.is_link_local


def is_trusted(ip: str) -> bool:
    """IPs que nunca são bloqueados (evita auto-bloqueio em desenvolvimento)."""
    return ip in settings.HONEYPOT_TRUSTED_IPS


# ---------------------------------------------------------------------------
# Blocklist
# ---------------------------------------------------------------------------
def _ip_ttl_seconds() -> int:
    try:
        return max(1, int(settings.HONEYPOT_BLOCK_TTL_SECONDS))
    except Exception:
        return 86400


def is_blocked(ip: str) -> bool:
    normalized = _normalize_ip(ip)
    if not normalized:
        return False
    try:
        conn = _redis()
        if conn.get(BLOCK_KEY.format(ip=normalized)):
            return True
        return bool(conn.sismember(BLOCKLIST_KEY, normalized))
    except Exception:
        logger.debug("Honeypot: falha ao consultar a blocklist.", exc_info=True)
        return False


def should_block(ip: str) -> bool:
    normalized = _normalize_ip(ip)
    if not normalized:
        return False
    if is_trusted(normalized):
        return False
    if _is_private(normalized) and not settings.HONEYPOT_BLOCK_PRIVATE_IPS:
        return False
    return is_blocked(normalized)


def block_ip(ip: str) -> None:
    normalized = _normalize_ip(ip)
    if not normalized:
        return
    try:
        conn = _redis()
        ttl = _ip_ttl_seconds()
        conn.set(BLOCK_KEY.format(ip=normalized), "1", ex=ttl)
        conn.srem(BLOCKLIST_KEY, normalized)
        logger.warning("Honeypot: IP bloqueado por %ss -> %r", ttl, normalized)
    except Exception:
        logger.debug("Honeypot: falha ao bloquear o IP %r.", normalized, exc_info=True)


def unblock_ip(ip: str) -> bool:
    normalized = _normalize_ip(ip)
    if not normalized:
        return False
    try:
        conn = _redis()
        removed = bool(conn.delete(BLOCK_KEY.format(ip=normalized)))
        removed = bool(conn.srem(BLOCKLIST_KEY, normalized)) or removed
        return removed
    except Exception:
        return False


def blocked_ips() -> list[str]:
    try:
        conn = _redis()
        ips: set[str] = set()
        for key in conn.scan_iter(match="honeypot:blocked:*", count=200):
            raw = key.decode() if isinstance(key, bytes) else str(key)
            ip = raw.rsplit(":", 1)[-1]
            normalized = _normalize_ip(ip)
            if normalized:
                ips.add(normalized)
        for member in conn.smembers(BLOCKLIST_KEY):
            raw = member.decode() if isinstance(member, bytes) else str(member)
            normalized = _normalize_ip(raw)
            if normalized:
                ips.add(normalized)
    except Exception:
        return []
    return sorted(ips)


# ---------------------------------------------------------------------------
# Contadores e histórico de eventos
# ---------------------------------------------------------------------------
def _register_hit(ip: str) -> int:
    normalized = _normalize_ip(ip)
    if not normalized:
        return 0
    try:
        conn = _redis()
        key = HITS_KEY.format(ip=normalized)
        hits = conn.incr(key)
        conn.expire(key, _ip_ttl_seconds())
        return int(hits)
    except Exception:
        return 0


def _store_event(event: dict) -> None:
    try:
        conn = _redis()
        conn.lpush(EVENTS_KEY, json.dumps(event, ensure_ascii=False))
        conn.ltrim(EVENTS_KEY, 0, settings.HONEYPOT_MAX_EVENTS - 1)
    except Exception:
        logger.debug("Honeypot: falha ao persistir evento no Redis.", exc_info=True)


def recent_events(limit: int = 50) -> list[dict]:
    try:
        raw = _redis().lrange(EVENTS_KEY, 0, limit - 1)
    except Exception:
        return []
    events: list[dict] = []
    for item in raw:
        if isinstance(item, bytes):
            item = item.decode()
        try:
            events.append(json.loads(item))
        except json.JSONDecodeError:
            continue
    return events


def clear_events() -> None:
    try:
        _redis().delete(EVENTS_KEY)
    except Exception:
        logger.debug("Honeypot: falha ao limpar os eventos.", exc_info=True)


# ---------------------------------------------------------------------------
# Registro de tentativas
# ---------------------------------------------------------------------------
def _password_fingerprint(password: str) -> dict:
    fingerprint = {
        "password_length": len(password),
        "password_sha256": hashlib.sha256(
            password.encode("utf-8", "ignore")
        ).hexdigest(),
    }
    if settings.HONEYPOT_CAPTURE_PASSWORD_PLAINTEXT:
        fingerprint["password"] = password
    return fingerprint


def record_attempt(
    request: HttpRequest, *, kind: str = "hit", extra: dict | None = None
) -> dict:
    """Registra uma tentativa de acesso indevido e aplica o bloqueio se preciso."""
    ip = get_client_ip(request)
    safe_path = request.get_full_path()[:512].replace("\n", "\\n").replace("\r", "\\r")
    safe_ua = (
        str(request.META.get("HTTP_USER_AGENT", ""))[:512]
        .replace("\n", "\\n")
        .replace("\r", "\\r")
    )
    safe_referer = (
        str(request.META.get("HTTP_REFERER", ""))[:512]
        .replace("\n", "\\n")
        .replace("\r", "\\r")
    )
    event: dict = {
        "timestamp": datetime.now(UTC).isoformat(),
        "ip": ip,
        "method": request.method,
        "path": safe_path,
        "user_agent": safe_ua,
        "referer": safe_referer,
        "kind": kind,
    }
    if extra:
        event.update(extra)

    hits = _register_hit(ip)
    event["hits"] = hits

    logger.warning(
        "Honeypot [%s] ip=%r method=%s path=%r hits=%s user_agent=%r%s",
        kind,
        ip,
        event["method"],
        event["path"],
        hits,
        event["user_agent"],
        (
            f" username={event['attempted_username']!r}"
            if event.get("attempted_username")
            else ""
        ),
    )

    _store_event(event)

    threshold = max(1, int(getattr(settings, "HONEYPOT_BLOCK_THRESHOLD", 5)))
    if hits and hits >= threshold and should_block(ip) is False and not is_trusted(ip):
        # should_block False pode ser por IP privado/trusted; block_ip revalida/normaliza.
        pass
    if hits and hits >= threshold:
        # block_ip valida trusted/private/normalização.
        if not is_trusted(ip) and (
            settings.HONEYPOT_BLOCK_PRIVATE_IPS or not _is_private(ip)
        ):
            block_ip(ip)

    return event


# ---------------------------------------------------------------------------
# Página-isca (login falso)
# ---------------------------------------------------------------------------
def _decoy_login_page(show_error: bool = False) -> str:
    error_html = (
        '<div class="error" role="alert">'
        "Por favor, informe um usuário e uma senha corretos para uma conta "
        "de equipe. Note que ambos os campos podem ser sensíveis a maiúsculas."
        "</div>"
        if show_error
        else ""
    )
    return f"""<!DOCTYPE html>
<html lang="pt-br">
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <meta name="robots" content="noindex, nofollow">
    <title>Administração — Acesso restrito</title>
    <style>
        * {{ box-sizing: border-box; }}
        body {{
            margin: 0; min-height: 100vh; display: flex;
            align-items: center; justify-content: center;
            background: #f1f2f4; color: #33363c;
            font-family: -apple-system, "Segoe UI", Roboto, Arial, sans-serif;
        }}
        .card {{
            width: 100%; max-width: 380px; background: #fff;
            border: 1px solid #d9d9de; border-radius: 8px;
            padding: 32px 28px; box-shadow: 0 2px 10px rgba(0,0,0,.06);
        }}
        h1 {{ font-size: 18px; margin: 0 0 4px; }}
        p.sub {{ font-size: 13px; color: #6b6f76; margin: 0 0 22px; }}
        label {{ display: block; font-size: 13px; margin: 14px 0 6px; font-weight: 600; }}
        input {{
            width: 100%; padding: 9px 10px; font-size: 14px;
            border: 1px solid #c6c8cd; border-radius: 5px; outline: none;
        }}
        input:focus {{ border-color: #417690; box-shadow: 0 0 0 2px rgba(65,118,144,.15); }}
        button {{
            width: 100%; margin-top: 22px; padding: 10px; font-size: 14px;
            color: #fff; background: #417690; border: 0; border-radius: 5px;
            cursor: pointer;
        }}
        button:hover {{ background: #365f77; }}
        .error {{
            margin-top: 18px; padding: 10px 12px; font-size: 13px;
            color: #a94442; background: #fce4e4; border: 1px solid #f3c2c2;
            border-radius: 5px;
        }}
        .footer {{ margin-top: 20px; font-size: 11px; color: #9aa0a6; text-align: center; }}
    </style>
</head>
<body>
    <main class="card">
        <h1>Administração</h1>
        <p class="sub">Acesso restrito à equipe autorizada.</p>
        {error_html}
        <form method="post" action="" autocomplete="off">
            <label for="id_username">Usuário</label>
            <input id="id_username" name="username" type="text" autofocus autocomplete="off">
            <label for="id_password">Senha</label>
            <input id="id_password" name="password" type="password" autocomplete="off">
            <button type="submit">Entrar</button>
        </form>
        <div class="footer">Sessão protegida • registrada para auditoria</div>
    </main>
</body>
</html>"""


# ---------------------------------------------------------------------------
# Views
# ---------------------------------------------------------------------------
@csrf_exempt
def admin_honeypot_view(request: HttpRequest) -> HttpResponse:
    """Armadilha do clássico ``/admin/`` (e subrotas).

    É ``csrf_exempt`` de propósito: a isca precisa **aceitar** o POST para
    capturar as credenciais digitadas (um atacante jamais enviaria um token
    CSRF válido; sem isso, o middleware devolveria 403 e nada seria capturado).
    """
    if settings.HONEYPOT_DELAY_SECONDS > 0:
        # "Tarpit": atrasa deliberadamente para desperdiçar o tempo do atacante.
        time.sleep(settings.HONEYPOT_DELAY_SECONDS)

    if request.method == "POST":
        extra: dict = {}
        if settings.HONEYPOT_LOG_CREDENTIALS:
            username = request.POST.get("username", "")
            password = request.POST.get("password", "")
            extra["attempted_username"] = username[:150]
            extra.update(_password_fingerprint(password))
        record_attempt(request, kind="admin_login_attempt", extra=extra)
        return HttpResponse(
            _decoy_login_page(show_error=True),
            content_type="text/html; charset=utf-8",
        )

    record_attempt(request, kind="admin_access")
    return HttpResponse(_decoy_login_page(), content_type="text/html; charset=utf-8")


def scanner_honeypot_view(request: HttpRequest, path: str = "") -> HttpResponse:
    """Iscas genéricas (ex.: /wp-admin, /.env) — apenas registra e devolve 404."""
    record_attempt(request, kind="scanner_probe")
    return HttpResponseNotFound(
        "<h1>Not Found</h1><p>O recurso solicitado não está disponível.</p>",
        content_type="text/html; charset=utf-8",
    )

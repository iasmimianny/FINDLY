"""Log leve por requisição para o log do container (stdout).

Ativado por ``REQUEST_LOG_ENABLED`` (default ``False``). Registra apenas
método, ``request.path`` (sem query string), status, identidade do usuário
autenticado e IP. **Nunca** loga senha, token, ``Authorization``, cookies,
corpo nem query string. Não escreve no banco.
"""

from __future__ import annotations

import logging

from django.conf import settings

logger = logging.getLogger("findly.request")


class RequestLogMiddleware:
    """Loga método/rota/status/usuário/IP no final de cada requisição."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if getattr(settings, "REQUEST_LOG_ENABLED", False):
            user = getattr(request, "user", None)
            if user is not None and getattr(user, "is_authenticated", False):
                ident = f"user={user.pk} email={user.email}"
            else:
                ident = "anon"
            logger.info(
                "%s %s -> %s %s ip=%s",
                request.method,
                request.path,
                response.status_code,
                ident,
                request.META.get("REMOTE_ADDR", "-"),
            )
        return response

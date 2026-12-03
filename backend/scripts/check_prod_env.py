#!/usr/bin/env python3
"""Valida o arquivo `.env.production` antes de subir a stack de produção.

Não sobe nada e não imprime valores de segredos. Verifica presença, formato e
placeholders óbvios, além de rodar `docker compose config` quando o Docker está
disponível.

Uso:
    python backend/scripts/check_prod_env.py backend/.env.production
    python backend/scripts/check_prod_env.py --skip-compose
"""

from __future__ import annotations

import argparse
import ipaddress
import re
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

PLACEHOLDER_MARKERS = (
    "troque",
    "gere-",
    "gerei-",
    "changeme",
    "placeholder",
    "example",
    "exemplo",
    "sua-",
    "seu-",
    "no-reply@",
    "app-password",
    "defina",
    "preencha",
)
TRUE_VALUES = {"1", "true", "yes", "on", "sim"}
FALSE_VALUES = {"0", "false", "no", "off", "nao", "não", ""}


class Report:
    def __init__(self) -> None:
        self.errors: list[str] = []
        self.warnings: list[str] = []

    def error(self, message: str) -> None:
        self.errors.append(message)

    def warn(self, message: str) -> None:
        self.warnings.append(message)

    @property
    def ok(self) -> bool:
        return not self.errors


def parse_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].strip()
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        values[key] = value
    return values


def is_placeholder(value: str) -> bool:
    lowered = value.lower()
    return any(marker in lowered for marker in PLACEHOLDER_MARKERS)


def as_bool(value: str) -> bool | None:
    lowered = value.strip().lower()
    if lowered in TRUE_VALUES:
        return True
    if lowered in FALSE_VALUES:
        return False
    return None


def require_value(
    report: Report, env: dict[str, str], key: str, *, min_length: int = 1
) -> str:
    value = env.get(key, "").strip()
    if not value:
        report.error(f"{key} ausente ou vazio.")
        return ""
    if len(value) < min_length:
        report.error(f"{key} deve ter pelo menos {min_length} caracteres.")
    if is_placeholder(value):
        report.error(f"{key} ainda contém um valor de exemplo/placeholder.")
    return value


def check_secret(
    report: Report, env: dict[str, str], key: str, min_length: int
) -> None:
    value = require_value(report, env, key, min_length=min_length)
    if value and len(set(value)) < 8:
        report.error(f"{key} parece fraco (poucos caracteres distintos).")


# No Quick Tunnel a URL pública só existe depois do primeiro boot. Aceitar o
# placeholder nesse modo evita bloquear o deploy antes de o `cloudflared` subir.
PENDING_TUNNEL_URL = (
    "ainda é o placeholder; rode `python backend/scripts/set_tunnel_url.py` "
    "depois de subir o túnel para gravar a URL `trycloudflare.com` gerada."
)


def check_https_url(
    report: Report,
    env: dict[str, str],
    key: str,
    *,
    allow_pending_url: bool = False,
) -> str:
    value = env.get(key, "").strip()
    if not value:
        report.error(f"{key} ausente ou vazio.")
        return ""
    parts = urlsplit(value)
    if parts.scheme != "https" or not parts.netloc:
        report.error(f"{key} deve ser uma URL https válida (valor atual não é https).")
        return ""
    if is_placeholder(value):
        if allow_pending_url:
            report.warn(f"{key} {PENDING_TUNNEL_URL}")
        else:
            report.error(f"{key} ainda contém um valor de exemplo/placeholder.")
        return ""
    return value


def check_origins(
    report: Report,
    env: dict[str, str],
    key: str,
    *,
    allow_pending_url: bool = False,
) -> set[str]:
    raw = env.get(key, "").strip()
    if not raw:
        report.error(f"{key} ausente ou vazio.")
        return set()
    origins: set[str] = set()
    pending = False
    for item in (part.strip() for part in raw.split(",")):
        if not item:
            continue
        parts = urlsplit(item)
        if parts.scheme != "https" or not parts.netloc:
            report.error(f"{key} contém origem inválida ou sem https: {item!r}.")
            continue
        if is_placeholder(item):
            pending = True
            continue
        origins.add(f"{parts.scheme}://{parts.netloc}")
    if pending:
        if allow_pending_url:
            report.warn(f"{key} {PENDING_TUNNEL_URL}")
        else:
            report.error(f"{key} ainda contém um valor de exemplo/placeholder.")
    if raw and not origins and not (pending and allow_pending_url):
        report.error(f"{key} não contém nenhuma origem válida.")
    return origins


def check_int(
    report: Report,
    env: dict[str, str],
    key: str,
    *,
    minimum: int | None = None,
    maximum: int | None = None,
) -> int | None:
    raw = env.get(key, "").strip()
    if not raw:
        report.error(f"{key} ausente ou vazio.")
        return None
    try:
        value = int(raw)
    except ValueError:
        report.error(f"{key} deve ser um número inteiro.")
        return None
    if minimum is not None and value < minimum:
        report.error(f"{key} deve ser >= {minimum}.")
    if maximum is not None and value > maximum:
        report.error(f"{key} deve ser <= {maximum}.")
    return value


def check_trusted_proxies(report: Report, env: dict[str, str]) -> None:
    raw = require_value(report, env, "BFF_TRUSTED_PROXIES")
    if not raw:
        report.error(
            "BFF_TRUSTED_PROXIES vazio: o BFF não conseguirá autenticar no Django "
            "e o fail-closed bloqueará login/escritas."
        )
        return
    for item in (part.strip() for part in raw.split(",")):
        if not item:
            continue
        try:
            network = ipaddress.ip_network(item, strict=False)
        except ValueError:
            report.error(f"BFF_TRUSTED_PROXIES contém IP/rede inválido: {item!r}.")
            continue
        if network.prefixlen == 0:
            report.error(
                "BFF_TRUSTED_PROXIES não pode ser 0.0.0.0/0 ou ::/0 (confiaria em "
                "qualquer origem)."
            )


def check_healthcheck_host(report: Report, env: dict[str, str]) -> None:
    raw = env.get("DJANGO_ALLOWED_HOSTS", "").strip()
    if not raw:
        return
    hosts = {part.strip().lower() for part in raw.split(",") if part.strip()}
    if "*" in hosts:
        report.error("DJANGO_ALLOWED_HOSTS não pode conter '*' em produção.")
    # O healthcheck do compose chama http://localhost:8000/health/, então o Host
    # enviado é "localhost". Sem ele o Django responde 400 e o container nunca
    # fica healthy.
    if "localhost" not in hosts:
        report.error(
            "DJANGO_ALLOWED_HOSTS precisa incluir 'localhost' por causa do "
            "healthcheck interno do compose (GET http://localhost:8000/health/)."
        )


def check_email(report: Report, env: dict[str, str]) -> None:
    backend = env.get("EMAIL_BACKEND", "").strip()
    if "smtp" not in backend.lower():
        report.warn(
            "EMAIL_BACKEND não é SMTP: verificação de e-mail e recuperação de "
            "senha podem não sair em produção."
        )
        return
    host = require_value(report, env, "EMAIL_HOST")
    require_value(report, env, "EMAIL_HOST_USER")
    password = require_value(report, env, "EMAIL_HOST_PASSWORD")
    check_int(report, env, "EMAIL_PORT", minimum=1, maximum=65535)
    require_value(report, env, "DEFAULT_FROM_EMAIL")

    use_tls = as_bool(env.get("EMAIL_USE_TLS", ""))
    use_ssl = as_bool(env.get("EMAIL_USE_SSL", ""))
    if not use_tls and not use_ssl:
        report.error("Defina EMAIL_USE_TLS=True (587) ou EMAIL_USE_SSL=True (465).")

    if host.endswith("gmail.com"):
        user = env.get("EMAIL_HOST_USER", "")
        if user != "findly.unifip@gmail.com":
            report.warn(
                "EMAIL_HOST_USER não é findly.unifip@gmail.com; confirme a conta "
                "Gmail usada pelo projeto."
            )
        compact = password.replace(" ", "")
        if compact and not re.fullmatch(r"[A-Za-z0-9]{16}", compact):
            report.warn(
                "A senha do Gmail deve ser uma App Password de 16 caracteres "
                "(sem a senha normal da conta)."
            )


def check_vapid(report: Report, env: dict[str, str]) -> None:
    if as_bool(env.get("NOTIFICATIONS_PUSH_ENABLED", "")) is not True:
        return
    public = require_value(report, env, "VAPID_PUBLIC_KEY", min_length=20)
    private = require_value(report, env, "VAPID_PRIVATE_KEY", min_length=20)
    if public and private and public == private:
        report.error("VAPID_PUBLIC_KEY e VAPID_PRIVATE_KEY não podem ser iguais.")


def check_git_tracking(report: Report, env_path: Path) -> None:
    # Arquivos de exemplo são versionados de propósito.
    if env_path.name.endswith(".example"):
        return
    repo_root = Path(__file__).resolve().parents[2]
    if not (repo_root / ".git").exists():
        return
    try:
        tracked = subprocess.run(
            ["git", "ls-files", "--error-unmatch", str(env_path.resolve())],
            cwd=repo_root,
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return
    if tracked.returncode == 0:
        report.error(
            f"{env_path.name} está versionado no git. Remova do índice e garanta "
            "que está no .gitignore."
        )


def check_compose(report: Report, env_path: Path, compose_path: Path) -> None:
    docker = shutil.which("docker")
    if not docker:
        report.warn(
            "Docker não encontrado: compose de produção não foi validado "
            "(use --skip-compose para silenciar)."
        )
        return
    if not compose_path.exists():
        report.error(f"Compose de produção não encontrado: {compose_path}.")
        return
    result = subprocess.run(
        [
            docker,
            "compose",
            "--env-file",
            str(env_path.resolve()),
            "-f",
            str(compose_path.resolve()),
            "config",
            "--quiet",
        ],
        cwd=compose_path.parent,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        report.error(
            "docker compose config falhou para o compose de produção"
            + (f": {detail}" if detail else ".")
        )


def validate(env: dict[str, str], report: Report) -> None:
    debug = as_bool(env.get("DJANGO_DEBUG", ""))
    if debug is not False:
        report.error("DJANGO_DEBUG deve ser False em produção.")

    mode = env.get("DEPLOY_MODE", "").strip().lower()
    quick_tunnel = mode in {
        "cloudflare_quick_tunnel",
        "cloudflare-tunnel",
        "quick_tunnel",
    }
    if mode and not quick_tunnel and mode != "standard":
        report.warn(f"DEPLOY_MODE desconhecido: {mode!r}.")

    check_secret(report, env, "DJANGO_SECRET_KEY", min_length=50)
    check_healthcheck_host(report, env)
    require_value(report, env, "DJANGO_ALLOWED_HOSTS")

    admin_url = require_value(report, env, "DJANGO_ADMIN_URL", min_length=8)
    if admin_url and admin_url.strip("/").lower() in {"admin", "administrador"}:
        report.error("DJANGO_ADMIN_URL não pode ser 'admin' (honeypot).")

    check_https_url(report, env, "FRONTEND_URL", allow_pending_url=quick_tunnel)
    cors = check_origins(
        report, env, "CORS_ALLOWED_ORIGINS", allow_pending_url=quick_tunnel
    )
    csrf = check_origins(
        report, env, "CSRF_TRUSTED_ORIGINS", allow_pending_url=quick_tunnel
    )
    missing = cors - csrf
    if missing:
        report.error(
            "CSRF_TRUSTED_ORIGINS precisa incluir as origens de "
            f"CORS_ALLOWED_ORIGINS: {', '.join(sorted(missing))}."
        )

    check_secret(report, env, "POSTGRES_PASSWORD", min_length=16)
    check_secret(report, env, "REDIS_PASSWORD", min_length=16)

    check_secret(report, env, "BFF_SHARED_SECRET", min_length=32)
    check_trusted_proxies(report, env)
    proxies = check_int(report, env, "DRF_NUM_PROXIES", minimum=1, maximum=10)
    if proxies and proxies > 3:
        report.warn("DRF_NUM_PROXIES alto: confirme quantos proxies reais existem.")

    check_int(report, env, "HTTP_PORT", minimum=1, maximum=65535)
    bind = env.get("HTTP_BIND_ADDRESS", "127.0.0.1").strip()
    if bind in {"0.0.0.0", "::"}:
        report.warn(
            "HTTP_BIND_ADDRESS expõe o nginx em todas as interfaces. Use "
            "127.0.0.1 e um proxy TLS na frente."
        )

    if as_bool(env.get("SECURE_SSL_REDIRECT", "")) is not True:
        report.warn("SECURE_SSL_REDIRECT não está True; confirme o redirect TLS.")
    hsts = check_int(report, env, "SECURE_HSTS_SECONDS", minimum=0)
    if hsts is not None and hsts < 31536000:
        report.warn("SECURE_HSTS_SECONDS abaixo de 1 ano reduz a proteção HSTS.")

    if as_bool(env.get("API_DOCS_ENABLED", "")) is True:
        report.warn("API_DOCS_ENABLED=True expõe o schema em produção.")

    check_email(report, env)
    check_vapid(report, env)

    upload = check_int(report, env, "MAX_UPLOAD_SIZE_MB", minimum=1)
    if upload is not None and upload > 12:
        report.error("MAX_UPLOAD_SIZE_MB acima de 12 excede o limite do nginx.")

    check_int(report, env, "ITEM_EXPIRATION_DAYS", minimum=1)
    check_int(report, env, "LOST_REPORT_EXPIRATION_DAYS", minimum=1)
    check_int(report, env, "WITHDRAWAL_QR_RETENTION_DAYS", minimum=1)
    check_int(report, env, "CELERY_RESULT_EXPIRES", minimum=1)

    if not env.get("HONEYPOT_TRUSTED_IPS", "").strip():
        report.warn(
            "HONEYPOT_TRUSTED_IPS vazio: atrás de proxy o honeypot verá o IP do "
            "proxy. Inclua o proxy confiável se quiser o IP real."
        )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "env_file",
        nargs="?",
        default=".env.production",
        type=Path,
        help="Caminho do .env.production (padrão: ./.env.production).",
    )
    parser.add_argument(
        "--compose",
        type=Path,
        default=None,
        help="Compose de produção (padrão: docker-compose.prod.yml ao lado do env).",
    )
    parser.add_argument(
        "--skip-compose",
        action="store_true",
        help="Não executa docker compose config.",
    )
    args = parser.parse_args()

    env_path = args.env_file
    if not env_path.exists():
        print(f"ERRO: arquivo não encontrado: {env_path}", file=sys.stderr)
        return 1

    compose_path = args.compose or (env_path.parent / "docker-compose.prod.yml")
    env = parse_env(env_path)
    report = Report()

    validate(env, report)
    check_git_tracking(report, env_path)
    if not args.skip_compose:
        check_compose(report, env_path, compose_path)

    print(f"Validando {env_path} ({len(env)} variáveis)...")
    for warning in report.warnings:
        print(f"AVISO: {warning}")
    for error in report.errors:
        print(f"ERRO: {error}")

    if report.ok:
        print(
            f"OK: {len(report.warnings)} aviso(s), nenhum erro bloqueante. "
            "Revise os avisos antes de subir."
        )
        return 0

    print(f"FALHOU: {len(report.errors)} erro(s) bloqueante(s).", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())

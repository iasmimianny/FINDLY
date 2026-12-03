#!/usr/bin/env python3
"""Grava a URL do Cloudflare Quick Tunnel no `.env.production`.

O Quick Tunnel gera uma URL `https://<aleatorio>.trycloudflare.com` a cada vez
que o container `cloudflared` é recriado. Este script lê essa URL dos logs do
Compose e atualiza:

- ``FRONTEND_URL`` (links de e-mail);
- ``CORS_ALLOWED_ORIGINS``;
- ``CSRF_TRUSTED_ORIGINS``.

Depois recria ``web``, ``worker`` e ``beat`` para que eles leiam o novo valor.

Uso:
    python backend/scripts/set_tunnel_url.py
    python backend/scripts/set_tunnel_url.py --url https://foo.trycloudflare.com
    python backend/scripts/set_tunnel_url.py --no-restart
"""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

TUNNEL_URL_RE = re.compile(r"https://[a-z0-9][a-z0-9-]*\.trycloudflare\.com")
TARGET_KEYS = ("FRONTEND_URL", "CORS_ALLOWED_ORIGINS", "CSRF_TRUSTED_ORIGINS")


def find_url_in_logs(env_path: Path, compose_path: Path, wait_seconds: int) -> str:
    docker = shutil.which("docker")
    if not docker:
        raise SystemExit("docker não encontrado no PATH.")
    deadline = time.monotonic() + wait_seconds
    while True:
        result = subprocess.run(
            [
                docker,
                "compose",
                "--env-file",
                str(env_path.resolve()),
                "-f",
                str(compose_path.resolve()),
                "logs",
                "--no-log-prefix",
                "cloudflared",
            ],
            cwd=compose_path.parent,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        # `docker compose logs` devolve o histórico; após reiniciar `cloudflared`
        # há URLs antigas no output. Usa o **último** match (túnel mais recente).
        matches = TUNNEL_URL_RE.findall(result.stdout or "")
        if matches:
            return matches[-1]
        if time.monotonic() >= deadline:
            raise SystemExit(
                "URL do túnel não encontrada nos logs do cloudflared. "
                "Confira `docker compose logs cloudflared` e use --url."
            )
        time.sleep(3)


def update_env(env_path: Path, url: str) -> list[str]:
    text = env_path.read_text(encoding="utf-8")
    changed: list[str] = []
    for key in TARGET_KEYS:
        pattern = re.compile(rf"^{re.escape(key)}=.*$", re.MULTILINE)
        if not pattern.search(text):
            raise SystemExit(f"variável {key} não encontrada em {env_path}.")
        text = pattern.sub(f"{key}={url}", text, count=1)
        changed.append(key)
    env_path.write_text(text, encoding="utf-8")
    return changed


def restart_services(env_path: Path, compose_path: Path) -> None:
    docker = shutil.which("docker")
    if not docker:
        raise SystemExit("docker não encontrado no PATH.")
    compose = [
        docker,
        "compose",
        "--env-file",
        str(env_path.resolve()),
        "-f",
        str(compose_path.resolve()),
    ]
    result = subprocess.run(
        [
            *compose,
            "up",
            "-d",
            "--force-recreate",
            "web",
            "worker",
            "beat",
        ],
        cwd=compose_path.parent,
        check=False,
    )
    if result.returncode != 0:
        raise SystemExit(
            "Falha ao recriar web/worker/beat. Rode manualmente:\n"
            "  docker compose --env-file backend/.env.production "
            "-f backend/docker-compose.prod.yml up -d --force-recreate web worker beat"
        )
    # `web` foi recriado e tem outro IP; o nginx precisa re-resolver o upstream.
    # `restart` (não `--force-recreate`) preserva o IP do próprio nginx.
    subprocess.run(
        [*compose, "restart", "nginx"],
        cwd=compose_path.parent,
        check=False,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "env_file",
        nargs="?",
        default="backend/.env.production",
        type=Path,
        help="Caminho do .env.production (padrão: backend/.env.production).",
    )
    parser.add_argument(
        "--compose",
        type=Path,
        default=None,
        help="Compose de produção (padrão: docker-compose.prod.yml ao lado do env).",
    )
    parser.add_argument("--url", help="URL do túnel (pula a leitura dos logs).")
    parser.add_argument(
        "--wait",
        type=int,
        default=60,
        help="Segundos de espera pela URL nos logs (padrão: 60).",
    )
    parser.add_argument(
        "--no-restart",
        action="store_true",
        help="Só atualiza o .env.production, sem recriar web/worker/beat.",
    )
    args = parser.parse_args()

    repo_root = Path(__file__).resolve().parents[2]
    env_path = args.env_file
    if not env_path.is_absolute():
        env_path = repo_root / env_path
    if not env_path.exists():
        print(f"ERRO: arquivo não encontrado: {env_path}", file=sys.stderr)
        return 1

    compose_path = args.compose or (env_path.parent / "docker-compose.prod.yml")
    if not compose_path.is_absolute():
        compose_path = repo_root / compose_path

    if args.url:
        url = args.url.strip().rstrip("/")
        if not TUNNEL_URL_RE.fullmatch(url):
            print(
                f"ERRO: URL inválida: {url!r}. Esperado "
                "https://<algo>.trycloudflare.com",
                file=sys.stderr,
            )
            return 1
    else:
        url = find_url_in_logs(env_path, compose_path, args.wait)

    changed = update_env(env_path, url)
    print(f"URL do túnel: {url}")
    print("Atualizado: " + ", ".join(changed))

    if not args.no_restart:
        print("Recriando web/worker/beat...")
        restart_services(env_path, compose_path)
        print("Pronto. Abra a URL do túnel no navegador e faça login.")
    else:
        print(
            "Não recriei os serviços. Quando quiser aplicar:\n"
            "  docker compose --env-file backend/.env.production "
            "-f backend/docker-compose.prod.yml up -d --force-recreate web worker beat"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env bash
# =============================================================================
# Findly — prepara uma VM Ubuntu/Debian (Oracle Cloud Always Free) para a stack
# Docker de produção com Cloudflare Quick Tunnel.
#
# Uso (na VM, como usuário normal — o script usa sudo):
#   bash backend/scripts/oracle_bootstrap.sh
#
# Não abre portas de entrada: o Quick Tunnel é uma conexão de saída. A VM só
# precisa de SSH (22) e saída para a Internet.
# =============================================================================
set -euo pipefail

if [[ ${EUID} -eq 0 ]]; then
    echo "Rode como usuário normal; o script usa sudo quando precisa." >&2
    exit 1
fi

if [[ ! -r /etc/os-release ]]; then
    echo "Não consegui identificar o sistema operacional." >&2
    exit 1
fi
# shellcheck disable=SC1091
. /etc/os-release
if [[ ${ID:-} != "ubuntu" && ${ID_LIKE:-} != *debian* ]]; then
    echo "Script feito para Ubuntu/Debian (detectado: ${PRETTY_NAME:-?})." >&2
    exit 1
fi

echo "==> Atualizando pacotes básicos"
sudo apt-get update -y
sudo apt-get install -y ca-certificates curl gnupg git make

echo "==> Instalando Docker Engine + Compose plugin (repositório oficial)"
if ! command -v docker >/dev/null 2>&1; then
    sudo install -m 0755 -d /etc/apt/keyrings
    curl -fsSL https://download.docker.com/linux/ubuntu/gpg \
        | sudo gpg --dearmor --yes -o /etc/apt/keyrings/docker.gpg
    sudo chmod a+r /etc/apt/keyrings/docker.gpg
    echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] https://download.docker.com/linux/ubuntu ${VERSION_CODENAME} stable" \
        | sudo tee /etc/apt/sources.list.d/docker.list >/dev/null
    sudo apt-get update -y
    sudo apt-get install -y \
        docker-ce docker-ce-cli containerd.io \
        docker-buildx-plugin docker-compose-plugin
fi

sudo systemctl enable --now docker
sudo usermod -aG docker "${USER}"

echo "==> Swap (evita OOM no build em VM de 1 GB)"
mem_mb=$(awk '/MemTotal/ {print int($2 / 1024)}' /proc/meminfo)
if [[ ${mem_mb} -lt 4096 ]] && ! swapon --show | grep -q .; then
    sudo fallocate -l 2G /swapfile 2>/dev/null \
        || sudo dd if=/dev/zero of=/swapfile bs=1M count=2048 status=none
    sudo chmod 600 /swapfile
    sudo mkswap /swapfile >/dev/null
    sudo swapon /swapfile
    grep -q '^/swapfile' /etc/fstab \
        || echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab >/dev/null
    echo "Swap de 2 GB ativado."
fi

echo
echo "Pronto. Saia e entre de novo (ou rode 'newgrp docker') para usar docker sem sudo."
echo "Depois, na VM:"
echo "  1) git clone -b audit/remediacao-relatorio-findly https://github.com/iasmimianny/FINDLY.git"
echo "     (se faltar git: sudo apt-get install -y git)"
echo "  2) copie backend/.env.production do seu PC (scp) para a mesma pasta"
echo "  3) cd FINDLY && make prod-up && make tunnel-url"
echo
echo "Nenhuma porta 80/443 precisa ser aberta na Oracle: o túnel é de saída."

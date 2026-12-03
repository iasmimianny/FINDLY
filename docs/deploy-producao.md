# Deploy de produção — Findly

Este documento prepara o deploy **sem subir nada** e sem exigir segredos reais no
repositório. O backend e o frontend Next.js/BFF podem rodar na mesma stack Docker
(`backend/docker-compose.prod.yml`) ou o frontend pode ser publicado
separadamente (Vercel, VM ou container). Para um projeto acadêmico, a **seção 9**
mostra o modo sem domínio com Cloudflare Quick Tunnel.

> Nunca versione `backend/.env.production`, `frontend/.env.production` ou
> arquivos `.env.local` com segredos. Use o `.gitignore` do repositório.

## 1. Pré-requisitos

- Docker Engine + Compose v2 no servidor.
- Domínio do backend (ex.: `api.findly.example`) apontando para o servidor.
- Proxy TLS (nginx, Caddy, Traefik ou load balancer) na frente do nginx do
  Compose. O Compose publica HTTP em `127.0.0.1` por padrão.
- Domínio do frontend (ex.: `app.findly.example`) com TLS.
- Conta Gmail `findly.unifip@gmail.com` com **App Password** de 16 caracteres
  (não use a senha normal da conta).
- Par de chaves VAPID se as notificações push estiverem habilitadas.

> No modo acadêmico da seção 9 (Cloudflare Quick Tunnel), **não** são necessários
> domínio, proxy TLS nem abrir portas 80/443 na Oracle.

## 2. Configurar o backend

```bash
cd backend
cp .env.production.example .env.production
```

Preencha os valores reais. Os campos que **bloqueiam o deploy** se ficarem com
placeholder ou vazios:

| Variável | Regra |
| --- | --- |
| `DJANGO_DEBUG` | `False` |
| `DJANGO_SECRET_KEY` | aleatório, mínimo 50 caracteres |
| `DJANGO_ALLOWED_HOSTS` | host público **e** `localhost` (healthcheck interno do Compose) |
| `DJANGO_ADMIN_URL` | caminho secreto, diferente de `admin` (honeypot) |
| `FRONTEND_URL` | URL `https://...` do frontend |
| `CORS_ALLOWED_ORIGINS` / `CSRF_TRUSTED_ORIGINS` | origens `https://...`; CSRF deve conter todas as de CORS |
| `POSTGRES_PASSWORD` / `REDIS_PASSWORD` | mínimo 16 caracteres, sem placeholders |
| `BFF_SHARED_SECRET` | mínimo 32 caracteres; **igual** ao configurado no frontend |
| `BFF_TRUSTED_PROXIES` | IP/CIDR real do BFF ou do proxy que fala com o Django; nunca `0.0.0.0/0` |
| `EMAIL_BACKEND` / `EMAIL_HOST` / `EMAIL_HOST_USER` / `EMAIL_HOST_PASSWORD` | SMTP real (Gmail + App Password) |
| `DEFAULT_FROM_EMAIL` | remetente válido da conta SMTP |
| `NOTIFICATIONS_PUSH_ENABLED` | se `True`, preencha `VAPID_PUBLIC_KEY` e `VAPID_PRIVATE_KEY` |
| `SECURE_SSL_REDIRECT` | `True` com TLS |
| `SECURE_HSTS_SECONDS` | idealmente `31536000` (1 ano) |
| `API_DOCS_ENABLED` | `False` em produção |
| `HTTP_BIND_ADDRESS` | `127.0.0.1` (deixe o proxy TLS publicar) |
| `HONEYPOT_TRUSTED_IPS` | IP/CIDR do proxy para o honeypot registrar o IP real |

`BFF_TRUSTED_PROXIES` é o ponto mais sensível: o Django só aceita
`X-Findly-BFF-Secret` e `X-Findly-Client-IP` quando `REMOTE_ADDR` pertence a essa
lista. Se o BFF roda em outra máquina/Vercel, informe o IP/CIDR de saída dele. Se
o BFF roda atrás do mesmo nginx, informe a rede do proxy. Lista vazia faz o
contrato falhar fechado (login/escritas retornam 403).

## 3. Validar antes de subir

```bash
# na raiz do repositório
make check-prod-env
# ou
python backend/scripts/check_prod_env.py backend/.env.production
```

O validador não imprime segredos e verifica presença, formato, placeholders,
origens HTTPS, proxies, e-mail, VAPID, limites de upload e o
`docker compose config`. Ele exige o arquivo em `backend/.env.production` porque
o Compose o referencia como `env_file`.

Para inspecionar o Compose renderizado sem subir:

```bash
make prod-config
# ou
cd backend && docker compose --env-file .env.production -f docker-compose.prod.yml config
```

## 4. Subir a stack

```bash
cd backend
docker compose --env-file .env.production -f docker-compose.prod.yml up -d --build
```

Ordem executada pelo Compose:

1. `db` e `redis` ficam healthy.
2. `migrate` roda `migrate` + `setup_periodic_tasks` e `collectstatic`.
3. `web` (gunicorn) só sobe depois do `migrate` concluir; healthcheck em
   `http://localhost:8000/health/`.
4. `worker` e `beat` sobem após o `migrate`.
5. `frontend` (Next.js/BFF) sobe com `web` e `nginx` healthy e fala com a API em
   `http://nginx:80` (o nginx serve `/media/` e faz proxy do resto).
6. `cloudflared` publica o frontend em uma URL `https://...trycloudflare.com`.
7. `nginx` fica em `127.0.0.1` no host, para uso local/admin.

Crie o superusuário administrativo:

```bash
docker compose --env-file .env.production -f docker-compose.prod.yml \
  exec web python manage.py createsuperuser
```

O acesso ao Django admin fica em `https://api.findly.example/<DJANGO_ADMIN_URL>/`,
nunca em `/admin/` (honeypot). No modo da seção 9, a API não é publicada; o admin
não fica acessível pela internet.

## 5. Configurar o frontend

**Nesta entrega (mesma VM/Oracle):** o serviço `frontend` do Compose já recebe
`DJANGO_API_URL=http://nginx:80` e `BFF_SHARED_SECRET` do
`backend/.env.production`. Não é preciso criar `frontend/.env.production`. O
`nginx` é usado no lugar do `web` porque é ele que serve os uploads de `/media/`.

Se o frontend rodar em um provedor separado (Vercel, outra VM), configure:

```dotenv
DJANGO_API_URL=https://api.findly.example
BFF_SHARED_SECRET=mesmo-valor-de-backend/.env.production
NODE_ENV=production
```

- `DJANGO_API_URL` é usado no servidor (BFF) e nos rewrites de `/media`. O
  rewrite do `next.config.mjs` é resolvido no **build**; por isso o
  `docker-compose.prod.yml` passa a URL também como build arg.
- `BFF_SHARED_SECRET` precisa ser idêntico ao do backend; sem ele o login falha.
- Em produção o cookie `findly_access`/`findly_refresh` é `Secure`; portanto o
  frontend precisa ser servido por HTTPS.

## 6. Smoke pós-deploy

```bash
curl -fsS https://api.findly.example/health/
docker compose --env-file .env.production -f docker-compose.prod.yml ps
docker compose --env-file .env.production -f docker-compose.prod.yml logs --tail=100 web worker beat
```

Checklist funcional:

- [ ] `GET /health/` responde `200`.
- [ ] Login pelo frontend grava cookies e `/api/auth/me` responde.
- [ ] Cadastro de achado/perdido funciona (escrita via BFF).
- [ ] `/media/...` serve imagem com `X-Content-Type-Options: nosniff`.
- [ ] Verificação de e-mail chega na caixa de entrada.
- [ ] Recuperação de senha envia e-mail.
- [ ] Notificação push (se habilitada) chega ao navegador.
- [ ] `/admin/` continua honeypot; o admin real está em `/<DJANGO_ADMIN_URL>/`.
- [ ] `API_DOCS_ENABLED=False` e `/api/schema/` não expõe o schema.
- [ ] `SECURE_SSL_REDIRECT` redireciona HTTP para HTTPS (modo com proxy TLS;
      no Quick Tunnel ele fica `False` de propósito).
- [ ] Worker e beat processam tarefas (logs sem loop de erro).

## 7. Backup e rollback

Backup do banco:

```bash
docker compose --env-file .env.production -f docker-compose.prod.yml \
  exec -T db pg_dump -U "$POSTGRES_USER" "$POSTGRES_DB" > backup-$(date +%F).sql
```

Mídia enviada pelos usuários fica no volume `media_volume`; estáticos em
`static_volume`; logs em `logs_volume`. Inclua os volumes no backup do servidor.

Rollback:

```bash
cd backend
docker compose --env-file .env.production -f docker-compose.prod.yml down
# volte a imagem/tag anterior e suba novamente
docker compose --env-file .env.production -f docker-compose.prod.yml up -d
```

Não rode `down -v` em produção: isso apaga banco, mídia e logs.

## 8. O que não fazer

- Não rode `seed_demo` em produção (dados e senhas de demonstração).
- Não publique as portas do Postgres/Redis.
- Não use `DEBUG=True`, `DJANGO_ALLOWED_HOSTS=*` ou `BFF_TRUSTED_PROXIES=0.0.0.0/0`.
- Não reutilize a App Password do Gmail em outros serviços.
- Não faça merge de `.env.production` nem de `frontend/.env.local`.

## 9. Modo acadêmico: Cloudflare Quick Tunnel (sem domínio)

Para um projeto de faculdade não é preciso comprar domínio nem abrir portas na
Oracle. O Compose já inclui o serviço `cloudflared`, que publica **apenas o
frontend** em uma URL `https://<aleatorio>.trycloudflare.com`. A API Django
continua privada.

### 9.1 Ajustes de ambiente

No `backend/.env.production`:

```dotenv
DEPLOY_MODE=cloudflare_quick_tunnel
DJANGO_ALLOWED_HOSTS=localhost,web,127.0.0.1
BFF_TRUSTED_PROXIES=172.28.0.0/24
HONEYPOT_TRUSTED_IPS=172.28.0.0/24
SECURE_SSL_REDIRECT=False
NOTIFICATIONS_PUSH_ENABLED=False
```

`SECURE_SSL_REDIRECT=False` é intencional: o TLS termina no túnel e o BFF chama
o Django por `http://nginx:80`. Como a API não é publicada, não há HTTP exposto
na internet. O validador trata isso como **aviso**, não erro.

`NOTIFICATIONS_PUSH_ENABLED=False`: o frontend não tem subscription de Web Push
(service worker); as notificações continuam no sino via polling e por e-mail.
Para reativar push no futuro, é preciso implementar a subscription no frontend e
gerar um par VAPID.

`DEPLOY_MODE=cloudflare_quick_tunnel` faz o validador aceitar (com aviso) a URL
efêmera do túnel ainda não preenchida em `FRONTEND_URL`/CORS/CSRF. Nos demais
modos, esses placeholders continuam sendo erro.

### 9.2 Subir e gravar a URL do túnel

```bash
make prod-up          # ou: docker compose ... up -d --build
make tunnel-url       # lê a URL dos logs e atualiza o .env.production
```

O `make tunnel-url` (`backend/scripts/set_tunnel_url.py`) faz o que antes era
manual:

1. lê `https://<aleatorio>.trycloudflare.com` dos logs do `cloudflared`;
2. grava o valor em `FRONTEND_URL`, `CORS_ALLOWED_ORIGINS` e
   `CSRF_TRUSTED_ORIGINS`;
3. recria `web`, `worker` e `beat` para aplicar.

Ao final ele imprime a URL. Abra no navegador e faça login. Os cookies `Secure`
funcionam porque o Cloudflare entrega HTTPS.

Se a URL não aparecer em 60 s, rode
`docker compose ... logs cloudflared` e passe o valor:
`python backend/scripts/set_tunnel_url.py --url https://...trycloudflare.com`.

### 9.4 Limitações e cuidados

- A URL do Quick Tunnel **muda** quando o container é reiniciado. Para a
  apresentação, deixe o `cloudflared` rodando; se ele recriar, rode
  `make tunnel-url` de novo.
- Quick Tunnels são para teste/desenvolvimento: sem garantia de uptime e com
  limite de 200 requisições simultâneas.
- Nenhuma porta de entrada precisa ser aberta na Oracle: o túnel é uma conexão
  de **saída** para a Cloudflare. Só o SSH (22) continua exposto.
- O Django admin não é publicado. Use o painel de staff do próprio frontend; se
  precisar do admin, suba um segundo túnel apontando para `http://nginx:80` e
  inclua o hostname dele em `DJANGO_ALLOWED_HOSTS`/`CSRF_TRUSTED_ORIGINS`.
- Para um link estável de longo prazo, o caminho é Cloudflare Tunnel nomeado com
  um domínio próprio ou um domínio gratuito (DuckDNS/sslip.io) com Caddy.

## 10. Oracle Cloud (VM Always Free)

### 10.1 Criar a VM no console

1. Acesse <https://cloud.oracle.com> e use a **home region** (recursos Always
   Free só existem nela; não dá para trocar depois).
2. Menu ☰ → **Compute → Instances → Create instance**.
3. Nome: `findly-prod`.
4. **Placement:** escolha uma Availability Domain. Se a A1 estiver sem
   capacidade, tente outra AD.
5. **Image and shape → Edit:**
   - Imagem: **Canonical Ubuntu 24.04** (ou 22.04).
   - Shape: **Ampere → `VM.Standard.A1.Flex`**, 2 OCPU / 12 GB. As imagens do
     projeto são multi-arch.
   - Sem capacidade? Tente 1 OCPU / 6 GB, outra AD, ou
     `VM.Standard.E2.1.Micro` (AMD, 1 GB). Neste último o build do Next pode
     ficar lento/estourar; o script cria swap de 2 GB.
6. **Networking:** crie/selecione a VCN e a subnet **pública**; em
   **Assign a public IPv4 address** deixe **Yes**.
7. **Add SSH keys:** escolha **Generate a key pair for me** e baixe a chave
   privada (`.key`) e a pública. Guarde a privada: a Oracle não permite baixar
   de novo. Não compartilhe nem cole no chat.
8. **Boot volume:** 50 GB (padrão) serve; 100 GB dá folga, dentro dos 200 GB
   Always Free.
9. **Create** e espere o estado **Running**. Copie o **Public IP address**.

**Security List/NSG:** a regra padrão já libera **SSH (22)**. Não abra 80/443:
no Quick Tunnel o acesso é uma conexão de **saída** para a Cloudflare. Se
quiser, restrinja a 22 ao seu IP.

### 10.2 Preparar a VM

Conecte por SSH (no Windows, use o PowerShell com o OpenSSH nativo):

```bash
ssh -i C:\caminho\para\sua-chave.key ubuntu@IP_DA_VM
```

Na VM:

```bash
sudo apt-get update && sudo apt-get install -y git
git clone -b audit/remediacao-relatorio-findly https://github.com/iasmimianny/FINDLY.git
cd FINDLY
bash backend/scripts/oracle_bootstrap.sh
# saia e entre de novo (ou `newgrp docker`) para usar docker sem sudo
```

Se o repositório for privado, o `git clone` pede usuário/token do GitHub. Nesse
caso, use um Personal Access Token somente-leitura ou copie o projeto por
`scp`.

Copie o env do seu PC (o arquivo é gitignored):

```bash
scp backend/.env.production ubuntu@IP_DA_VM:~/FINDLY/backend/.env.production
```

Antes de copiar, no PC: preencha a App Password do Gmail e rode
`make check-prod-env`. No modo Quick Tunnel, os avisos de `FRONTEND_URL`/CORS/
CSRF são esperados (o `make tunnel-url` preenche depois).

### 10.3 Subir e publicar

```bash
cd ~/FINDLY
make prod-up
make tunnel-url
```

O `make tunnel-url` imprime a URL `https://....trycloudflare.com`. Abra no
navegador e faça login. Para acompanhar:

```bash
docker compose --env-file backend/.env.production -f backend/docker-compose.prod.yml ps
docker compose --env-file backend/.env.production -f backend/docker-compose.prod.yml logs --tail=100 web worker beat cloudflared
```

### 10.4 Operação

- **Reboot da VM:** os containers voltam sozinhos (`restart: unless-stopped`),
  mas o Quick Tunnel gera outra URL. Rode `make tunnel-url` de novo.
- **Backup:** `pg_dump` do banco + volumes `media_volume` e `logs_volume`.
- **Disco:** o build ocupa alguns GB; o Always Free inclui 200 GB de block
  storage, suficiente para a demo.
- **Admin:** não publicado. Se precisar, suba um segundo túnel para
  `http://nginx:80` e acrescente o hostname em `DJANGO_ALLOWED_HOSTS` e
  `CSRF_TRUSTED_ORIGINS` (o `make tunnel-url` sobrescreve CORS/CSRF com a URL do
  frontend; ajuste manualmente depois).

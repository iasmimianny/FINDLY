# Deploy de produção — Findly

Este documento prepara o deploy **sem subir nada** e sem exigir segredos reais no
repositório. O backend roda como stack Docker (`backend/docker-compose.prod.yml`);
o frontend Next.js/BFF é publicado separadamente (Vercel, VM ou container) e
conversa com o Django por HTTPS.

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
5. `nginx` só sobe com `web` healthy.

Crie o superusuário administrativo:

```bash
docker compose --env-file .env.production -f docker-compose.prod.yml \
  exec web python manage.py createsuperuser
```

O acesso ao Django admin fica em `https://api.findly.example/<DJANGO_ADMIN_URL>/`,
nunca em `/admin/` (honeypot).

## 5. Configurar o frontend

No provedor do frontend (ou em `frontend/.env.production`):

```dotenv
DJANGO_API_URL=https://api.findly.example
BFF_SHARED_SECRET=mesmo-valor-de-backend/.env.production
NODE_ENV=production
```

- `DJANGO_API_URL` é usado no servidor (BFF) e nos rewrites de `/media`.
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
- [ ] `SECURE_SSL_REDIRECT` redireciona HTTP para HTTPS.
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

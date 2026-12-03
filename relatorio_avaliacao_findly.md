# Relatório de Auditoria Técnica Completa — Projeto Findly (Full-Stack)

**Escopo avaliado:** Monorepo completo (`backend/`, `frontend/`, `Docker`, `Nginx`, `Makefile` e `.github/workflows/`)  
**Data da auditoria:** 02/12/2026

> [!CAUTION]
> O projeto apresenta vulnerabilidades críticas em dependências centrais (`Django 5.2.18`, `Pillow 12.3.0`, `Next.js 16.3.8`, `React 19.2.8` e `cross-spawn`), além de falhas arquiteturais severas na integração entre o proxy SSR do Next.js e o Django que causam bloqueio global de rate-limit entre todos os usuários, quebra de `ALLOWED_HOSTS` no Docker, imagens inacessíveis e possibilidade de negação de serviço (DoS) permanente via spoofing de IP no honeypot.

---

## Sumário Executivo

| Dimensão | Gravidade Geral | Principais Problemas Identificados |
| :--- | :---: | :--- |
| **Dependências & CVEs** | **Crítica** | `Django 5.2.18` (SQLi CVSS 9.8 + RCE), `Pillow 12.3.0` (43 advisories no OSV), `Next.js 16.3.8` (10 vulnerabilidades no `npm audit`, 2 críticas), `React 19.2.8` (RCE RSC CVSS 9.5). |
| **Segurança & Integração** | **Crítica** | Spoofing de `X-Forwarded-For` com banimento eterno no honeypot; rate-limit global compartilhado via IP único do container Next.js; falta de `Origin` check no login; OOM em upload de imagens; container backend rodando como `root`. |
| **Desempenho & Escalabilidade** | **Alta** | Atraso artificial hardcoded de **2,4s a 4,8s** (`loading-cycle.ts`); chamada bloqueante `/api/users/me/` em cada rota/prefetch no `proxy.ts`; N+1 de **41+ queries SQL** em pontos de coleta; polling duplicado a cada 30s esgotando cota diária. |
| **Organização & Qualidade** | **Alta** | 4 cópias mortas de `CardEstatistica` com nomes errados (`SIdebarFuncionario.tsx` e `HeaderFuncionario.tsx` contêm `CardEstatistica` dentro!); 6 proxies duplicados (~1.500 linhas); `strict: false` no TypeScript; `django-simple-history` e task de QR instalados mas sem uso real. |
| **UX/UI & Produto** | **Alta** | Landing Page (`app/page.tsx`) 100% inacessível por bloqueio no `proxy.ts`; textos corrompidos (`NÃ£o foi possÃ­vel...`); erros de cadastro engolidos e exibidos em azul; falta de leitor de câmera para QR Code; re-mount completo do layout a cada clique. |

```mermaid
flowchart LR
    Browser["Navegador do Usuário"] -->|"Cookie HttpOnly"| NextProxy["Next.js 16 (proxy.ts + Route Handlers)"]
    NextProxy -->|"Host: web:8000 (Sem X-Forwarded-For)"| Django["Django 5.2.18 + DRF"]
    Django --> Postgres["PostgreSQL (15 dev / 16 prod)"]
    Django --> Redis["Redis 7 (Cache + Honeypot + Celery)"]

    NextProxy -.->|"Falha 1: '/' bloqueado no matcher"| Browser
    NextProxy -.->|"Falha 2: Todos dividem 1 único IP no Throttle"| Django
    NextProxy -.->|"Falha 3: DisallowedHost 'web' + fotos http://web:8000"| Django
    Django -.->|"Falha 4: X-Forwarded-For forjável -> Ban eterno"| Redis
```

---

## 1. Dependências Desatualizadas, Depreciações e Vulnerabilidades (CVEs)

### 1.1. Frontend ([frontend/package.json](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/frontend/package.json#L11-L31))

A execução de `npm audit` no diretório `frontend/` reportou **10 vulnerabilidades ativas (2 Críticas, 1 Alta, 7 Moderadas)**, além de vulnerabilidade crítica adicional no `react`/`react-dom`:

| Pacote | Versão Atual | Versão Corrigida / Atual | Severidade | Vulnerabilidades / Observações |
| :--- | :---: | :---: | :---: | :--- |
| `next` | `16.3.8` | `16.5.0` (mín. `16.4.5`) | **Crítica** | **9 advisories abertos no `npm audit`**: RCE não autenticado em Image Optimization com SVG (`GHSA-2464-fhr4-w9xw`), RCE não autenticado em `use cache` (`GHSA-673q-mjm6-r5xr`), DoS em Server Actions (`GHSA-p3m5-59mp-jv5r`), exposição de cookie `HttpOnly` em rotas Edge (`GHSA-f3mh-rxg3-f5g2`), cross-client response injection em self-hosted (`GHSA-pc58-hwjq-p385`), bypass de SVG (`GHSA-7qx7-33qx-rqx2`) e vazamentos de cache (`GHSA-mfr8-8qww-v76h`, `GHSA-vc7v-qv4w-wrv8`, `GHSA-rhh4-g77r-r9qj`). |
| `react` / `react-dom` | `19.2.8` | `19.3.1` (ou `19.2.9`) | **Crítica** | **CVE-2026-126187 / GHSA-xqc2-xf4c-x3h3 (CVSS 9.5)**: RCE via desserialização insegura no protocolo Flight de React Server Components (usado pelo App Router do Next.js). |
| `cross-spawn` (transitiva) | `7.0.6` | `>= 7.1.0` | **Crítica** | **GHSA-ghv9-86vm-4v8m (CWE-78)**: Command Injection no Windows ao executar arquivos batch (afeta diretamente o ambiente Windows de desenvolvimento). |
| `zod` (transitiva) | `< 4.6.6` | `>= 4.6.6` | **Alta** | **GHSA-mrhx-c7xc-m3w5 (CVSS 7.5)**: Exaustão de memória (DoS) ao validar coleções grandes. |
| `minimatch` / `typescript-eslint` | `7.0.0–11.0.7` / `<=8.72.2` | Atualização via `eslint-config-next@16.5.0` | **Moderada** | **GHSA-g3hv-75wg-m249** (DoS por amplificação de globparts) e **GHSA-c859-jr93-m5j4** (falha em `minimatch.escape()`). |
| `next-themes` | `^0.4.6` | *Remover* | Baixa | **Dependência morta**: instalada em [package.json](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/frontend/package.json#L17), mas **zero** importações em todo o frontend (não há modo escuro implementado). |
| `@types/react-dom` | *Ausente* | `^19.3.0` | Baixa | Ausente em `devDependencies` apesar de `react-dom` estar em `dependencies`. |
| Outros pacotes | Desatualizados | `eslint@10.x`, `typescript@7.x` / `6.x`, `lucide-react@1.86.0`, `@heroui/react@3.2.8`, `tailwindcss@4.3.5` | Informativa | Múltiplas correções de bugs e tipagem pendentes (`npm outdated`). |

### 1.2. Backend e Infraestrutura ([backend/requirements.txt](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/backend/requirements.txt#L9-L40))

| Pacote / Runtime | Versão Atual | Versão Corrigida / Atual | Severidade | Vulnerabilidades / Observações |
| :--- | :---: | :---: | :---: | :--- |
| `Django` | `5.2.18` | `5.2.20` (LTS) ou `6.1.4` | **Crítica** | **CVE-2026-132092 (CVSS 9.8 — SQL Injection)** em lookups `range`/`in` com aliases contendo `%`; **CVE-2026-124827 (CVSS ~8.9 — RCE / escrita arbitrária GeoDjango)**; **CVE-2026-115868 (XSS em `truncatechars_html`)**. |
| `Pillow` | `12.3.0` | `13.0.0` | **Crítica** | **43 advisories abertos no banco OSV** corrigidos apenas na `13.0.0` (incluindo `CVE-2026-112900`, `CVE-2026-112901`, `CVE-2026-112902`, `CVE-2026-114501`, `CVE-2026-96636` a `CVE-2026-96644`). Crítico porque o backend processa uploads de imagens de usuários diretamente com `Image.open()` em [photo_service.py](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/backend/src/services/photo_service.py#L52-L72). |
| `gunicorn` | `26.2.0` | `27.0.1` | **Alta** | Afetado por vulnerabilidades de parsing/exaustão de memória na linha `< 27.0.0` (`CVE-2026-134820`, `CVE-2026-134821`). |
| `cryptography` (transitiva via `pywebpush`/JWT) | `50.0.2` | `51.0.0` | **Média** | Desatualizada em uma major version criptográfica (`OpenSSL` embarcado). |
| `sqlparse`, `psycopg[binary]`, `celery`, `redis` | `0.6.0`, `3.3.6`, `5.6.3`, `8.1.0` | `0.6.1`, `3.3.9`, `5.7.0`, `8.2.0` | **Baixa/Média** | Patches de estabilidade, segurança e compatibilidade disponíveis. |
| `django-simple-history` | `3.13.0` | *Remover ou utilizar* | **Baixa** | **Dependência morta em produção**: instalada em [requirements.txt](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/backend/requirements.txt#L30) e ativa no `MIDDLEWARE`, porém **nenhum model** do projeto declara `HistoricalRecords()`. |
| `python:3.11-slim` | Python `3.11` | Python `3.13-slim` | **Média** | Python 3.11 está apenas em fase de segurança estendida (sem correções de bugs gerais e rumo ao EOL em out/2027), em [backend/Dockerfile](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/backend/Dockerfile#L7) e [backend-ci.yml](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/.github/workflows/backend-ci.yml#L40). |
| `postgres:15-alpine` vs `16-alpine` | PG `15` (dev) / `16` (prod/CI) | `postgres:16-alpine` (ou `17-alpine`) | **Média** | Divergência de versão principal do banco entre desenvolvimento ([docker-compose.yml](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/docker-compose.yml#L26) usa `15`) e produção/CI ([docker-compose.prod.yml](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/backend/docker-compose.prod.yml#L37) e [backend-ci.yml](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/.github/workflows/backend-ci.yml#L61) usam `16`). |

---

## 2. Falhas de Segurança e Brechas de Código

### 2.1. [CRÍTICA] Spoofing de IP via `X-Forwarded-For` no Honeypot + Banimento Eterno (DoS contra Terceiros) + Log Injection
- **Arquivos:** [honeypot.py](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/backend/src/security/honeypot.py#L54-L101), [honeypot.py](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/backend/src/security/honeypot.py#L199-L212), [settings.py](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/backend/src/config/settings.py#L289-L290), [nginx.conf](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/backend/docker/nginx.conf#L69)
- **Problemas combinados:**
  1. **Confiança cega no primeiro IP de `X-Forwarded-For`:** `get_client_ip()` faz `forwarded.split(",")[0].strip()`. Como o Nginx usa `$proxy_add_x_forwarded_for` (que apenas concatena `$remote_addr` ao final do cabeçalho enviado pelo cliente), o índice `[0]` é **controlado pelo cliente**.
  2. **Armadilha reversa (DoS remoto) + Banimento Permanente sem TTL:** Ao atingir 5 acessos (`HONEYPOT_BLOCK_THRESHOLD`), `block_ip()` executa `_redis().sadd(BLOCKLIST_KEY, ip)` **sem definir qualquer expiração**. Apesar do comentário em [settings.py](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/backend/src/config/settings.py#L289) afirmar que `HONEYPOT_BLOCK_TTL_SECONDS` expira a blocklist, o TTL só foi aplicado em `HITS_KEY` ([honeypot.py](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/backend/src/security/honeypot.py#L126)). Qualquer IP público forjado (como o NAT inteiro da universidade ou o gateway de um usuário) fica **bloqueado eternamente com HTTP 403** em toda a aplicação (`HoneypotBlockMiddleware`). Ao mesmo tempo, scanners reais contornam o bloqueio variando o header a cada requisição.
  3. **Poluição de chaves Redis e Log Injection (CRLF):** `ip` não passa por `ip_address()` antes de interpolar `HITS_KEY.format(ip=ip)` nem antes de gravar `logger.warning("... ip=%s ... path=%s ...", ip, event["path"])` com `%s` (sem sanitização de quebras de linha).
- **Correção recomendada:** Validar o formato com `ipaddress.ip_address()`, confiar apenas em `REMOTE_ADDR` (ou ler o último hop confiável configurado via número fixo de proxies), trocar o `SET` global por chaves individuais com TTL (`SET honeypot:blocked:<ip> 1 EX <ttl>`) ou `ZSET` por timestamp de expiração, e usar `%r` nos campos externos de log.

### 2.2. [CRÍTICA] Colapso Global de Rate-Limit (Auto-DoS) e Bypass Total de Throttling no DRF
- **Arquivos:** [settings.py](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/backend/src/config/settings.py#L225-L237), [login/route.ts](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/frontend/app/api/auth/login/route.ts#L26-L39), [auth/[...segments]/route.ts](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/frontend/app/api/auth/%5B...segments%5D/route.ts#L28-L35), [verify-email/route.ts](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/frontend/app/api/auth/verify-email/route.ts#L11), [session-refresh.ts](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/frontend/lib/session-refresh.ts#L9-L16)
- **Problema duplo:**
  1. **Via Frontend Next.js (Auto-DoS Global):** Todos os Route Handlers de autenticação fazem `fetch()` servidor-para-servidor a partir do container Next.js para o Django **sem repassar o IP real do cliente**. Para o Django, **100% dos usuários do planeta têm o mesmo `REMOTE_ADDR`** (o IP interno do container `findly_frontend`). Resultado: após **5 cadastros em 1 hora** na plataforma inteira (`THROTTLE_REGISTER=5/hour`), ninguém mais consegue criar conta (`429`). Após **20 logins + renovações de token por minuto** somando todos os usuários (`THROTTLE_AUTH=20/min`), logins e renovações falham com `429` — e o [proxy.ts](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/frontend/proxy.ts#L56) derruba a navegação com erro `503`!
  2. **Acesso direto à API Django (Bypass Total):** `REST_FRAMEWORK` não define `"NUM_PROXIES"` em [settings.py](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/backend/src/config/settings.py#L210-L237). Sem `NUM_PROXIES`, `BaseThrottle.get_ident()` do DRF confia integralmente no header `X-Forwarded-For` enviado pelo cliente, permitindo burlar todos os limites de força bruta (`login`, `register`, `password-reset`).
- **Correção recomendada:** Configurar header autenticado por segredo interno entre Next.js BFF e Django (ou proxy reverso único repassando `X-Real-IP` sobrescrito na borda), definir `NUM_PROXIES` no DRF e separar o escopo de throttle de `token_refresh` do escopo de `login` (e aplicar rate-limit por e-mail normalizado além de IP).

### 2.3. [ALTA] Quebra de `ALLOWED_HOSTS` no Docker e URLs de Mídia Quebradas (`http://web:8000/media/...`)
- **Arquivos:** [docker-compose.yml](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/docker-compose.yml#L99-L102), [docker-compose.yml](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/docker-compose.yml#L177), [.env.example](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/backend/.env.example#L14), [ItemPhotos.tsx](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/frontend/components/ItemPhotos.tsx#L45-L47), [next.config.mjs](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/frontend/next.config.mjs#L7-L14)
- **Problema:**
  1. No Docker Compose, o `frontend` chama `DJANGO_API_URL: http://web:8000`, enviando `Host: web:8000`. Porém `DJANGO_ALLOWED_HOSTS` padrão (`localhost,127.0.0.1,0.0.0.0`) **não inclui `web`**, fazendo o Django rejeitar todas as chamadas do SSR com `400 DisallowedHost`.
  2. Mesmo adicionando `web` ao `ALLOWED_HOSTS`, o `ItemPhotoSerializer` do DRF gera URLs absolutas com base no `Host` da requisição interna: `http://web:8000/media/items/...`. O navegador do usuário fora da rede interna do Docker **não resolve o host `web`** (e o `next.config.mjs` não faz rewrite/proxy de `/media/:path*`), quebrando todas as fotos de itens encontrados.
- **Correção recomendada:** Retornar caminhos relativos (`/media/...`) no serializer de fotos (ou configurar `MEDIA_URL` público) e adicionar rewrite/proxy seguro para `/media/` no Nginx/Next.js, além de incluir `web` apenas em dev ou enviar `X-Forwarded-Host` confiável.

### 2.4. [ALTA] Ausência de Verificação de `Origin` (Login CSRF) em `/api/auth/login`
- **Arquivo:** [login/route.ts](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/frontend/app/api/auth/login/route.ts#L10-L40)
- **Problema:** Todos os outros endpoints de escrita do BFF Next.js ([logout/route.ts](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/frontend/app/api/auth/logout/route.ts#L45), [auth/[...segments]/route.ts](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/frontend/app/api/auth/%5B...segments%5D/route.ts#L13), [verify-email/route.ts](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/frontend/app/api/auth/verify-email/route.ts#L6)) verificam `request.headers.get("origin") !== request.nextUrl.origin`, **exceto `/api/auth/login/route.ts`**. Isso permite Login CSRF cross-origin (forçar a vítima a logar na conta do atacante) e consumo externo da cota de rate-limit.

### 2.5. [ALTA] Exaustão de Memória (OOM) em Uploads de Imagem e Ausência de Limite de Fotos por Item
- **Arquivos:** [photo_service.py](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/backend/src/services/photo_service.py#L23-L88), [items/views.py](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/backend/src/apps/items/views.py#L224-L243)
- **Problemas:**
  1. `Pillow` permite por padrão imagens de até ~89,4 megapixels (`Image.MAX_IMAGE_PIXELS`). Em [photo_service.py](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/backend/src/services/photo_service.py#L70-L83), a imagem inteira é descomprimida, transposta (`exif_transpose`), convertida para `RGBA`, duplicada em um novo canvas `RGB` e colada com máscara **antes** de `image.thumbnail()`, chegando a consumir >1 GB de RAM para um único PNG comprimido de poucos KBs.
  2. `MAX_UPLOAD_BYTES = 5 * 1024 * 1024` ([photo_service.py](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/backend/src/services/photo_service.py#L23)) está hardcoded, ignorando `settings.MAX_UPLOAD_SIZE_MB` ([settings.py](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/backend/src/config/settings.py#L410)).
  3. Não existe limite máximo de fotos por `FoundItem` (ex.: máx. 5 fotos) nem transação com lock em `upload_photo`, permitindo centenas de uploads num único item e esgotamento de disco.

### 2.6. [ALTA] Tarpit Síncrono (`time.sleep`) Travando Workers WSGI do Gunicorn
- **Arquivo:** [honeypot.py](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/backend/src/security/honeypot.py#L305-L307)
- **Problema:** `admin_honeypot_view` executa `time.sleep(settings.HONEYPOT_DELAY_SECONDS)` dentro de workers síncronos do Gunicorn (`GUNICORN_WORKERS=3` em [docker-compose.prod.yml](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/backend/docker-compose.prod.yml#L122)). Caso `HONEYPOT_DELAY_SECONDS > 0` seja ativado em produção, apenas 3 requisições simultâneas a `/admin/` paralisam 100% dos workers da API.

### 2.7. [MÉDIA] Falhas Adicionais de Segurança, Autorização e Hardening
1. **Container Backend rodando como `root` + `build-essential` na imagem final:** [backend/Dockerfile](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/backend/Dockerfile#L21-L50) não usa build multi-stage nem define `USER` não-privilegiado (diferente do `frontend/Dockerfile` que usa `USER nextjs`).
2. **Desativação de `superuser` por admin comum e falta de revogação ao rebaixar cargo:**
   - Em [users/serializers.py](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/backend/src/apps/users/serializers.py#L93-L100), `AdminUserUpdateSerializer` impede remover `role="admin"` de um `is_superuser`, mas **permite enviar `is_active=False`**, deixando qualquer `Role.ADMIN` desativar a conta `is_superuser`.
   - Em [users/views.py](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/backend/src/apps/users/views.py#L120-L125), `blacklist_user_tokens(user)` só roda quando `not user.is_active`. Se um operador/admin for rebaixado para `common` mantendo a conta ativa, seus `RefreshToken`s (com claim `role` antigo no payload) **não são revogados**.
3. **Vazamento de chaves secretas Web Push (`auth` / `p256dh`) e bug de reinscrição:**
   - Em [notifications/serializers.py](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/backend/src/apps/notifications/serializers.py#L32-L70), `keys` é declarado `write_only=True` na linha 32, mas `to_representation()` (L66–69) **reinjeta `p256dh` e `auth` em texto claro** nas respostas de `GET /api/notifications/subscriptions/`.
   - O serializer não chama `push_service.is_supported_endpoint()`, aceitando qualquer URL no banco, e `update_or_create` (L55) esquece de restaurar `"is_active": True` em `defaults`.
4. **Quebra de isolamento entre pontos de coleta nas leituras + Risco antifraude no mural:**
   - Embora escritas exijam `require_point_responsibility`, `ClaimViewSet.get_queryset()` ([operations/views.py](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/backend/src/apps/operations/views.py#L278-L279)) e `CanViewClaim` ([operations/permissions.py](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/backend/src/apps/operations/permissions.py#L29)) permitem que **qualquer operador (mesmo de outro bloco ou sem ponto atribuído)** leia todas as reivindicações e mensagens secretas de comprovação de propriedade (`Claim.message`) do campus inteiro.
   - No mural de achados ([items/serializers.py](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/backend/src/apps/items/serializers.py#L54-L82)), `description` completa, `found_location` exato e todas as `photos` são expostos a qualquer usuário logado, facilitando reivindicações fraudulentas que copiam os detalhes visíveis no próprio anúncio.
5. **Exposição pública da documentação da API e configuração de Nginx/Admin:**
   - `/api/schema/`, `/api/docs/` e `/api/redoc/` ([config/urls.py](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/backend/src/config/urls.py#L34-L44)) ficam públicos mesmo com `DEBUG=False`.
   - `DJANGO_ADMIN_URL` ([settings.py](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/backend/src/config/settings.py#L282)) aceita o valor padrão `"painel-interno/"` em produção sem levantar `ImproperlyConfigured`.
   - `ALLOWED_HOSTS` padrão ([settings.py](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/backend/src/config/settings.py#L62)) inclui `"0.0.0.0"`.
   - `location /media/` no [nginx.conf](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/backend/docker/nginx.conf#L43-L49) não envia `X-Content-Type-Options: nosniff` nem `Content-Security-Policy: default-src 'none'`.
   - `PASSWORD_HASHERS` não usa `Argon2PasswordHasher` como algoritmo primário.

---

## 3. Problemas de Desempenho e Escalabilidade

### 3.1. [CRÍTICO] Atraso Artificial de 2,4s a 4,8s Hardcoded no Frontend (`loadingCycleMs = 2400`)
- **Arquivos:** [loading-cycle.ts](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/frontend/lib/loading-cycle.ts#L1-L22), [dashboard/page.tsx](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/frontend/app/dashboard/page.tsx#L68), [ItemList.tsx](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/frontend/components/ItemList.tsx#L71)
- **Problema:** A função `finishLoadingCycle()` calcula `remaining = 2400 - (elapsed % 2400)` e trava a resolução da Promise com `window.setTimeout`.
  - Se a API responder em **20ms**, o usuário fica bloqueado olhando a tela de loading por **2.380ms extras**.
  - Se a API demorar **2.410ms**, o operador módulo (`% 2400`) força **mais 2.390ms de espera**, dobrando o tempo total para **4,8 segundos** a cada busca, troca de aba (`Perdidos`/`Encontrados`), filtro ou paginação!
- **Correção recomendada:** Remover `loading-cycle.ts` completamente (ou usar skeleton/spinner apenas após delay de 150ms sem segurar dados já recebidos).

### 3.2. [ALTA] Validação Síncrona Bloqueante em Toda Navegação/Prefetch (`proxy.ts`) + Condição de Corrida no Refresh
- **Arquivos:** [proxy.ts](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/frontend/proxy.ts#L20-L66), [session-refresh.ts](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/frontend/lib/session-refresh.ts#L1-L20)
- **Problema:**
  1. Para **qualquer navegação ou prefetch de `<Link>`** nas 14 rotas protegidas, `proxy.ts` faz uma requisição HTTP síncrona `GET /api/users/me/` ao Django antes de liberar a rota — anulando o benefício de tokens JWT stateless e multiplicando a carga no PostgreSQL.
  2. Quando o cookie `findly_access` expira, múltiplos prefetches paralelos enviam o mesmo `findly_refresh`. `session-refresh.ts` remove a chave de `inFlight` imediatamente no `.finally()`. Se um segundo request chegar 1ms após o primeiro terminar (ainda carregando o cookie antigo do browser), ele tenta rotacionar um refresh token já enviado para a blacklist, recebe `401` do SimpleJWT e **desloga o usuário inesperadamente** ([proxy.ts](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/frontend/proxy.ts#L55)).

### 3.3. [ALTA] N+1 Severo em Pontos de Coleta (41+ Queries SQL por Listagem)
- **Arquivos:** [operations/models.py](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/backend/src/apps/operations/models.py#L75-L86), [operations/serializers.py](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/backend/src/apps/operations/serializers.py#L55-L56), [operations/views.py](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/backend/src/apps/operations/views.py#L103)
- **Problema:** `CollectionPointViewSet` faz apenas `prefetch_related("operators")`, enquanto `CollectionPointSerializer` lê as properties `current_occupancy` e `has_capacity` do model. Ambas executam `self.custody_records.filter(ended_at__isnull=True).count()` por item:
  - Em uma página padrão de 20 pontos com capacidade definida, o Django dispara **1 query principal + 1 prefetch + 20 `COUNT(*)` (`occupancy`) + 20 `COUNT(*)` (`has_capacity`) = 42 queries SQL**!
- **Correção recomendada:** Anotar `active_occupancy=Count("custody_records", filter=Q(custody_records__ended_at__isnull=True))` diretamente no `queryset` da viewset.

### 3.4. [ALTA] Amplificação de Chamadas nos Painéis + Polling Duplicado Esgotando `THROTTLE_USER=1000/day`
- **Arquivos:** [dashboard-proxy.ts](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/frontend/lib/dashboard-proxy.ts#L59-L85), [StaffDashboard.tsx](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/frontend/components/funcionario/StaffDashboard.tsx#L11-L15), [NotificationCenter.tsx](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/frontend/components/NotificationCenter.tsx#L103-L148), [NotificationCenter.tsx](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/frontend/components/NotificationCenter.tsx#L402-L436)
- **Problemas:**
  1. Abrir `/dashboard` dispara **8 a 9 chamadas ao Django** (`proxy.ts` -> `/users/me/`, `UserHeader` -> `/users/me/`, `NotificationDropdown` -> `/unread-count/`, e `dashboard-proxy.ts` -> `/users/me/` pela **3ª vez** + 5 listagens paginadas completas apenas para extrair `.count`). No painel do funcionário ([StaffDashboard.tsx](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/frontend/components/funcionario/StaffDashboard.tsx#L11-L14)), são disparadas 4 listagens completas de `/api/items/found/` em paralelo só para exibir contadores.
  2. `NotificationDropdown` faz polling a cada **30s** mesmo com a aba em segundo plano (`!document.hidden` não é verificado). Na página `/notificacoes`, `NotificationDropdown` + `NotificationsPage` rodam **dois `setInterval` independentes ao mesmo tempo** (3 requisições a cada 30s = 360 req/hora), estourando o limite `THROTTLE_USER=1000/day` em menos de 3 horas com a aba aberta!

### 3.5. [MÉDIA] Outros Gargalos de Banco, Cache e Assets
1. **Matching em memória O(N):** `find_matching_lost_reports` e `find_matching_found_items` ([notification_service.py](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/backend/src/services/notification_service.py#L137-L189)) carregam todos os registros da categoria nos últimos 30 dias para a memória Python e rodam regex + normalização Unicode linha a linha, em vez de usar `SearchVector`/`GIN` do PostgreSQL.
2. **Crescimento infinito de tabelas no PostgreSQL:** [setup_periodic_tasks.py](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/backend/src/apps/items/management/commands/setup_periodic_tasks.py#L19-L38) nunca agenda `flushexpiredtokens` (do `simplejwt.token_blacklist`, que cresce a cada 30 min por usuário ativo devido a `ROTATE_REFRESH_TOKENS=True`) nem limpeza de `django_celery_results` (`CELERY_RESULT_EXTENDED=True`).
3. **N+1 potencial em `ItemHistoryView`:** [audit/views.py](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/backend/src/apps/audit/views.py#L40) faz `select_related("responsible")`, esquecendo `"item"` e `"collection_point"` (diferente de `AuditEventViewSet` na L62).
4. **Cache imutável quebrando atualizações de estáticos:** [nginx.conf](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/backend/docker/nginx.conf#L34) aplica `Cache-Control: public, max-age=2592000, immutable` (30 dias) em `/static/`, mas [settings.py](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/backend/src/config/settings.py#L416) usa `StaticFilesStorage` (sem hash no nome do arquivo) em vez de `ManifestStaticFilesStorage`.

---

## 4. Problemas de Organização, Estruturação e Qualidade de Código

### 4.1. Bagunça Estrutural, Código Morto e Erros de Digitação no Frontend
1. **Quatro cópias mortas do mesmo componente com nomes trocados/errados:**
   - [frontend/app/components/funcionario/CardEestatistica.tsx](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/frontend/app/components/funcionario/CardEestatistica.tsx#L11) (erro de digitação `CardEestatistica` — 0 usos).
   - [frontend/app/components/funcionario/SIdebarFuncionario.tsx](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/frontend/app/components/funcionario/SIdebarFuncionario.tsx#L11) (erro de digitação `SIdebar` **e contém `export default function CardEstatistica` copiado por engano dentro dele!** — 0 usos).
   - [frontend/app/components/funcionario/HeaderFuncionario.tsx](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/frontend/app/components/funcionario/HeaderFuncionario.tsx#L11) (**também contém `export default function CardEstatistica` copiado por engano!** — 0 usos).
   - [frontend/components/funcionario/CardEstatistica.tsx](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/frontend/components/funcionario/CardEstatistica.tsx#L11) (4ª cópia — 0 usos externos).
2. **Inversão semântica de diretórios:** O layout da **área do usuário comum** (`PrivateLayout` e `Sidebar`) está salvo dentro de `frontend/app/components/funcionario/` ([PrivateLayout.tsx](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/frontend/app/components/funcionario/PrivateLayout.tsx#L1-L23)), enquanto os componentes reais do funcionário ficam em `frontend/components/funcionario/`.
3. **Rota órfã e mockada (`Favoritos.tsx`):** [frontend/app/itens-favoritos/Favoritos.tsx](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/frontend/app/itens-favoritos/Favoritos.tsx#L26-L75) possui dados fictícios hardcoded (`favoritosIniciais` com imagens do Unsplash), não possui `page.tsx` (retorna 404), não existe no backend, mas ainda consta no `matcher` de [proxy.ts](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/frontend/proxy.ts#L114).
4. **Duplicação massiva nos proxies BFF (`*-proxy.ts`):** Os 6 arquivos (`items-proxy.ts`, `staff-proxy.ts`, `collection-points-proxy.ts`, `custody-proxy.ts`, `profile-proxy.ts`, `dashboard-proxy.ts`) repetem manualmente toda a lógica de leitura de cookies, `refreshSession()`, gravação de `Set-Cookie`, cópia de `Retry-After` e tratamento de erro `502`.
5. **Tipagem fraca e conflito de configuração TS/JS:**
   - `"strict": false` em [tsconfig.json](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/frontend/tsconfig.json#L11) desativa `strictNullChecks` e `noImplicitAny` (ex.: `{ children }` sem tipo em [app/layout.tsx](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/frontend/app/layout.tsx#L24)).
   - Coexistência indevida de [jsconfig.json](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/frontend/jsconfig.json#L1-L7) (com alias `@/*`) e [tsconfig.json](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/frontend/tsconfig.json#L1-L37) (sem `paths`).
6. **Ausência de formatador (Prettier) e linhas ilegíveis:** Arquivos como [StaffDashboard.tsx](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/frontend/components/funcionario/StaffDashboard.tsx#L17-L20), [StaffReturns.tsx](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/frontend/components/funcionario/StaffReturns.tsx#L32-L67) e [StaffItemDetail.tsx](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/frontend/components/funcionario/StaffItemDetail.tsx#L14-L15) comprimem componentes inteiros em **linhas únicas de 900 a 1.400+ caracteres**, enquanto outros arquivos colocam linhas em branco duplas entre cada instrução.
7. **Hack frágil de fonte interna sobrescrito por `Arial`:** [app/layout.tsx](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/frontend/app/layout.tsx#L6-L13) importa fontes de um caminho interno privado do devtools do Next (`../node_modules/next/dist/next-devtools/server/font/...`), e logo em seguida [globals.css](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/frontend/app/globals.css#L19) sobrescreve `body { font-family: Arial, Helvetica, sans-serif; }`, inutilizando a fonte Geist na maior parte da interface.

### 4.2. Falhas de Modelagem, Código Morto e Inconsistências no Backend
1. **Fluxo morto de PNG de QR Code de retirada:** `WithdrawalAuthority.qr_image` ([operations/models.py](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/backend/src/apps/operations/models.py#L243-L247)), `withdrawal_payload()` ([qrcode_service.py](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/backend/src/services/qrcode_service.py#L52-L54)), bloqueios de rota em `urls.py`/`nginx.conf` e a task diária `cleanup_expired_withdrawal_qrs` ([operations/tasks.py](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/backend/src/apps/operations/tasks.py#L22-L50)) foram construídos para gerenciar arquivos em `media/qrcodes/withdrawals/`, porém `approve_claim()` e `reissue_withdrawal()` **nunca geram nem salvam `qr_image`**.
2. **Bug de `CheckConstraint` em `CustodyRecord` (`OR` em vez de `XOR`):** A docstring em [operations/models.py](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/backend/src/apps/operations/models.py#L91) exige *"Exatamente um detentor é preenchido por registro"*, mas a constraint na linha 128 usa `Q(collection_point__isnull=False) | Q(held_by_user__isnull=False)` (permite ambos preenchidos ao mesmo tempo; deveria usar XOR `^`).
3. **Eventos duplicados na trilha de auditoria:** `transfer_to_point`, `approve_claim` e `confirm_withdrawal` ([operations/services.py](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/backend/src/apps/operations/services.py#L194-L208)) chamam `transition_found_item()` (que grava `STATUS_CHANGED`) e imediatamente gravam um segundo `AuditEvent` (`CUSTODY_TRANSFERRED`, `CLAIM_APPROVED` ou `WITHDRAWAL_CONFIRMED`) na mesma transação. Em contrapartida, edições de `FoundItem`, fotos, `LostReport` e alterações de `User` não geram nenhum evento de auditoria.
4. **Campos `TextField` sem limite de tamanho (`max_length`):** `FoundItem.description`, `LostReport.description`, `Claim.message` e `Claim.decision_note` no backend aceitam megabytes de texto.
5. **Funcionalidades do Backend bloqueadas ou inexistentes no Frontend:**
   - Edição de achados (`PATCH /api/items/found/{code}/`), exclusão de fotos (`DELETE .../photos/{id}/`), encerramento administrativo de itens (`POST .../status/` -> `EXPIRADO`/`ENCAMINHADO`), edição de perdidos (`PATCH /api/items/lost/{code}/`), gestão de usuários por administradores (`GET/PATCH /api/users/{id}/`) e Web Push (`POST /api/notifications/subscriptions/`) estão implementados no Django, mas **bloqueados nas whitelists dos proxies do Next.js e ausentes na UI**.
   - Por outro lado, o [README.md](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/README.md#L16) promete *"Cadastro preventivo de objetos com QR Code"*, funcionalidade inexistente tanto no backend quanto no frontend.
6. **Falta de `.gitignore` na raiz do monorepo, `package-lock.json` fantasma e CI incompleto:**
   - Não há `.gitignore` na raiz; um [package-lock.json](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/package-lock.json#L1-L6) vazio foi versionado na raiz (o que confunde a detecção de workspace root do Next.js 16), enquanto `docker-compose.yml` raiz e `frontend/Dockerfile` seguem não rastreados (`??`).
   - Os workflows [backend-ci.yml](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/.github/workflows/backend-ci.yml#L5) e [frontend-ci.yml](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/.github/workflows/frontend-ci.yml#L5) rodam apenas nas branches `[main, felipe]`, ignorando branches ativas como `iasmim`, e não executam auditoria de segurança (`npm audit`, `pip-audit`, Ruff `S`).

---

## 5. Falhas de UX/UI, Acessibilidade e Fluxos do Usuário

1. **Landing Page 100% inacessível para visitantes (`/` redireciona para `/login`):**
   - [app/page.tsx](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/frontend/app/page.tsx#L74-L413) implementa uma página institucional completa de apresentação do Findly, porém `"/"` foi incluído por engano no `matcher` de [proxy.ts](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/frontend/proxy.ts#L105). Todo visitante não autenticado que acessa `/` sofre redirect `303` imediato para `/login`; e quem já está autenticado vê botões `"Começar agora"` apontando de volta para `/login`! Além disso, o rodapé exibe telefone/WhatsApp fictícios `(83) 99999-9999` ([app/page.tsx](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/frontend/app/page.tsx#L381-L390)).
2. **Textos corrompidos (Mojibake UTF-8 + BOM) exibidos ao usuário:**
   - [proxy.ts](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/frontend/proxy.ts#L3) contém um caractere BOM (`\uFEFF`) perdido na linha 3 e retorna respostas de texto puro sem `charset=utf-8` com acentuação corrompida nas linhas 40 e 79: `"NÃ£o foi possÃ­vel validar a sessÃ£o. Tente novamente."` e `"Acesso restrito a funcionÃ¡rios."`.
3. **Erros de cadastro ocultados do usuário e estilizados como mensagem informativa azul:**
   - Em [lib/api.ts](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/frontend/lib/api.ts#L73-L82), `cadastrarUsuario()` faz `await resposta.json()` sem `.catch()` (quebra se vier HTML 502/429) e lê apenas `resultado.detail`. Como o DRF retorna erros de validação por campo (`{"email": ["Já existe uma conta..."]}` ou `{"password": [...]}`), a mensagem específica do servidor é **sempre descartada**, exibindo apenas `"Não foi possível realizar o cadastro."`.
   - Em [cadastro/page.tsx](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/frontend/app/cadastro/page.tsx#L432-L439), erros e sucessos usam a mesma caixa azul (`bg-blue-50 text-blue-900`) com `role="status"` em vez de vermelho com `role="alert"`. Além disso, a validação local exige número na senha (`/\d/.test(senha)`), divergindo dos validadores do Django.
4. **Links colados sem espaçamento e cabeçalhos comentados em `/login` e `/cadastro`:**
   - Em [login/page.tsx](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/frontend/app/login/page.tsx#L294-L297), os dois `<Link>` ficam colados na mesma linha sem espaço: `Esqueceu sua senha?Reenviar verificação de e-mail`.
   - Os cabeçalhos superiores foram comentados ([login/page.tsx](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/frontend/app/login/page.tsx#L117-L142) e [cadastro/page.tsx](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/frontend/app/cadastro/page.tsx#L100-L121)), mas o container manteve `min-h-[calc(100vh-74px)]` e o import morto de `ArrowLeft`.
5. **Ausência total de leitor de câmera para QR Code na devolução:**
   - Em [StaffReturns.tsx](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/frontend/components/funcionario/StaffReturns.tsx#L54), o funcionário não tem opção de ler o QR Code apresentado no celular do aluno pela câmera do dispositivo: existe apenas um `<input type="password">` (que ainda mascara os caracteres digitados!), obrigando a digitação/colagem manual às cegas de um token de 43 caracteres.
6. **Re-mount completo de Sidebar e Header na área do usuário:**
   - Enquanto `/funcionario/*` utiliza `app/funcionario/layout.tsx`, todas as páginas do usuário importam `<PrivateLayout>` dentro de cada `page.tsx` ([dashboard/page.tsx](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/frontend/app/dashboard/page.tsx#L81), [ItemList.tsx](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/frontend/components/ItemList.tsx#L259), [MyClaims.tsx](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/frontend/components/MyClaims.tsx#L44)), destruindo e recriando `Sidebar`, `UserHeader` e `NotificationDropdown` a cada mudança de rota.
7. **Fluxos incompletos de conta e itens:**
   - Usuário autenticado não pode alterar a própria senha informando a senha atual ([AccountPages.tsx](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/frontend/components/AccountPages.tsx#L17-L20) manda para `/recuperar-senha`).
   - O campo `contact_note` de `LostReport` é exibido em [ItemCard.tsx](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/frontend/components/items/ItemCard.tsx#L106-L110), mas **não existe campo de entrada** em [CreateItemForm.tsx](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/frontend/components/CreateItemForm.tsx#L155-L235).
   - [verificar-email/page.tsx](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/frontend/app/verificar-email/page.tsx#L16-L66) consome o token de uso único automaticamente no `useEffect`, podendo ser invalidado por antivírus/scanners de links de e-mail corporativo antes do clique humano.
   - Botão `"Excluir conta"` permanentemente desabilitado ([AccountPages.tsx](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/frontend/components/AccountPages.tsx#L40)) e texto provisório *"política de privacidade que será disponibilizada"* ([cadastro/page.tsx](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/frontend/app/cadastro/page.tsx#L423)).

---

## 6. Plano Priorizado de Correção

1. **Prioridade P0 (Imediata — Segurança e Funcionamento Básico):**
   - Atualizar `Django==5.2.20` (ou `6.1.4`), `Pillow==13.0.0`, `gunicorn==27.0.1` no backend e `next@16.5.0`, `eslint-config-next@16.5.0`, `react@19.3.1`, `react-dom@19.3.1` + `npm audit fix` no frontend.
   - Corrigir `get_client_ip()` e aplicar TTL real por IP no honeypot ([honeypot.py](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/backend/src/security/honeypot.py#L54-L101)), além de remover o `time.sleep()` síncrono.
   - Configurar repasse seguro de IP real entre Next.js e Django + `NUM_PROXIES` no DRF + validação de `Origin` em [login/route.ts](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/frontend/app/api/auth/login/route.ts#L10).
   - Corrigir `DJANGO_ALLOWED_HOSTS` no Docker e servir `/media/` por caminho relativo/proxy para restaurar a exibição de fotos.
   - Remover `"/"` do `matcher` em [proxy.ts](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/frontend/proxy.ts#L105) e corrigir a codificação UTF-8/BOM do arquivo.
2. **Prioridade P1 (Curto Prazo — Performance e Confiabilidade):**
   - Eliminar `finishLoadingCycle` ([loading-cycle.ts](file:///c:/Users/filho/OneDrive/Desktop/Findly-BACKEND/frontend/lib/loading-cycle.ts)).
   - Validar assinatura/expiração do JWT localmente no `proxy.ts` em vez de chamar `/api/users/me/` a cada rota/prefetch, e criar endpoint dedicado de contadores do dashboard.
   - Corrigir o N+1 de `CollectionPointViewSet` com `annotate()` e unificar o polling de notificações pausando quando `document.hidden === true`.
   - Limitar `Image.MAX_IMAGE_PIXELS` (ex.: `25_000_000`), ler `settings.MAX_UPLOAD_SIZE_MB` em `photo_service.py`, limitar máximo de fotos por item e agendar `flushexpiredtokens` no Celery Beat.
3. **Prioridade P2 (Médio Prazo — Arquitetura, Limpeza e UX):**
   - Excluir os 5 arquivos mortos/duplicados (`CardEestatistica.tsx`, `SIdebarFuncionario.tsx`, `app/components/funcionario/HeaderFuncionario.tsx`, `CardEstatistica.tsx`, `Favoritos.tsx`), remover `package-lock.json` da raiz, criar `.gitignore` na raiz e unificar os 6 `*-proxy.ts` em um único cliente BFF.
   - Mover `PrivateLayout` para um Route Group `app/(usuario)/layout.tsx`, ativar `"strict": true` no TypeScript, adicionar Prettier e implementar leitura de QR Code via câmera em `StaffReturns.tsx`.
   - Corrigir a extração de erros por campo em `cadastrarUsuario()`, adicionar espaçamento entre links no login, incluir campo `contact_note` no formulário e criar endpoint autenticado de troca de senha.

# Auditoria e Remediação Findly - 2026-12-02

## Escopo

- Relatório histórico: `relatorio_avaliacao_findly.md` (gerado por Gemini 4 Argon; **não alterado**, mantido como evidência).
- Objetivo desta trilha: validar achados, registrar gaps adicionais, corrigir problemas confirmados e rastrear execução.

## Status geral

- **Fase atual**: remediação concluída; PR [#7](https://github.com/iasmimianny/FINDLY/pull/7) aberto com CI verde. Pendentes: smoke prod real e revisão visual da UX.
- **Branch**: `audit/remediacao-relatorio-findly` (não alterar `main`).
- **Política de retenção de resultados Celery**: `CELERY_RESULT_EXPIRES=604800` (7 dias) por default. Com backend Redis, a expiração é o TTL das chaves; `celery.backend_cleanup` roda diariamente às 04:30 e cobre backends de banco. Ajustar via env se a operação exigir retenção maior.

## Validação do relatório (resumo)

| Achado | Status | Evidência | Ação |
|---|---:|---|---|
| `npm audit` frontend 10 vulns (2C/1A/7M) | Confirmado | `cd frontend; npm audit --json` | Atualizar deps e revisar lockfile |
| Advisories Next listadas no relatório | Confirmado pelo audit | `npm audit` inclui GHSA citadas para `next` | Atualizar `next`/`eslint-config-next` |
| React/RSC GHSA-xqc2-xf4c-x3h3 CVSS 9.5 | Não confirmado localmente | `npm audit` não reportou react; websearch indisponível | Validar manualmente em GHSA/OSV; atualizar se aplicável |
| `cross-spawn` crítica Windows | Confirmado | `npm audit` | Atualizar cadeia eslint/transitiva |
| `next-themes` sem uso | Confirmado | Sem imports em `frontend` | Remover |
| Django/Pillow/gunicorn CVEs/CVSS externos | Parcial | Versões locais confirmadas; CVE externo não verificado aqui | Atualizar versões e registrar validação externa pendente |
| `django-simple-history` sem `HistoricalRecords` | Confirmado | settings/middleware/req; grep sem uso | Remover ou implementar uso real |
| Honeypot confia em primeiro XFF | Confirmado | `backend/src/security/honeypot.py:get_client_ip` | Validar IP, usar REMOTE_ADDR/hop confiável |
| Honeypot blocklist sem TTL real | Confirmado | `block_ip` usa SADD sem expiração; TTL só em hits | Trocar para chave por IP com TTL |
| Honeypot log injection/chave Redis por IP não validado | Confirmado | IP interpolado em key/log | Validar `ip_address`, logar com `%r`/sanitização |
| BFF Next não repassa IP real ao Django; risco de throttle compartilhado | Confirmado | rotas auth BFF sem XFF/identidade confiável | Definir boundary confiável BFF->Django |
| DRF sem `NUM_PROXIES` | Confirmado | `settings.py` REST_FRAMEWORK | Definir conforme proxy real; não confiar em XFF bruto |
| Login BFF sem checagem de Origin | Confirmado | `frontend/app/api/auth/login/route.ts` | Adicionar validação de origin |
| Docker `DJANGO_ALLOWED_HOSTS` não inclui `web` | Confirmado | root compose usa `DJANGO_API_URL=http://web:8000`; settings default sem `web` | Ajustar env dev compose / hosts |
| URLs de mídia quebram com host interno | Plausível/alto | serializer de imagem + SSR interno | Servir mídia por caminho relativo/proxy seguro |
| Upload imagem: MAX_IMAGE_PIXELS/limite config/limite fotos | Confirmado | `photo_service.py`, `items/views.py` | Limitar pixels, ler settings, limitar fotos por item |
| Honeypot `time.sleep` em worker síncrono | Confirmado | `admin_honeypot_view` | Remover sleep síncrono ou mover para mecanismo async-safe |
| Container backend root + build deps em runtime | Confirmado | `backend/Dockerfile` | Multi-stage + user não-root |
| Admin pode desativar superuser; rebaixamento ativo não revoga tokens | Confirmado | `users/serializers.py`, `users/views.py` | Bloquear/desativar com regra segura; revogar em mudança sensível |
| Push subscription vaza chaves p256dh/auth | Confirmado | `notifications/serializers.py:to_representation` | Não retornar chaves secretas; endpoint seguro |
| Push subscription não valida endpoint/reativa is_active | Confirmado | serializer `update_or_create` | Validar `is_supported_endpoint`, set `is_active=True` |
| Claims visíveis a qualquer operador; mural expõe detalhes antifraude | Confirmado | `operations/views.py`, `permissions.py`, `items/serializers.py` | Restringir por responsabilidade/ponto; reduzir exposição no mural |
| Docs/schema/redoc públicos; admin URL default; 0.0.0.0 em ALLOWED_HOSTS; /media sem nosniff/CSP; sem Argon2 | Confirmado | `urls.py`, `settings.py`, `nginx.conf` | Hardening configurável por ambiente |
| `loadingCycleMs` atraso artificial 2.4s | Confirmado | `frontend/lib/loading-cycle.ts` | Remover/ajustar |
| `proxy.ts` chama `/users/me` por request/prefetch; race refresh | Parcial | `proxy.ts`, `session-refresh.ts` | Otimizar validação local/JWKS/claims; endurecer refresh lock |
| N+1 pontos de coleta | Confirmado | `CollectionPoint` properties + serializer + viewset | Annotate count |
| Notificação polling duplicado/cota | Plausível | não revalidado completamente | Inspecionar e corrigir |
| `flushexpiredtokens` ausente | Confirmado | `setup_periodic_tasks.py` | Agendar limpeza |
| Static immutable sem manifest | Confirmado | `nginx.conf`, `settings.py` | ManifestStaticFilesStorage/estratégia compatível |
| `proxy.ts` matcher inclui `/`, BOM/mojibake | Confirmado | `frontend/proxy.ts` | Remover `/`, corrigir encoding/mensagens |
| `cadastrarUsuario` engole erros de campo; aviso azul | Confirmado | `frontend/lib/api.ts`, `cadastro/page.tsx` | Parse por campo + estado erro/sucesso |
| `StaffReturns` sem leitura por câmera; token password | Confirmado | `StaffReturns.tsx` | Adicionar scanner/camera + UX segura |

## Gaps adicionais encontrados na validação

| Gap | Severidade | Evidência | Correção planejada |
|---|---:|---|---|
| Headers hardening ausentes | Média | settings sem `SECURE_CONTENT_TYPE_NOSNIFF`, `SECURE_REFERRER_POLICY`, etc. | Adicionar defaults seguros |
| BFF sem modelo explícito de confiança | Alta | BFF chama Django sem credencial interna/IP confiável | Header interno assinado/segredo + validação no Django/proxy |
| Uploads de mídia sem nosniff/CSP no nginx | Média | `location /media/` sem headers | Adicionar nosniff e CSP restritiva |
| Revogação de tokens incompleta em mudanças de role/privilégio | Alta | `perform_update` só revoga quando inativo | Revogar em mudanças sensíveis |
| Push endpoint não validado antes de persistir | Média | serializer não chama `is_supported_endpoint` | Validar no serializer |
| CI sem auditoria de segurança | Média | workflows backend/frontend sem audit | Adicionar jobs/steps de audit |
| Schema público sem gate por ambiente | Média | docs/schema/redoc sempre expostos | Tornar configurável, default restrito fora dev |
| `.gitignore` na raiz ausente; `package-lock.json` raiz fantasma | Baixa | raiz do repo | Limpar/ignorar conforme política |

## Divisão de tarefas (Gemini Carbon 4 via agy)

> Registrar aqui comandos, IDs de sessão/conversa, prompts e resultados. Se `agy` não suportar delegação direta no ambiente, manter este bloco como handoff operacional.

| ID | Prioridade | Área | Responsável | Status | Prompt/Comando | Resultado |
|---|---|---|---|---|---|---|
| T1 | P0 | Backend segurança | Gemini Carbon 4 (agy) | Pendente | TBD | - |
| T2 | P0 | Frontend BFF/auth/proxy | Gemini Carbon 4 (agy) | Pendente | TBD | - |
| T3 | P1 | Performance/DB/cache | Gemini Carbon 4 (agy) | Pendente | TBD | - |
| T4 | P1 | Deps/CI/hardening | Codex | Parcial | local | CI audit adicionado; Next 16.5.0, npm audit fix, Pillow 13.0.0, pip-audit limpo; validar lock/build em CI |
| T5 | P2 | UX/limpeza | Codex | Parcial | local | QR câmera/Notificação/cadastro ajustados |

## Log de execução

| Data/hora | Agente | Ação | Arquivos | Validação | Resultado |
|---|---|---|---|---|---|
| 2026-12-02 | Codex | Validação inicial do relatório + criação deste tracker | `docs/auditoria-remediacao-findly.md` | inspeção de código, `npm audit`, grep | Concluído |
| 2026-12-02 | Codex | Honeypot: IP normalizado/validado, XFF só de proxy confiável, blocklist por chave com TTL, remoção de tarpit síncrono, sanitização de log | `backend/src/security/honeypot.py`, `backend/src/config/settings.py` | `pytest src/apps/users src/apps/notifications src/apps/authentication src/security -q` (falhas iniciais em notif por mudança segura; corrigidas) | Concluído |
| 2026-12-02 | Codex | Upload de foto: limite por `MAX_UPLOAD_SIZE_MB`, `MAX_IMAGE_PIXELS`, verificação de pixels antes do processamento | `backend/src/services/photo_service.py` | testes de segurança/apps alvo | Concluído |
| 2026-12-02 | Codex | Push subscriptions: não expor `p256dh/auth`, validar endpoint suportado, reativar `is_active` ao reinscrever | `backend/src/apps/notifications/serializers.py`, `backend/src/apps/notifications/tests/test_api.py` | `pytest src/apps/notifications/tests/test_api.py -q` (8 passed) | Concluído (mudança de contrato segura) |
| 2026-12-02 | Codex | Privilégios: bloquear desativação de superuser por rota admin; revogar tokens em mudanças sensíveis (ativo/role/superuser) | `backend/src/apps/users/serializers.py`, `backend/src/apps/users/views.py` | testes apps alvo | Concluído |
| 2026-12-02 | Codex | Hardening: `DRF NUM_PROXIES`, headers seguros base, nginx `/media` com nosniff+CSP restritiva | `backend/src/config/settings.py`, `backend/docker/nginx.conf` | inspeção; testes apps alvo | Concluído |
| 2026-12-02 | Codex | Frontend P0 rápido: Origin check no login BFF, remoção BOM/mojibake e `/` do matcher do proxy, `loading-cycle` sem atraso artificial | `frontend/app/api/auth/login/route.ts`, `frontend/proxy.ts`, `frontend/lib/loading-cycle.ts` | inspeção estática | Concluído; validação de build/lint frontend pendente |
| 2026-12-02 | Codex | Delegação agy Gemini Carbon 4 tentada com ID fornecido; ID inexistente | comando `agy --conversation 434227f5-7ea1-4107-b43b-2c4fc23957cf ...` | CLI retornou `trajectory not found` | Resolvido criando nova conversa |
| 2026-12-03 | Codex | AGY Carbon High execução 1/3 (proxy/session-refresh/BFF IP contrato) | `agy --model gemini-4-carbon-high --mode accept-edits --dangerously-skip-permissions ...` | timeout 420s, exit 143, sem output; `git diff` sem novas mudanças | **Sem entrega**; relançar em escopo menor ou assumir no Codex |
| 2026-12-03 | Codex | Hardening backend: docs API gate por env (`API_DOCS_ENABLED`, default DEBUG), Argon2 hasher adicionado, limite `MAX_PHOTOS_PER_ITEM` no upload | `backend/src/config/settings.py`, `backend/src/config/urls.py`, `backend/requirements.txt`, `backend/src/apps/items/views.py` | pytest alvo users/auth/notif/security após instalar argon2 no venv | Concluído |
| 2026-12-03 | Codex | Claims: escopo de operador restrito a pontos com custódia do item; permissão de leitura alinhada; testes atualizados para comportamento mais restrito | `backend/src/apps/operations/views.py`, `backend/src/apps/operations/permissions.py`, `backend/src/apps/operations/tests/test_withdrawals.py` | `pytest src/apps/operations/tests/test_claims.py src/apps/operations/tests/test_withdrawals.py -q` (40 passed) | Concluído; revisar impacto no front/operator UX |
| 2026-12-03 | Codex | `flushexpiredtokens` agendado no setup_periodic_tasks; docker-compose dev inclui host `web` em `DJANGO_ALLOWED_HOSTS` | `backend/src/apps/items/management/commands/setup_periodic_tasks.py`, `docker-compose.yml` | inspeção estática | Concluído |
| 2026-12-03 | Codex | Frontend BFF/cadastro hardening: `[...segments]` trata upstream não-JSON; login/segments com mensagens corrigidas e headers no-store; session-refresh dedupe race fix; proxy.ts BOM/mojibake removidos; cadastro trata `ApiError.fieldErrors`, aviso erro/sucesso com role/cores, validação senha alinhada ao mínimo backend | `frontend/app/api/auth/[...segments]/route.ts`, `frontend/app/api/auth/login/route.ts`, `frontend/lib/session-refresh.ts`, `frontend/proxy.ts`, `frontend/lib/api.ts`, `frontend/app/cadastro/page.tsx` | eslint direcionado (sem erros reportados no trecho capturado); build/lint completo pendente | Parcial; proxy ainda chama `/users/me` por request |
| 2026-12-03 | Codex | Proxy valida JWT localmente (exp/role/token_type) antes de `/users/me`; StaffReturns com scanner QR via `BarcodeDetector` e fallback manual; NotificationCenter pausa polling quando `document.hidden`; next.config permite mídia localhost/web em dev | `frontend/proxy.ts`, `frontend/components/funcionario/StaffReturns.tsx`, `frontend/components/NotificationCenter.tsx`, `frontend/next.config.mjs` | eslint direcionado sem erros claros; sem build/lint completo | Parcial; contrato BFF->Django IP confiável ainda pendente |
| 2026-12-03 | Codex | Antifraude mural: FoundItemSerializer oculta description/found_location para usuários não relacionados; claims operator scope aplicado por custódia do ponto | `backend/src/apps/items/serializers.py`, `backend/src/apps/operations/views.py`, `backend/src/apps/operations/tests/test_claims.py` | operations claims 21 passed, withdrawals 20 passed | Concluído; revisar impacto no front público |

## Como registrar correções

Para cada correção, adicionar:
- **Achado**: ID/seção do relatório ou gap adicional.
- **Risco**: impacto real.
- **Correção**: mudança feita.
- **Arquivos**: lista.
- **Validação**: testes/comandos.
- **Pendências**: o que falta.

| 2026-12-03 | Codex | Antifraude UX/backend: FoundItemSearchFilter restringe busca pública a title/public_code; teste API cobrindo omissão de campos sensíveis e busca por localização oculta. Frontend: fallbacks seguros em ItemCard/StaffInventory/StaffItemDetail/ClaimModal/dashboard-proxy/ItemList; testes item-actions atualizados. | `backend/src/apps/items/views.py`, `backend/src/apps/items/tests/test_found_items_api.py`, `frontend/lib/items.ts`, `frontend/components/items/ItemCard.tsx`, `frontend/components/items/ClaimModal.tsx`, `frontend/components/ItemList.tsx`, `frontend/components/funcionario/StaffInventory.tsx`, `frontend/components/funcionario/StaffItemDetail.tsx`, `frontend/lib/dashboard-proxy.ts`, `frontend/app/dashboard/page.tsx`, `frontend/tests/item-actions.test.cjs` | pytest found-items/photos 31 passed; eslint OK | Parcial; revisar UX manual em telas públicas |
| 2026-12-03 | Codex | Prod hardening/ops: CELERY_RESULT_EXPIRES default 7d; BFF_SHARED_SECRET/BFF_TRUSTED_PROXIES/DRF_NUM_PROXIES/API_DOCS_ENABLED expostos em backend/docker-compose.prod.yml e env examples. | `backend/src/config/settings.py`, `backend/docker-compose.prod.yml`, `backend/.env.production.example`, `backend/.env.example` | pytest alvo 31 passed; lint OK | Pendente smoke prod real com .env.production/segredos corretos e confirmação; definir BFF_TRUSTED_PROXIES para IP/rede do proxy/nginx em prod |
| 2026-12-03 | Codex | Higiene do repo: `.gitignore` raiz criado (env, venv, caches, mídia, logs, node/next) e `package-lock.json` fantasma da raiz removido (sem `package.json` raiz). | `.gitignore`, `package-lock.json` | `git status` limpo; CI verde | Concluído |
| 2026-12-03 | Codex | Smoke antifraude via API no stack dev: dono vê `description/found_location`, usuário não relacionado recebe vazio, operador/admin veem completo; `mine=yes` não libera busca sensível. Fallbacks exatos cobertos por `node --test`. | API `/api/items/found/{code}/`, `frontend/tests/item-actions.test.cjs` | 4 perfis testados; `node --test` 8 passed | Concluído via API; revisão visual no navegador ainda recomendada |
| 2026-12-03 | Codex + OPUS (agy) | Revisão do fix `1a566b2`: `mine=yes` liberava busca em `description/found_location` sem limitar aos próprios registros (BooleanWidget só aceita `1/true`). Filtro agora aceita apenas `1/true`, usa `view.search_fields` no caso autorizado e `public_search_fields` no público. `LostReportSearchFilter` removido: `LostReportSerializer` já expõe `description/lost_location` a autenticados, então restringir a busca não protegia nada; `LostReportViewSet` volta ao `SearchFilter` padrão. Teste adicionado para `mine=yes` não vazar localização. | `backend/src/apps/items/views.py`, `backend/src/apps/items/tests/test_found_items_api.py` | `pytest test_found_items_api.py test_lost_reports_api.py -q` (30 passed); black/ruff OK | Concluído; decidir se o mural de LostReport deve ocultar campos sensíveis (hoje expõe a autenticados) |
| 2026-12-03 | Codex | E2E Playwright do mural: usuário não relacionado vê fallback e não recebe local/descrição; busca pública por local oculto retorna vazio; dono e operador veem dados completos. Workflow `E2E (Playwright)` sobe a stack, roda `seed_demo` e executa os testes no CI. | `frontend/playwright.config.ts`, `frontend/e2e/antifraude.spec.ts`, `frontend/e2e/support.ts`, `frontend/package.json`, `.github/workflows/e2e.yml`, `README.md` | 4 E2E passaram contra `localhost:3001`; lint/tsc OK | Concluído no host; validar execução Docker no CI |
| 2026-12-03 | Codex | E2E no CI revelou que a checagem de origem CSRF usava `request.nextUrl.origin`; no container (`--hostname 0.0.0.0`) isso virava `http://0.0.0.0:3000` e bloqueava login/escritas com 403. Criado `isSameOrigin` baseado em `Host`/`X-Forwarded-Host`/`X-Forwarded-Proto`, aplicado em login, logout, auth, verify-email e proxies de itens/perfil/staff/custódia/pontos. | `frontend/lib/same-origin.ts`, rotas e proxies em `frontend/app/api/**`, `frontend/lib/*-proxy.ts`, testes `frontend/tests/*.test.cjs` | 71 testes node pass; lint/tsc/build OK; E2E no Docker passou no CI (4/4) | Concluído |
| 2026-12-03 | Codex | Dev Docker: `web` adicionado ao `DJANGO_ALLOWED_HOSTS` do `.env.example` para o BFF conseguir chamar `http://web:8000`. | `backend/.env.example` | host-run Next + Django validados | Concluído; `.env` local existente precisa ser atualizado se usar BFF no Docker |
| 2026-12-03 | Codex | Mural de perdidos (decisão do produto): `LostReportSerializer` oculta `lost_location` para quem não é dono/operador/admin; `description` continua visível. `LostReportSearchFilter` volta a existir com escopo por dono: busca pública ignora o local, dono pesquisa o local dos próprios alertas, operador/admin buscam tudo. Frontend usa fallback "Local exato visível apenas para o dono". | `backend/src/apps/items/serializers.py`, `backend/src/apps/items/views.py`, `backend/src/apps/items/tests/test_lost_reports_api.py`, `frontend/lib/items.ts`, `frontend/tests/item-actions.test.cjs`, `frontend/e2e/lost-location.spec.ts` | `pytest src/apps/items/tests/test_lost_reports_api.py` 12 passed; suíte 306 passed; `node --test` 71 passed; Playwright 7/7 | Concluído |
| 2026-12-03 | Codex | Deploy de produção preparado sem subir: validador de `.env.production` (placeholders, HTTPS, proxies, SMTP/Gmail, VAPID, limites e `docker compose config`), alvos `make check-prod-env`/`prod-config`, guia de deploy, `frontend/.env.example`, Gmail e `localhost` no example. | `backend/scripts/check_prod_env.py`, `backend/.env.production.example`, `docs/deploy-producao.md`, `frontend/.env.example`, `Makefile`, `README.md` | Validador reprova o example (20 erros) e aprova env sintético com `docker compose config` OK; nenhum deploy real executado | Concluído; smoke real pendente de segredos e `BFF_TRUSTED_PROXIES` reais |
| 2026-12-03 | Codex | Deploy acadêmico via Cloudflare Quick Tunnel: frontend Next.js no Compose de produção, `cloudflared` publicando só o frontend, rede fixa `172.28.0.0/24`, API privada e `SECURE_SSL_REDIRECT=False` documentado. | `backend/docker-compose.prod.yml`, `frontend/Dockerfile`, `docs/deploy-producao.md`, `backend/.env.production.example` | `docker compose config --quiet` OK; validador com 13 erros restantes (segredos/URL do túnel/VAPID) | Preparado; nenhum deploy real executado |
| 2026-12-03 | Codex | Quick Tunnel operacional: `set_tunnel_url.py`/`make tunnel-url` gravam a URL efêmera em `FRONTEND_URL`/CORS/CSRF e recriam `web`/`worker`/`beat`; validador aceita a URL pendente via `DEPLOY_MODE=cloudflare_quick_tunnel`; segredos locais gerados; push desligado (frontend sem subscription); `make prod-up`; `BffClientIpMiddleware` registrado; runbook/`oracle_bootstrap.sh`. | `backend/scripts/set_tunnel_url.py`, `backend/scripts/check_prod_env.py`, `backend/scripts/oracle_bootstrap.sh`, `backend/src/config/settings.py`, `Makefile`, `backend/.env.production.example`, `docs/deploy-producao.md` | `py_compile`/`bash -n` OK; `docker compose config --quiet` OK; `manage.py check` OK; backend 307 passed; validador com 1 erro (App Password do Gmail) e 5 avisos | Preparado; nenhum deploy real executado |
| 2026-12-03 | Codex | Correção de mídia no modo túnel: o BFF chama o nginx (`http://nginx:80`) em vez do gunicorn direto, pois só o nginx serve `/media/` em produção; `nginx` ganhou healthcheck e o `frontend` passou a esperar por ele; `nginx` entrou em `DJANGO_ALLOWED_HOSTS` e no `remotePatterns` do Next. | `backend/docker-compose.prod.yml`, `backend/.env.production.example`, `frontend/next.config.mjs`, `docs/deploy-producao.md` | `docker compose config --quiet` OK; validador mantém 1 erro (App Password) | Preparado; smoke de upload pendente do deploy |

# =============================================================================
# Findly Frontend — Imagem Next.js (dev/prod)
# =============================================================================
# Produção: build multi-stage com output "standalone" (node_modules enxuto).
# Desenvolvimento: alvo "dev" reutiliza a mesma base, instalando deps e rodando
# `next dev` com bind mount do código.
# =============================================================================

FROM node:24-alpine AS base
WORKDIR /app
ENV NEXT_TELEMETRY_DISABLED=1

# ---------------------------------------------------------------------------
# Dependências
# ---------------------------------------------------------------------------
FROM base AS deps
COPY package.json package-lock.json ./
# npm ci falha se o lockfile não bater; usamos --ignore-scripts por segurança
# (nenhuma dependência do projeto exige postinstall).
RUN npm ci --ignore-scripts

# ---------------------------------------------------------------------------
# Desenvolvimento (bind mount do código, deps do container)
# ---------------------------------------------------------------------------
FROM base AS dev
COPY --from=deps /app/node_modules ./node_modules
COPY . .
EXPOSE 3000
CMD ["npm", "run", "dev", "--", "--hostname", "0.0.0.0", "--port", "3000"]

# ---------------------------------------------------------------------------
# Build de produção
# ---------------------------------------------------------------------------
FROM base AS builder
COPY --from=deps /app/node_modules ./node_modules
COPY . .
# Variáveis NEXT_PUBLIC_* são embutidas no bundle no build. NEXT_PUBLIC_API_URL
# fica vazio para o browser usar caminhos relativos (/api/...), servidos pelo
# proxy do Next no container; DJANGO_API_URL é runtime no standalone.
ARG NEXT_PUBLIC_API_URL=
ENV NEXT_PUBLIC_API_URL=$NEXT_PUBLIC_API_URL
# O rewrite de /media (next.config.mjs) e o manifest de rotas são resolvidos em
# tempo de build. A URL interna do Django precisa existir aqui, não só no
# runtime do container.
ARG DJANGO_API_URL=http://web:8000
ENV DJANGO_API_URL=$DJANGO_API_URL
RUN npm run build

# ---------------------------------------------------------------------------
# Runtime de produção (imagem enxuta)
# ---------------------------------------------------------------------------
FROM base AS runner
ENV NODE_ENV=production
ENV HOSTNAME=0.0.0.0
ENV PORT=3000

RUN addgroup --system --gid 1001 nodejs \
    && adduser --system --uid 1001 nextjs

COPY --from=builder --chown=nextjs:nodejs /app/.next/standalone ./
COPY --from=builder --chown=nextjs:nodejs /app/.next/static ./.next/static
COPY --from=builder --chown=nextjs:nodejs /app/public ./public

USER nextjs
EXPOSE 3000
CMD ["node", "server.js"]

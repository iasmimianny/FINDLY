import { NextResponse, type NextRequest } from "next/server";

import { isSameOrigin } from "../../../../lib/same-origin";

const backend = (process.env.DJANGO_API_URL ?? process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000").replace(/\/+$/, "");
const allowed = new Set(["register", "resend-verification", "password-reset", "password-reset/confirm"]);
const headers = { "Cache-Control": "no-store" };

export async function POST(request: NextRequest, context: { params: Promise<{ segments: string[] }> }) {
  const { segments } = await context.params;
  const operation = segments.join("/");
  if (!allowed.has(operation) || !segments.every((segment) => /^[a-z-]+$/.test(segment))) {
    return NextResponse.json({ detail: "Rota não encontrada." }, { status: 404, headers });
  }
  if (!isSameOrigin(request)) {
    return NextResponse.json({ detail: "Origem inválida." }, { status: 403, headers });
  }

  let data: unknown;
  try {
    data = await request.json();
  } catch {
    return NextResponse.json({ detail: "Dados inválidos." }, { status: 400, headers });
  }
  if (!data || typeof data !== "object" || Array.isArray(data)) {
    return NextResponse.json({ detail: "Dados inválidos." }, { status: 400, headers });
  }

  try {
    const upstream = await fetch(`${backend}/api/auth/${operation}/`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(data),
      cache: "no-store",
      redirect: "error",
      signal: AbortSignal.timeout(15000),
    });
    const retryAfter = upstream.headers.get("retry-after");
    const responseHeaders = retryAfter ? { ...headers, "Retry-After": retryAfter } : headers;
    const contentType = upstream.headers.get("content-type") ?? "";
    if (contentType.includes("application/json")) {
      const parsed = await upstream.json().catch(() => null);
      if (parsed && typeof parsed === "object") {
        return NextResponse.json(parsed, { status: upstream.status, headers: responseHeaders });
      }
    }
    return NextResponse.json(
      { detail: `Resposta inválida do serviço de conta (HTTP ${upstream.status}).` },
      { status: upstream.ok ? 502 : upstream.status, headers: responseHeaders }
    );
  } catch {
    return NextResponse.json({ detail: "O serviço de conta está indisponível. Tente novamente." }, { status: 502, headers });
  }
}

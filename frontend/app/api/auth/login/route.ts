
import { NextRequest, NextResponse } from "next/server";

import { isSameOrigin } from "../../../../lib/same-origin";

const API_URL = (
  process.env.DJANGO_API_URL ??
  process.env.NEXT_PUBLIC_API_URL ??
  "http://localhost:8000"
).replace(/\/+$/, "");

function bffHeaders(request: Request): HeadersInit {
  const secret = process.env.BFF_SHARED_SECRET;
  if (!secret) return {};
  const forwarded = request.headers.get("x-forwarded-for")?.split(",")[0]?.trim();
  const real = request.headers.get("x-real-ip")?.trim();
  const ip = forwarded || real;
  const h: Record<string, string> = { "X-Findly-BFF-Secret": secret };
  if (ip) h["X-Findly-Client-IP"] = ip;
  return h;
}

export async function POST(request: NextRequest) {
  const headers = { "Cache-Control": "private, no-store" };
  if (!isSameOrigin(request)) {
    return NextResponse.json(
      { detail: "Origem da solicitação inválida." },
      { status: 403, headers }
    );
  }
  try {
    const dados = await request.json();

    if (
      typeof dados.email !== "string" ||
      typeof dados.password !== "string" ||
      !dados.email.trim() ||
      !dados.password
    ) {
      return NextResponse.json(
        { detail: "Informe seu e-mail e sua senha." },
        { status: 400, headers }
      );
    }

    const resposta = await fetch(`${API_URL}/api/auth/login/`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Accept: "application/json",
        ...(bffHeaders(request) as Record<string,string>),
      },
      body: JSON.stringify({
        email: dados.email.trim(),
        password: dados.password,
      }),
      cache: "no-store",
      redirect: "error",
      signal: AbortSignal.timeout(10000),
    });

    const resultado = await resposta.json().catch(() => null);
    if (!resultado || typeof resultado !== "object") {
      console.error("Login: resposta inválida do backend", resposta.status);
      return NextResponse.json(
        { detail: `O backend retornou uma resposta inválida ao entrar (HTTP ${resposta.status}).` },
        { status: 502, headers }
      );
    }

    if (!resposta.ok) {
      return NextResponse.json(
        {
          detail:
            resultado.detail ??
            "Não foi possível realizar o login.",
        },
        { status: resposta.status, headers }
      );
    }

    if (!resultado.access || !resultado.refresh || !resultado.user) {
      return NextResponse.json(
        { detail: "Resposta de autenticação inválida." },
        { status: 502, headers }
      );
    }

    const response = NextResponse.json({
      detail: "Login realizado com sucesso.",
      user: resultado.user,
    }, { headers });

    response.cookies.set("findly_access", resultado.access, {
      httpOnly: true,
      secure: process.env.NODE_ENV === "production",
      sameSite: "lax",
      path: "/",
      maxAge: 30 * 60,
    });

    response.cookies.set("findly_refresh", resultado.refresh, {
      httpOnly: true,
      secure: process.env.NODE_ENV === "production",
      sameSite: "lax",
      path: "/",
      maxAge: 7 * 24 * 60 * 60,
    });

    return response;
  } catch {
    return NextResponse.json(
      { detail: "Não foi possível conectar ao servidor." },
      { status: 500, headers }
    );
  }
}

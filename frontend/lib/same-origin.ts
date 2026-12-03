import type { NextRequest } from "next/server";

/**
 * Valida se a requisição veio da mesma origem pública do frontend.
 *
 * Não comparamos com `request.nextUrl.origin` porque, quando o Next roda com
 * `--hostname 0.0.0.0` (Docker) ou atrás de um proxy, esse valor pode refletir
 * o endereço interno (ex.: `http://0.0.0.0:3000`) enquanto o navegador envia
 * `Origin: http://localhost:3000`. Usamos os headers `Host`/`X-Forwarded-*`,
 * que representam a origem vista pelo cliente.
 */
export function isSameOrigin(request: NextRequest): boolean {
  const origin = request.headers.get("origin")?.trim();
  if (!origin || origin === "null") return false;

  const forwardedHost = request.headers
    .get("x-forwarded-host")
    ?.split(",")[0]
    ?.trim();
  const host =
    forwardedHost ||
    request.headers.get("host")?.trim() ||
    request.nextUrl.host;
  if (!host) return false;

  const forwardedProto = request.headers
    .get("x-forwarded-proto")
    ?.split(",")[0]
    ?.trim();
  const proto = (forwardedProto || request.nextUrl.protocol).replace(/:$/, "");
  if (!proto) return false;

  let expected: string;
  let received: string;
  try {
    expected = new URL(`${proto}://${host}`).origin;
    received = new URL(origin).origin;
  } catch {
    return false;
  }

  return received === expected;
}

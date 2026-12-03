

// ========================================
// TIPOS DO CADASTRO
// ========================================

export type CadastroDados = {
  full_name: string;
  email: string;
  phone?: string;
  password: string;
  password_confirm: string;
};

export type CadastroResposta = {
  detail: string;
  user: {
    id: string | number;
    email: string;
    full_name: string;
  };
};

// ========================================
// TIPOS DO LOGIN
// ========================================

export type LoginDados = {
  email: string;
  password: string;
};

export type LoginResposta = {
  detail: string;
  user: {
    id: string | number;
    email: string;
    full_name: string;
    role?: string;
  };
};

// ========================================
// TRATAMENTO DE ERROS
// ========================================

export type ApiFieldErrors = Record<string, string[]>;

function normalizeFieldErrors(data: unknown): ApiFieldErrors | undefined {
  if (!data || typeof data !== "object" || Array.isArray(data)) return undefined;
  const out: ApiFieldErrors = {};
  for (const [key, value] of Object.entries(data as Record<string, unknown>)) {
    if (key === "detail") continue;
    if (typeof value === "string") out[key] = [value];
    else if (Array.isArray(value)) out[key] = value.filter((v): v is string => typeof v === "string");
  }
  return Object.keys(out).length ? out : undefined;
}

function pickApiMessage(data: unknown, fallback: string): string {
  if (data && typeof data === "object" && !Array.isArray(data)) {
    const detail = (data as Record<string, unknown>).detail;
    if (typeof detail === "string" && detail.trim()) return detail;
    const fieldErrors = normalizeFieldErrors(data);
    const first = fieldErrors ? Object.values(fieldErrors)[0]?.[0] : undefined;
    if (first) return first;
  }
  return fallback;
}

export class ApiError extends Error {
  constructor(
    message: string,
    public readonly status: number,
    public readonly errors?: unknown,
    public readonly fieldErrors?: ApiFieldErrors
  ) {
    super(message);
    this.name = "ApiError";
  }
}

// ========================================
// CADASTRO
// ========================================

export async function cadastrarUsuario(
  dados: CadastroDados
): Promise<CadastroResposta> {
  const resposta = await fetch("/api/auth/register/", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify(dados),
  });

  const resultado = await resposta.json();

  if (!resposta.ok) {
    const mensagem =
      typeof resultado.detail === "string"
        ? resultado.detail
        : "Não foi possível realizar o cadastro.";

    throw new ApiError(mensagem, resposta.status, resultado);
  }

  return resultado as CadastroResposta;
}

// ========================================
// LOGIN COM COOKIES HTTPONLY
// ========================================

export async function loginUsuario(
  dados: LoginDados
): Promise<LoginResposta> {
  const resposta = await fetch("/api/auth/login/", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify(dados),
    credentials: "same-origin",
    cache: "no-store",
  });

  const resultado = await resposta.json().catch(() => null);
  if (!resultado || typeof resultado !== "object") {
    throw new ApiError(
      `O servidor do Findly retornou uma resposta inválida ao entrar (HTTP ${resposta.status}).`,
      resposta.status
    );
  }

  if (!resposta.ok) {
    const mensagem =
      typeof resultado.detail === "string"
        ? resultado.detail
        : "Não foi possível realizar o login.";

    throw new ApiError(mensagem, resposta.status, resultado);
  }

  return resultado as LoginResposta;
}

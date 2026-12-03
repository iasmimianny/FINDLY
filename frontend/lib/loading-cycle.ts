export const loadingCycleMs = 0;

// Mantido por compatibilidade: não adiciona atraso artificial.
// Falhas permanecem imediatas; sair da página cancela a espera.
export function finishLoadingCycle(_startedAt: number, signal: AbortSignal): Promise<void> {
  if (signal.aborted) return Promise.reject(new DOMException("Aborted", "AbortError"));
  return Promise.resolve();
}

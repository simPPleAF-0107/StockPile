export const HOP_BY_HOP_HEADERS = new Set([
  'connection',
  'keep-alive',
  'proxy-authenticate',
  'proxy-authorization',
  'te',
  'trailer',
  'transfer-encoding',
  'upgrade',
  'host',
  'content-length',
]);

export function resolveBackendOrigin(rawBase: string | undefined): string {
  const candidate = (rawBase || 'http://127.0.0.1:8000').trim();
  const parsed = new URL(candidate);
  if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') {
    throw new Error('Unsupported backend proxy protocol');
  }
  if (parsed.username || parsed.password || parsed.search || parsed.hash) {
    throw new Error('Backend proxy URL must contain scheme and host only');
  }
  if (parsed.pathname && parsed.pathname !== '/') {
    throw new Error('Backend proxy URL must not embed a base path');
  }
  return parsed.origin;
}

export function buildUpstreamTargetUrl(
  rawBase: string | undefined,
  pathname: string,
  search: string
): { ok: true; url: string; origin: string } | { ok: false; status: number; detail: string } {
  let origin: string;
  try {
    origin = resolveBackendOrigin(rawBase);
  } catch {
    return { ok: false, status: 500, detail: 'Backend proxy configuration invalid' };
  }

  if (
    !pathname ||
    !/^\/api\/v1(?:\/.*)?$/.test(pathname) ||
    pathname.includes('//') ||
    pathname.includes('..') ||
    pathname.includes('\\') ||
    /%(?:2e|5c|00)/i.test(pathname) ||
    /[\u0000-\u001f\u007f\s@]/.test(pathname)
  ) {
    return { ok: false, status: 400, detail: 'Invalid API proxy path' };
  }

  try {
    const resolved = new URL(`${pathname}${search}`, origin);
    if (resolved.origin !== origin || !/^\/api\/v1(?:\/.*)?$/.test(resolved.pathname)) {
      return { ok: false, status: 400, detail: 'Invalid API proxy path' };
    }
    return { ok: true, url: resolved.toString(), origin };
  } catch {
    return { ok: false, status: 400, detail: 'Invalid API proxy path' };
  }
}

export function extractConnectionHeaderNames(headers: Headers): Set<string> {
  const extra = new Set<string>();
  const raw = headers.get('connection');
  if (!raw) return extra;
  for (const token of raw.split(',')) {
    const cleaned = token.trim().toLowerCase();
    if (cleaned) extra.add(cleaned);
  }
  return extra;
}

export function isNullBodyStatus(status: number, method: string): boolean {
  return status === 204 || status === 205 || status === 304 || method.toUpperCase() === 'HEAD';
}

export function rewriteRedirectLocation(location: string, backendOrigin: string): string | null {
  try {
    const parsed = new URL(location, backendOrigin);
    if (parsed.origin === backendOrigin) {
      return `${parsed.pathname}${parsed.search}${parsed.hash}`;
    }
  } catch {
    return null;
  }
  return null;
}

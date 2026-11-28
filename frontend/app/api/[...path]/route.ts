import { NextResponse, type NextRequest } from 'next/server';
import {
  buildUpstreamTargetUrl,
  extractConnectionHeaderNames,
  HOP_BY_HOP_HEADERS,
  isNullBodyStatus,
  rewriteRedirectLocation,
} from '@/lib/proxy';

export const dynamic = 'force-dynamic';

async function proxyRequest(req: NextRequest): Promise<NextResponse> {
  const target = buildUpstreamTargetUrl(
    process.env.BACKEND_INTERNAL_URL,
    req.nextUrl.pathname,
    req.nextUrl.search
  );
  if (!target.ok) {
    return NextResponse.json({ detail: target.detail }, { status: target.status });
  }

  const reqConnHeaders = extractConnectionHeaderNames(req.headers);
  const forwardHeaders = new Headers();
  req.headers.forEach((value, key) => {
    const lower = key.toLowerCase();
    if (!HOP_BY_HOP_HEADERS.has(lower) && !reqConnHeaders.has(lower)) {
      forwardHeaders.set(key, value);
    }
  });

  const hasBody = req.method !== 'GET' && req.method !== 'HEAD';
  const body = hasBody ? await req.arrayBuffer() : undefined;

  let upstream: Response;
  try {
    upstream = await fetch(target.url, {
      method: req.method,
      headers: forwardHeaders,
      body: body && body.byteLength > 0 ? body : undefined,
      redirect: 'manual',
    });
  } catch {
    return NextResponse.json(
      { detail: 'Upstream backend service unavailable' },
      { status: 502 }
    );
  }

  const resConnHeaders = extractConnectionHeaderNames(upstream.headers);
  const resHeaders = new Headers();
  upstream.headers.forEach((value, key) => {
    const lower = key.toLowerCase();
    if (
      HOP_BY_HOP_HEADERS.has(lower) ||
      resConnHeaders.has(lower) ||
      lower === 'content-encoding' ||
      lower === 'set-cookie'
    ) {
      return;
    }
    if (lower === 'location') {
      const sanitizedLocation = rewriteRedirectLocation(value, target.origin);
      if (sanitizedLocation) {
        resHeaders.set(key, sanitizedLocation);
      }
      return;
    }
    resHeaders.set(key, value);
  });

  const getSetCookie = (upstream.headers as Headers & { getSetCookie?: () => string[] }).getSetCookie;
  if (typeof getSetCookie === 'function') {
    for (const cookie of getSetCookie.call(upstream.headers)) {
      resHeaders.append('set-cookie', cookie);
    }
  } else {
    const rawCookie = upstream.headers.get('set-cookie');
    if (rawCookie) {
      resHeaders.append('set-cookie', rawCookie);
    }
  }

  const nullBody = isNullBodyStatus(upstream.status, req.method);
  const resBody = nullBody ? null : await upstream.arrayBuffer();
  return new NextResponse(resBody, {
    status: upstream.status,
    statusText: upstream.statusText,
    headers: resHeaders,
  });
}

export async function GET(req: NextRequest): Promise<NextResponse> {
  return proxyRequest(req);
}

export async function POST(req: NextRequest): Promise<NextResponse> {
  return proxyRequest(req);
}

export async function PUT(req: NextRequest): Promise<NextResponse> {
  return proxyRequest(req);
}

export async function PATCH(req: NextRequest): Promise<NextResponse> {
  return proxyRequest(req);
}

export async function DELETE(req: NextRequest): Promise<NextResponse> {
  return proxyRequest(req);
}

export async function OPTIONS(req: NextRequest): Promise<NextResponse> {
  return proxyRequest(req);
}

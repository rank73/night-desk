"""Same-origin reverse proxy so the sniper UI can run inside a Night Desk iframe."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator

import httpx
from fastapi import FastAPI, Request, Response
from fastapi.responses import StreamingResponse

PREFIX = "/snipe-ui"
_HOP = frozenset(
    {
        "connection",
        "keep-alive",
        "proxy-authenticate",
        "proxy-authorization",
        "te",
        "trailers",
        "transfer-encoding",
        "upgrade",
        "host",
        "content-length",
    }
)


def sniper_base() -> str:
    return os.getenv("SNIPER_URL", "http://127.0.0.1:8765").rstrip("/")


def sniper_httpx_kwargs() -> dict:
    # Local sniper uses a self-signed loopback cert when SNIPER_TLS=1.
    return {"verify": False} if sniper_base().startswith("https://") else {}


def _rewrite(body: str) -> str:
    repl = [
        ('"/api/', f'"{PREFIX}/api/'),
        ("'/api/", f"'{PREFIX}/api/"),
        ("`/api/", f"`{PREFIX}/api/"),
        ('"/static/', f'"{PREFIX}/static/'),
        ("'/static/", f"'{PREFIX}/static/"),
        ('href="/static/', f'href="{PREFIX}/static/'),
        ('src="/static/', f'src="{PREFIX}/static/'),
        ('href="/oauth/', f'href="{PREFIX}/oauth/'),
        ('"/oauth/', f'"{PREFIX}/oauth/'),
        ('href="/settings"', f'href="{PREFIX}/settings"'),
        ("href='/settings'", f"href='{PREFIX}/settings'"),
        ('href="/"', f'href="{PREFIX}/"'),
        ("href='/'", f"href='{PREFIX}/'"),
        ('EventSource("/api/', f'EventSource("{PREFIX}/api/'),
        ("EventSource('/api/", f"EventSource('{PREFIX}/api/"),
    ]
    for old, new in repl:
        body = body.replace(old, new)
    return body


def _forward_headers(request: Request) -> dict[str, str]:
    headers = {
        key: value
        for key, value in request.headers.items()
        if key.lower() not in _HOP
    }
    base = sniper_base()
    headers.pop("origin", None)
    headers.pop("referer", None)
    headers["Origin"] = base
    headers["Referer"] = base + "/"
    return headers


def _out_headers(response: httpx.Response) -> dict[str, str]:
    skip = _HOP | {"content-encoding", "content-security-policy", "x-frame-options"}
    return {
        key: value
        for key, value in response.headers.items()
        if key.lower() not in skip
    }


def mount_sniper_proxy(app: FastAPI) -> None:
    @app.api_route(PREFIX, methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
    @app.api_route(PREFIX + "/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
    async def snipe_ui(request: Request, path: str = "") -> Response:
        target = sniper_base() + "/" + path.lstrip("/")
        if request.url.query:
            target = f"{target}?{request.url.query}"
        headers = _forward_headers(request)
        accept = request.headers.get("accept", "")
        if path.endswith("stream") or "text/event-stream" in accept:
            return _sse(request.method, target, headers)
        payload = await request.body()
        try:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(20.0, read=30.0), **sniper_httpx_kwargs()
            ) as client:
                response = await client.request(
                    request.method,
                    target,
                    headers=headers,
                    content=payload or None,
                    follow_redirects=False,
                )
        except httpx.HTTPError as exc:
            return Response(
                f"Sniper is not reachable at {sniper_base()} ({exc})",
                status_code=502,
                media_type="text/plain",
            )
        media = response.headers.get("content-type", "")
        out: bytes | str = response.content
        if "text/html" in media or "javascript" in media or path.endswith(".js"):
            out = _rewrite(response.text)
        return Response(
            content=out,
            status_code=response.status_code,
            headers=_out_headers(response),
            media_type=media.split(";")[0] if media else None,
        )


def _sse(method: str, target: str, headers: dict[str, str]) -> StreamingResponse:
    async def chunks() -> AsyncIterator[bytes]:
        try:
            async with httpx.AsyncClient(timeout=None, **sniper_httpx_kwargs()) as client:
                async with client.stream(method, target, headers=headers) as response:
                    async for chunk in response.aiter_bytes():
                        yield chunk
        except httpx.HTTPError:
            return

    return StreamingResponse(chunks(), media_type="text/event-stream")

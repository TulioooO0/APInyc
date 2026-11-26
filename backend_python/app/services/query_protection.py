import hmac
import math
import time
from collections import deque
from functools import lru_cache
from ipaddress import IPv6Address, ip_address, ip_network
from threading import Lock
from urllib.parse import urlsplit

from anyio import fail_after
from starlette.datastructures import Headers
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.config import settings


def is_query_request(scope: Scope) -> bool:
    if scope["type"] != "http" or scope["method"] != "POST":
        return False
    path = scope["path"]
    root_path = scope.get("root_path", "").rstrip("/")
    if root_path and path.startswith(root_path + "/"):
        path = path[len(root_path):]
    return path.rstrip("/") == "/api/query"


def same_origin(request: Request) -> bool:
    configured = settings.APP_PUBLIC_ORIGIN or settings.RENDER_EXTERNAL_URL
    origins = request.headers.getlist("origin")
    if len(origins) != 1 or (settings.is_production and not configured):
        return False
    expected = (configured or str(request.base_url)).rstrip("/")
    try:
        parsed = urlsplit(expected)
        schemes = {"https"} if settings.is_production else {"http", "https"}
        return (parsed.scheme in schemes and parsed.hostname is not None
                and not (parsed.username or parsed.password or parsed.path or parsed.query or parsed.fragment)
                and origins[0] == expected)
    except ValueError:
        return False


@lru_cache(maxsize=1)
def _trusted_proxies(value: str):
    return tuple(ip_network(item.strip()) for item in value.split(",")) if value.strip() else ()


def _address(value: str):
    if "%" in value:  # No aceptar identificadores de zona IPv6.
        raise ValueError
    ip = ip_address(value)
    return (ip.ipv4_mapped or ip) if isinstance(ip, IPv6Address) else ip


def public_client_bucket(scope: Scope, headers: Headers) -> str:
    """Usar XFF solo si el peer real es un proxy de confianza, de derecha a izquierda."""
    try:
        peer = _address(scope["client"][0])
    except (KeyError, TypeError, ValueError):
        return "unverified"
    networks = _trusted_proxies(settings.API_TRUSTED_PROXY_CIDRS)

    def trusted(ip):
        return any(ip in network for network in networks)

    if trusted(peer):
        chain = ",".join(headers.getlist("x-forwarded-for"))
        if not chain or len(chain) > 1024 or chain.count(",") >= 16:
            return "unverified"
        for element in reversed(chain.split(",")):
            try:
                candidate = _address(element.strip())
            except ValueError:
                return "unverified"
            if not trusted(candidate):
                peer = candidate
                break
        else:
            return "unverified"
    elif settings.RENDER_EXTERNAL_URL:
        # Sin una cadena verificada, compartir cuota en lugar de aceptar IPs del cliente.
        return "unverified"
    return str(ip_network((peer, 64), strict=False)) if isinstance(peer, IPv6Address) else str(peer)


class QueryGate:
    """Límites globales y por visitante, en un solo proceso."""

    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._lock = Lock()
        self._minute: deque[float] = deque()
        self._day: deque[float] = deque()
        self._public_day: deque[tuple[float, str]] = deque()
        self._active = 0

    def acquire(self, public_bucket: str | None = None) -> tuple[str, int] | None:
        with self._lock:
            now = self._clock()
            retry_after = 0
            for queue, seconds, limit in (
                (self._minute, 60, settings.API_QUERY_REQUESTS_PER_MINUTE),
                (self._day, 86400, settings.API_QUERY_REQUESTS_PER_DAY),
            ):
                while queue and queue[0] <= now - seconds:
                    queue.popleft()
                if len(queue) >= limit:
                    retry_after = max(retry_after, math.ceil(queue[len(queue) - limit] + seconds - now))
            if retry_after:
                return "Se alcanzó la cuota de consultas.", retry_after
            if public_bucket is not None:
                while self._public_day and self._public_day[0][0] <= now - 86400:
                    self._public_day.popleft()
                visits = [at for at, bucket in self._public_day if bucket == public_bucket]
                # El presupuesto compartido no puede exceder la cuota global cuando no hay IP fiable.
                per_minute = (settings.API_QUERY_REQUESTS_PER_MINUTE if public_bucket == "unverified"
                              else settings.API_PUBLIC_REQUESTS_PER_IP_PER_MINUTE)
                per_day = (settings.API_QUERY_REQUESTS_PER_DAY if public_bucket == "unverified"
                           else settings.API_PUBLIC_REQUESTS_PER_IP_PER_DAY)
                for times, seconds, limit in (
                    ([at for at in visits if at > now - 60], 60, per_minute),
                    (visits, 86400, per_day),
                ):
                    if len(times) >= limit:
                        retry_after = max(retry_after, math.ceil(times[-limit] + seconds - now))
                if retry_after:
                    return "Se alcanzó la cuota de consultas de este visitante.", retry_after
            if self._active >= settings.API_QUERY_MAX_CONCURRENT:
                return "Hay demasiadas consultas en curso.", 1
            if public_bucket is not None:
                self._public_day.append((now, public_bucket))
            self._minute.append(now)
            self._day.append(now)
            self._active += 1
            return None

    def release(self) -> None:
        with self._lock:
            self._active -= 1


class QueryProtectionMiddleware:
    """Comprueba credencial, cuota y tamaño antes de entregar el JSON a FastAPI."""

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if not is_query_request(scope):
            await self.app(scope, receive, send)
            return

        async def reject(status: int, detail: str, headers=None):
            response = JSONResponse({"detail": detail}, status_code=status, headers=headers)
            await response(scope, receive, send)

        secret = settings.API_QUERY_KEY
        headers = Headers(scope=scope)
        keys = headers.getlist("x-api-key")
        public_bucket = None
        if keys:
            if not secret:
                await reject(503, "El acceso por clave de API no está disponible.")
                return
            if len(keys) != 1 or not hmac.compare_digest(
                keys[0].encode("latin-1"), secret.get_secret_value().encode("ascii")
            ):
                await reject(401, "Clave de acceso inválida.", {"WWW-Authenticate": "ApiKey"})
                return
        else:
            request = Request(scope)
            if not headers.getlist("origin"):
                await reject(401, "Proporciona una clave de API.", {"WWW-Authenticate": "ApiKey"})
                return
            if not same_origin(request):
                await reject(403, "Origen de solicitud no permitido.")
                return
            if headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
                await reject(415, "Se requiere un cuerpo JSON.")
                return
            public_bucket = public_client_bucket(scope, headers)
            request.state.public_query = True

        limit = settings.API_QUERY_MAX_BODY_BYTES
        lengths = headers.getlist("content-length")
        if lengths:
            if len(lengths) != 1 or not lengths[0].isascii() or not lengths[0].isdigit():
                await reject(400, "Tamaño de solicitud inválido.")
                return
            length = lengths[0].lstrip("0") or "0"
            if len(length) > len(str(limit)) or int(length) > limit:
                await reject(413, "La solicitud supera el tamaño permitido.")
                return

        gate: QueryGate = scope["app"].state.query_gate
        rejected = gate.acquire(public_bucket)
        if rejected:
            detail, seconds = rejected
            await reject(429, detail, {"Retry-After": str(seconds)})
            return

        try:
            body = bytearray()
            oversized = False
            try:
                with fail_after(10):
                    while True:
                        message = await receive()
                        if message["type"] == "http.disconnect":
                            return
                        chunk = message.get("body", b"")
                        if len(body) + len(chunk) > limit:
                            oversized = True
                            break
                        body.extend(chunk)
                        if not message.get("more_body", False):
                            break
            except TimeoutError:
                await reject(408, "Se agotó el tiempo para recibir la solicitud.")
                return

            if oversized:
                await reject(413, "La solicitud supera el tamaño permitido.")
                return

            delivered = False

            async def receive_body() -> Message:
                nonlocal delivered
                if delivered:
                    return await receive()
                delivered = True
                return {"type": "http.request", "body": bytes(body), "more_body": False}

            await self.app(scope, receive_body, send)
        finally:
            gate.release()

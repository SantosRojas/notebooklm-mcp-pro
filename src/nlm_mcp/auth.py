"""Autenticación Bearer estática y protección DNS rebinding para `streamable-http`.

El token es un secreto compartido (mín. 16 caracteres) que el cliente envía como
`Authorization: Bearer <token>`; la comparación es en tiempo constante. El módulo no
implementa OAuth: `AuthSettings` exige `issuer_url` y `resource_server_url`, así que se usan
las del propio servidor y el SDK publica metadata OAuth derivada de ellas. El flujo OAuth no
funciona (no hay `/authorize` ni `/token`): es autenticación máquina a máquina. El detalle para
quien opera el servidor está en el README ("Servirlo por HTTP").
"""

from __future__ import annotations

import hmac
import ipaddress
from dataclasses import dataclass, field

from mcp.server.auth.provider import AccessToken, TokenVerifier
from mcp.server.auth.settings import AuthSettings
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import AnyHttpUrl

from .config import Settings


def _format_host(host: str) -> str:
    """Devuelve un literal IPv6 entre corchetes para su uso en URLs y cabeceras Host."""
    bare_host = host[1:-1] if host.startswith("[") and host.endswith("]") else host
    try:
        address = ipaddress.ip_address(bare_host)
    except ValueError:
        return host
    return f"[{bare_host}]" if address.version == 6 else bare_host


@dataclass(frozen=True, slots=True)
class StaticTokenVerifier(TokenVerifier):
    """Verificador de token estático (Bearer token compartido).

    Implementa el Protocol `TokenVerifier` del SDK MCP. La comparación del token se hace en
    **tiempo constante** con `hmac.compare_digest` para evitar ataques de temporización.

    Args:
        token: Token secreto compartido (mínimo 16 caracteres, validado en Settings).
        resource: RFC 8707 resource indicator. Lo establece `build_auth`; debe coincidir con
            `AuthSettings.resource_server_url` cuando `validate_token_resource` está activo.
    """

    token: str = field(repr=False)
    resource: AnyHttpUrl | None = None

    async def verify_token(self, token: str) -> AccessToken | None:
        """Verifica un token Bearer.

        Args:
            token: Token presentado en el header Authorization: Bearer <token>.

        Returns:
            AccessToken si el token coincide, None en caso contrario (el SDK
            responderá 401 Unauthorized).
        """
        if not token:
            return None
        # Comparación en tiempo constante. Se comparan bytes: hmac.compare_digest lanza
        # TypeError con cadenas no-ASCII, y un token con acentos o emoji es válido.
        if not hmac.compare_digest(token.encode("utf-8"), self.token.encode("utf-8")):
            return None

        # Token válido: construimos AccessToken con los campos que el SDK espera.
        # - token: el token original
        # - client_id: identificador genérico para tokens estáticos
        # - scopes: scope(s) concedidos; el SDK verifica required_scopes
        # - expires_at: None = sin expiración (token estático no expira)
        # - resource: RFC 8707 resource indicator; debe coincidir con
        #   AuthSettings.resource_server_url cuando validate_token_resource=True
        # - subject: None (no hay usuario final en token estático)
        resource_str = str(self.resource) if self.resource is not None else None
        return AccessToken(
            token=self.token,
            client_id="static",
            scopes=["notebooklm"],
            expires_at=None,
            resource=resource_str,
            subject=None,
        )


def build_auth(
    settings: Settings,
    host: str,
    port: int,
) -> tuple[StaticTokenVerifier, AuthSettings] | None:
    """Construye el par (TokenVerifier, AuthSettings) para MCPServer.

    Args:
        settings: Configuración de la aplicación (incluye auth_token).
        host: Host en el que el servidor va a escuchar (p. ej. "127.0.0.1", "0.0.0.0").
        port: Puerto en el que el servidor va a escuchar.

    Returns:
        Tupla (verifier, auth_settings) si hay token configurado, None en caso
        contrario (el servidor arrancará SIN autenticación).

    Nota:
        El `host` efectivo para las URLs OAuth: si es "0.0.0.0" o "::",
        usamos "localhost" porque 0.0.0.0 no es una URL navegable. El puerto
        siempre es el configurado.
    """
    if not settings.auth_token:
        return None

    # Determinar la URL base pública del servidor para OAuth metadata.
    # 0.0.0.0 / :: no son URLs válidas; usamos localhost.
    effective_host = host
    if host in ("0.0.0.0", "::", "[::]"):
        effective_host = "localhost"

    base_url = f"http://{_format_host(effective_host)}:{port}/"
    issuer_url = AnyHttpUrl(base_url)
    resource_server_url = AnyHttpUrl(base_url)

    verifier = StaticTokenVerifier(settings.auth_token, resource=resource_server_url)

    auth_settings = AuthSettings(
        issuer_url=issuer_url,
        resource_server_url=resource_server_url,
        required_scopes=["notebooklm"],
        # validate_token_resource=True hace que BearerAuthBackend verifique
        # que AccessToken.resource == resource_server_url.
        validate_token_resource=True,
        service_documentation_url=None,
        client_registration_options=None,
        revocation_options=None,
        identity_assertion_enabled=False,
    )

    return verifier, auth_settings


def build_transport_security(
    settings: Settings,
    host: str,
    port: int,
) -> TransportSecuritySettings:
    """Construye TransportSecuritySettings con valores por defecto seguros.

    Protection DNS rebinding: el SDK comprueba la cabecera ``Host`` (421 si no
    cuadra) y la ``Origin`` (403). Las listas por defecto cubren loopback con
    cualquier puerto. Si el servidor escucha en una IP concreta se añade ese host.
    Si escucha en una direccion wildcard (0.0.0.0 / ::) el host externo es
    desconocido: el usuario debe declarar los nombres validos con
    ``NLM_MCP_ALLOWED_HOSTS`` (separados por ``os.pathsep``), si no las peticiones
    remotas se rechazan con 421.

    Args:
        settings: Configuración (puede contener allowed_hosts/origins personalizados).
        host: Host de escucha del servidor.
        port: Puerto de escucha.

    Returns:
        TransportSecuritySettings listo para pasar a `server.run(..., transport_security=...)`.
    """
    # Valores por defecto: loopback con wildcard de puerto
    allowed_hosts = ["127.0.0.1:*", "localhost:*", "[::1]:*"]
    allowed_origins = ["http://127.0.0.1:*", "http://localhost:*", "http://[::1]:*"]

    # Host concreto (IP o nombre): se añade con wildcard de puerto.
    # En 0.0.0.0 / :: el host externo es desconocido: solo vale lo que configure el usuario.
    if host not in ("0.0.0.0", "::", "[::]", "127.0.0.1", "localhost", "::1", "[::1]"):
        formatted_host = _format_host(host)
        allowed_hosts.append(f"{formatted_host}:*")
        allowed_origins.append(f"http://{formatted_host}:*")
        # También https: habitual detrás de un proxy que termina TLS.
        allowed_origins.append(f"https://{formatted_host}:*")

    # Sobreescritura por configuración (añaditiva: se suman a los defaults)
    if settings.allowed_hosts:
        allowed_hosts.extend(settings.allowed_hosts)
    if settings.allowed_origins:
        allowed_origins.extend(settings.allowed_origins)

    # Deduplicar conservando orden
    seen_hosts = set()
    unique_hosts = []
    for h in allowed_hosts:
        if h not in seen_hosts:
            seen_hosts.add(h)
            unique_hosts.append(h)

    seen_origins = set()
    unique_origins = []
    for o in allowed_origins:
        if o not in seen_origins:
            seen_origins.add(o)
            unique_origins.append(o)

    return TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=unique_hosts,
        allowed_origins=unique_origins,
    )

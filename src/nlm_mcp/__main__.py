"""Punto de entrada: `notebooklm-mcp-pro` o `python -m nlm_mcp`."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import sys

from . import __version__
from .auth import build_auth, build_transport_security
from .config import Settings, load_dotenv
from .server import build_server

_LOOPBACK = {"127.0.0.1", "localhost", "::1"}


async def _check(settings: Settings) -> int:
    from mcp import Client

    server = build_server(settings)
    async with Client(server) as client:
        result = await client.call_tool("health_check", {})
    data = result.structured_content
    if data is None:  # cliente antiguo: el resultado llega como bloque de texto
        texto = next((getattr(c, "text", "") for c in result.content if getattr(c, "text", None)), "{}")
        data = json.loads(texto)
    print(json.dumps(data, ensure_ascii=False, indent=2))
    return 0 if data.get("auth") == "ok" else 1


class _JsonLogFormatter(logging.Formatter):
    """Formato JSON en stderr: una línea por evento, pensado para grepear por ref/level."""

    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(entry, ensure_ascii=False)


def _setup_logging(settings: Settings) -> None:
    if settings.log_json:
        handler = logging.StreamHandler(sys.stderr)
        handler.setFormatter(_JsonLogFormatter())
        logging.basicConfig(level=settings.log_level, handlers=[handler], force=True)
        return
    # stdout está reservado al protocolo MCP en stdio: todo el log va a stderr.
    logging.basicConfig(
        stream=sys.stderr, level=settings.log_level, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="notebooklm-mcp-pro", description="Servidor MCP para NotebookLM.")
    parser.add_argument("--transport", choices=["stdio", "streamable-http"], default="stdio")
    parser.add_argument(
        "--host", default="127.0.0.1", help="Solo con streamable-http (por defecto, loopback)."
    )
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument(
        "--allow-remote",
        action="store_true",
        help="Permite enlazar fuera de loopback. Requiere autenticación (NLM_MCP_AUTH_TOKEN) "
        "o --insecure-no-auth explícito.",
    )
    parser.add_argument(
        "--auth-token-env",
        default="NLM_MCP_AUTH_TOKEN",
        help="Nombre de la variable de entorno de la que leer el token Bearer estático "
        "(por defecto: NLM_MCP_AUTH_TOKEN).",
    )
    parser.add_argument(
        "--insecure-no-auth",
        action="store_true",
        help="Permite arrancar streamable-http SIN autenticación (SOLO para desarrollo/testing). "
        "Imprime aviso en stderr. NO usar en producción.",
    )
    parser.add_argument("--env-file", default=None, help="Ruta a un .env (por defecto ./.env si existe).")
    parser.add_argument("--check", action="store_true", help="Verifica configuración y sesión, y termina.")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    args = parser.parse_args(argv)

    load_dotenv(args.env_file)
    # El token puede venir de otra variable: se copia al nombre canónico sobre una copia
    # del entorno (no se muta os.environ) antes de construir la configuración.
    env = dict(os.environ)
    if args.auth_token_env != "NLM_MCP_AUTH_TOKEN":
        custom_token = env.get(args.auth_token_env)
        if custom_token is not None:
            env["NLM_MCP_AUTH_TOKEN"] = custom_token
    try:
        settings = Settings.from_env(env)
    except ValueError as exc:
        print(f"Configuración inválida: {exc}", file=sys.stderr)
        return 2

    _setup_logging(settings)

    if args.check:
        return asyncio.run(_check(settings))

    # Comprobación existente: host no-loopback requiere --allow-remote
    if args.host not in _LOOPBACK and not args.allow_remote:
        print(
            f"Rechazado: --host {args.host} no es loopback. Usa --allow-remote bajo tu responsabilidad.",
            file=sys.stderr,
        )
        return 2

    # Determinar si el servidor va a escuchar en una interfaz no-loopback
    # (esto implica que --allow-remote se dio, porque sino habríamos retornado arriba)
    is_remote = args.host not in _LOOPBACK

    # Validación de autenticación para transporte HTTP en interfaz no-loopback
    if args.transport == "streamable-http" and is_remote:
        has_token = bool(settings.auth_token)
        if not has_token and not args.insecure_no_auth:
            print(
                "Error: transporte streamable-http en host remoto requiere autenticación.\n"
                "  Opciones:\n"
                "  1. Define NLM_MCP_AUTH_TOKEN (o usa --auth-token-env VAR) con un token de >=16 caracteres.\n"
                "  2. Usa --insecure-no-auth para arrancar SIN autenticación (solo desarrollo, imprime warning).",
                file=sys.stderr,
            )
            return 2
        if not has_token and args.insecure_no_auth:
            logging.getLogger("nlm_mcp").warning(
                "INSECURITY WARNING: Servidor HTTP expuesto en %s:%s SIN autenticación "
                "(--insecure-no-auth). NO usar en producción.",
                args.host,
                args.port,
            )
        elif has_token:
            logging.getLogger("nlm_mcp").info(
                "Autenticación Bearer habilitada para streamable-http en %s:%s",
                args.host,
                args.port,
            )

    if args.transport == "stdio":
        # Transporte local por tubería: la autenticación no aplica (y no se construye).
        build_server(settings).run("stdio")
        return 0

    transport_security = build_transport_security(settings, host=args.host, port=args.port)
    auth_pair = build_auth(settings, host=args.host, port=args.port)
    token_verifier, auth_settings = auth_pair if auth_pair else (None, None)

    if is_remote and args.host in ("0.0.0.0", "::", "[::]") and not settings.allowed_hosts:
        # Con escucha wildcard no se puede saber el Host que usarán los clientes:
        # la protección DNS rebinding rechazará las peticiones (421) salvo que se declaren.
        print(
            f"Aviso: el servidor escucha en {args.host} y solo acepta peticiones de loopback.\n"
            "  Define NLM_MCP_ALLOWED_HOSTS con los nombres que usarán los clientes\n"
            "  (separados por ';' en Windows, ':' en Unix), p. ej. NLM_MCP_ALLOWED_HOSTS=miproxy.local:*",
            file=sys.stderr,
        )

    server = build_server(settings, token_verifier=token_verifier, auth=auth_settings)
    server.run("streamable-http", host=args.host, port=args.port, transport_security=transport_security)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

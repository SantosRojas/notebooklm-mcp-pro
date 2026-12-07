"""Configuración por variables de entorno, validada y de solo lectura (frozen)."""

from __future__ import annotations

import os
from collections.abc import Mapping, MutableMapping
from dataclasses import dataclass, field
from pathlib import Path

MODES = ("readonly", "readwrite")
_TRUE = {"1", "true", "yes", "on", "si", "sí"}
_FALSE = {"0", "false", "no", "off", "n"}


def _get(env: Mapping[str, str], name: str) -> str | None:
    value = env.get(name)
    if value is None:
        return None
    value = value.strip()
    return value or None


def _bool(env: Mapping[str, str], name: str, default: bool = False) -> bool:
    value = _get(env, name)
    if value is None:
        return default
    lowered = value.lower()
    if lowered in _TRUE:
        return True
    if lowered in _FALSE:
        return False
    raise ValueError(f"{name} debe ser booleano (1/0, true/false, yes/no, on/off), recibido: {value!r}")


def _float(env: Mapping[str, str], name: str, default: float, minimum: float = 0.0) -> float:
    value = _get(env, name)
    if value is None:
        return default
    try:
        parsed = float(value)
    except ValueError as exc:
        raise ValueError(f"{name} debe ser un número, recibido: {value!r}") from exc
    if parsed < minimum:
        raise ValueError(f"{name} debe ser >= {minimum}, recibido: {parsed}")
    return parsed


def _int(env: Mapping[str, str], name: str, default: int, minimum: int = 1) -> int:
    value = _get(env, name)
    if value is None:
        return default
    try:
        parsed = int(value)
    except ValueError as exc:
        raise ValueError(f"{name} debe ser un entero, recibido: {value!r}") from exc
    if parsed < minimum:
        raise ValueError(f"{name} debe ser >= {minimum}, recibido: {parsed}")
    return parsed


def _parse_list_env(env: Mapping[str, str], name: str) -> tuple[str, ...]:
    """Parsea una variable de entorno como lista separada por ';'.

    No se usa ``os.pathsep``: en Unix es ':' y tanto los hosts (``host:puerto``) como las
    URLs de origen (``https://...``) contienen ':'."""
    value = _get(env, name)
    if not value:
        return ()
    return tuple(part.strip() for part in value.split(";") if part.strip())


def _default_cache_dir() -> Path:
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    else:
        base = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return Path(base) / "notebooklm-mcp-pro"


@dataclass(frozen=True)
class Settings:
    mode: str
    allow_destructive: bool
    storage_path: str | None
    profile: str | None
    workspace: Path
    allowed_dirs: tuple[Path, ...]
    allow_outside_workspace: bool
    expose_paths: bool
    export_root: Path
    cache_dir: Path
    cache_ttl: int
    max_chars: int
    max_concurrency: int
    timeout: float
    audit_log: Path
    audit_max_bytes: int
    log_level: str
    log_json: bool
    retries: int
    default_language: str
    strip_images: bool
    # Autenticación Bearer estática para streamable-http
    auth_token: str | None = field(default=None, repr=False)
    allowed_hosts: tuple[str, ...] = field(default_factory=tuple)
    allowed_origins: tuple[str, ...] = field(default_factory=tuple)

    @property
    def writable(self) -> bool:
        return self.mode == "readwrite"

    @property
    def destructive_enabled(self) -> bool:
        # Lo destructivo exige explícitamente modo escritura: nunca se activa solo.
        return self.writable and self.allow_destructive

    @property
    def path_roots(self) -> tuple[Path, ...]:
        """Raíces donde el agente puede leer/escribir sin habilitar el escape global.

        El workspace es siempre la raíz principal; ``NLM_ALLOWED_DIRS`` añade raíces
        extra (por ejemplo, un monorepo). ``dict.fromkeys`` deduplica conservando el orden.
        """
        return tuple(dict.fromkeys((self.workspace, *self.allowed_dirs)))

    @property
    def export_roots(self) -> tuple[Path, ...]:
        """Raíces válidas para exportar: las de trabajo más ``NLM_EXPORT_ROOT``."""
        return tuple(dict.fromkeys((*self.path_roots, self.export_root)))

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Settings:
        env = os.environ if env is None else env

        mode = (_get(env, "NLM_MCP_MODE") or "readonly").lower()
        if mode not in MODES:
            raise ValueError(f"NLM_MCP_MODE debe ser uno de {MODES}, recibido: {mode!r}")

        workspace = Path(_get(env, "NLM_WORKSPACE") or Path.cwd()).expanduser()
        if not workspace.is_dir():
            raise ValueError(f"NLM_WORKSPACE no es una carpeta existente: {workspace}")
        workspace = workspace.resolve()

        # NLM_ALLOWED_DIRS es el nombre nuevo; NLM_UPLOAD_DIRS se mantiene como alias
        # para no romper configuraciones existentes. Ninguno es obligatorio: por defecto
        # el workspace entero ya está permitido.
        raw_dirs = _get(env, "NLM_ALLOWED_DIRS") or _get(env, "NLM_UPLOAD_DIRS") or ""
        allowed_dirs = tuple(Path(p).expanduser().resolve() for p in raw_dirs.split(os.pathsep) if p.strip())
        for extra in allowed_dirs:
            if not extra.is_dir():
                raise ValueError(f"NLM_ALLOWED_DIRS contiene una ruta que no es carpeta: {extra}")

        raw_export = _get(env, "NLM_EXPORT_ROOT")
        export_root = Path(raw_export).expanduser() if raw_export else workspace / ".notebooklm" / "exports"
        if not export_root.is_absolute():
            export_root = workspace / export_root
        export_root = export_root.resolve()
        if export_root == workspace or export_root in workspace.parents:
            raise ValueError("NLM_EXPORT_ROOT no puede ser el workspace ni un directorio padre")

        cache_dir = Path(_get(env, "NLM_CACHE_DIR") or _default_cache_dir()).expanduser()

        audit = Path(_get(env, "NLM_AUDIT_LOG") or cache_dir / "audit.jsonl").expanduser()

        log_level = (_get(env, "NLM_LOG_LEVEL") or "INFO").upper()
        if log_level not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
            raise ValueError(f"NLM_LOG_LEVEL inválido: {log_level!r}")

        # Autenticación Bearer estática
        # Se lee sin strip para poder distinguir "token con espacios" de "token limpio".
        raw_auth_token = env.get("NLM_MCP_AUTH_TOKEN")
        if raw_auth_token is not None:
            # Primero los caracteres de control: un salto de línea es también "espacio"
            # y el mensaje de espacios no explicaría lo que pasa.
            if any(ord(char) < 0x20 or ord(char) == 0x7F for char in raw_auth_token):
                raise ValueError("NLM_MCP_AUTH_TOKEN no debe contener caracteres de control")
            if raw_auth_token != raw_auth_token.strip():
                raise ValueError("NLM_MCP_AUTH_TOKEN no debe tener espacios al inicio o final")
            if len(raw_auth_token) < 16:
                raise ValueError("NLM_MCP_AUTH_TOKEN debe tener al menos 16 caracteres")
            auth_token = raw_auth_token
        else:
            auth_token = None

        allowed_hosts = _parse_list_env(env, "NLM_MCP_ALLOWED_HOSTS")
        allowed_origins = _parse_list_env(env, "NLM_MCP_ALLOWED_ORIGINS")

        return cls(
            mode=mode,
            allow_destructive=_bool(env, "NLM_MCP_ALLOW_DESTRUCTIVE"),
            storage_path=_get(env, "NLM_STORAGE_PATH"),
            profile=_get(env, "NLM_PROFILE"),
            workspace=workspace,
            allowed_dirs=allowed_dirs,
            allow_outside_workspace=_bool(env, "NLM_MCP_ALLOW_OUTSIDE_WORKSPACE"),
            expose_paths=_bool(env, "NLM_MCP_EXPOSE_PATHS"),
            export_root=export_root,
            cache_dir=cache_dir,
            cache_ttl=_int(env, "NLM_CACHE_TTL_SECONDS", 3600, minimum=0),
            max_chars=_int(env, "NLM_MAX_CHARS", 20000, minimum=1000),
            max_concurrency=_int(env, "NLM_MAX_CONCURRENCY", 4),
            timeout=_float(env, "NLM_TIMEOUT_SECONDS", 60.0, minimum=0.1),
            audit_log=audit,
            audit_max_bytes=_int(env, "NLM_AUDIT_MAX_BYTES", 10 * 1024 * 1024, minimum=65536),
            log_level=log_level,
            log_json=_bool(env, "NLM_LOG_JSON"),
            retries=min(_int(env, "NLM_RETRIES", 2, minimum=0), 5),
            default_language=_get(env, "NLM_DEFAULT_LANGUAGE") or "es",
            strip_images=_bool(env, "NLM_STRIP_IMAGES", default=True),
            auth_token=auth_token,
            allowed_hosts=allowed_hosts,
            allowed_origins=allowed_origins,
        )


def load_dotenv(path: str | Path | None = None, env: dict[str, str] | None = None) -> bool:
    """Cargador mínimo de .env (KEY=VALUE). No sobrescribe variables ya definidas.
    Evita añadir dependencias; solo se usa si el archivo existe."""
    target = Path(path) if path else Path.cwd() / ".env"
    resolver: MutableMapping[str, str] = os.environ if env is None else env
    try:
        lines = target.read_text(encoding="utf-8").splitlines()
    except OSError:
        return False
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip().strip("'\"")
        if key and key not in resolver:
            resolver[key] = value
    return True

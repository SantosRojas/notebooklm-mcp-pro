"""Validación de entradas que terminan en rutas de disco o en llamadas RPC."""

from __future__ import annotations

import re
from collections.abc import Sequence
from pathlib import Path

from .config import Settings

_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
_MAX_QUERY = 2000
_MAX_REGEX = 300
_MAX_PATH = 4096


class UserError(Exception):
    """Error de entrada del usuario/agente: se devuelve tal cual, sin traza."""


def validate_id(value: str, label: str = "id") -> str:
    """Los IDs de NotebookLM son UUID/alfanuméricos. Esto además impide path traversal
    cuando el ID se usa como nombre de carpeta/archivo en la caché."""
    if not isinstance(value, str) or not _ID_RE.match(value):
        raise UserError(f"{label} inválido: solo se permiten letras, números, '-' y '_' (máx. 128).")
    return value


def validate_ids(values: list[str] | None, label: str = "source_id") -> list[str] | None:
    if not values:
        return None
    # Deduplica conservando el orden: repetir un ID no debe descargar dos veces la fuente.
    return list(dict.fromkeys(validate_id(v, label) for v in values))


def validate_conversation_id(value: str, label: str = "conversation_id") -> str:
    """El ID de conversación solo viaja por RPC, nunca a rutas de disco: se valida de forma
    permisiva (texto no vacío, sin caracteres de control) para no rechazar IDs reales
    de NotebookLM cuyo formato exacto es interno y puede cambiar."""
    if not isinstance(value, str) or not value.strip():
        raise UserError(f"{label} no puede estar vacío.")
    value = value.strip()
    if len(value) > 256 or any(ord(c) < 0x20 for c in value):
        raise UserError(f"{label} contiene caracteres inválidos.")
    return value


def validate_text(value: str, label: str, max_len: int = _MAX_QUERY) -> str:
    if not isinstance(value, str):
        raise UserError(f"{label} debe ser texto.")
    value = value.strip()
    if not value:
        raise UserError(f"{label} no puede estar vacío.")
    if len(value) > max_len:
        raise UserError(f"{label} excede {max_len} caracteres.")
    return value


def validate_regex(pattern: str, *, case_sensitive: bool = False) -> re.Pattern[str]:
    pattern = validate_text(pattern, "pattern", _MAX_REGEX)
    flags = re.MULTILINE if case_sensitive else re.IGNORECASE | re.MULTILINE
    try:
        return re.compile(pattern, flags)
    except re.error as exc:
        raise UserError(f"Expresión regular inválida: {exc}") from exc


def clamp(value: int, low: int, high: int) -> int:
    return max(low, min(high, int(value)))


def _is_within(path: Path, roots: Sequence[Path]) -> bool:
    return any(path == root or root in path.parents for root in roots)


def resolve_workspace_path(
    raw: str,
    *,
    workspace: Path,
    roots: Sequence[Path] | None = None,
    allow_outside: bool = False,
    must_exist: bool = True,
) -> Path:
    """Resuelve una ruta relativa al workspace y comprueba que no se escape.

    Por defecto, el workspace es el directorio del proyecto donde se invoca el MCP.
    Las rutas relativas se interpretan desde ahí y las absolutas se aceptan si están
    dentro de alguna de las raíces permitidas. ``NLM_MCP_ALLOW_OUTSIDE_WORKSPACE=1``
    desactiva la comprobación para quien necesite trabajar fuera del proyecto.
    """
    if not isinstance(raw, str) or not raw.strip():
        raise UserError("La ruta no puede estar vacía.")
    if len(raw) > _MAX_PATH:
        raise UserError(f"La ruta excede {_MAX_PATH} caracteres.")
    path = Path(raw).expanduser()
    if not path.is_absolute():
        path = workspace / path
    try:
        path = path.resolve(strict=must_exist)
    except (OSError, RuntimeError) as exc:
        raise UserError("El archivo o la carpeta no existe.") from exc
    allowed = tuple(roots) if roots is not None else (workspace,)
    if not allow_outside and not _is_within(path, allowed):
        raise UserError(
            f"La ruta está fuera del workspace ({workspace}). "
            "Usa una ruta dentro del proyecto o define NLM_MCP_ALLOW_OUTSIDE_WORKSPACE=1."
        )
    return path


def resolve_upload_path(raw: str, settings: Settings) -> Path:
    """Devuelve un archivo existente dentro del workspace (o raíces permitidas)."""
    path = resolve_workspace_path(
        raw,
        workspace=settings.workspace,
        roots=settings.path_roots,
        allow_outside=settings.allow_outside_workspace,
        must_exist=True,
    )
    if not path.is_file():
        raise UserError("La ruta no es un archivo.")
    return path


def resolve_export_dir(raw: str, settings: Settings) -> Path:
    """Devuelve la carpeta destino de una exportación, dentro del workspace."""
    path = resolve_workspace_path(
        raw,
        workspace=settings.workspace,
        roots=settings.export_roots,
        allow_outside=settings.allow_outside_workspace,
        must_exist=False,
    )
    if path.exists() and not path.is_dir():
        raise UserError("`directory` apunta a un archivo, no a una carpeta.")
    return path


# Nombres reservados de Windows: la comparación ignora la extensión ("CON.txt" también es "CON").
_WIN_RESERVED_NAMES = (
    {
        "CON",
        "PRN",
        "AUX",
        "NUL",
    }
    | {f"COM{i}" for i in range(1, 10)}
    | {f"LPT{i}" for i in range(1, 10)}
)


def validate_upload_filename(name: str) -> str:
    """Valida el nombre de un archivo que se va a subir (no una ruta).

    Rechaza lo que rompería al materializar el archivo: vacío, "." y "..", caracteres
    de control, ":" (Alternate Data Streams de NTFS), nombres reservados de Windows
    (CON, PRN, AUX, NUL, COM1-COM9, LPT1-LPT9), terminación en "." o espacio, espacio
    inicial y longitud mayor de 200 caracteres.
    """
    if not isinstance(name, str):
        raise UserError("El nombre del archivo debe ser texto.")
    if not name or not name.strip():
        raise UserError("El nombre del archivo no puede estar vacío.")
    if len(name) > 200:
        raise UserError("El nombre del archivo no puede tener más de 200 caracteres.")
    if name in (".", ".."):
        raise UserError("El nombre del archivo no puede ser '.' ni '..'.")
    if any(ord(char) < 0x20 or ord(char) == 0x7F for char in name):
        raise UserError("El nombre del archivo no puede contener caracteres de control.")
    if ":" in name:
        raise UserError("El nombre del archivo no puede contener ':'.")
    # Reservados de Windows: se mira solo la parte anterior al primer punto ("CON.txt" es "CON").
    if name.split(".")[0].upper() in _WIN_RESERVED_NAMES:
        raise UserError(
            f"'{name}' es un nombre reservado de Windows y no puede usarse como archivo. "
            "Evita CON, PRN, AUX, NUL, COM1-COM9, LPT1-LPT9."
        )
    if name.endswith(".") or name.endswith(" "):
        raise UserError("El nombre del archivo no puede terminar en '.' ni en espacio.")
    if name.startswith(" "):
        raise UserError("El nombre del archivo no puede empezar ni terminar en espacio.")
    return name

"""Constantes, anotaciones MCP y helpers sin estado compartidos por las tools."""

from __future__ import annotations

import json
import logging
import re
import unicodedata
from pathlib import Path
from typing import Annotated, Any

from mcp.types import ToolAnnotations
from pydantic import Field

from .cache import atomic_write, private_mkdir
from .config import Settings
from .state import AppState
from .textdensity import density_warning
from .validators import clamp

NotebookId = Annotated[str, Field(description="ID del notebook (obtenlo con list_notebooks).")]
SourceId = Annotated[str, Field(description="ID de la fuente (obtenlo con list_sources).")]

log = logging.getLogger("nlm_mcp")

_READ = ToolAnnotations(
    read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=True
)
_LOCAL_WRITE = ToolAnnotations(
    read_only_hint=False, destructive_hint=False, idempotent_hint=True, open_world_hint=True
)
_LOCAL_DESTRUCTIVE = ToolAnnotations(
    read_only_hint=False, destructive_hint=True, idempotent_hint=True, open_world_hint=True
)
_WRITE = ToolAnnotations(
    read_only_hint=False, destructive_hint=False, idempotent_hint=False, open_world_hint=True
)
_DESTRUCTIVE = ToolAnnotations(
    read_only_hint=False, destructive_hint=True, idempotent_hint=False, open_world_hint=True
)

_MAX_TEXT_SOURCE = 500_000
_MAX_NOTE = 100_000

# Límite de `add_source_base64`: el base64 viaja por JSON-RPC, así que el techo es del
# proceso, no de NotebookLM (que admite más). 50 MB decodificados ≈ 67 MB de base64.
_MAX_SOURCE_BYTES = 50 * 1024 * 1024
_REGEX_SCAN_BUDGET_SECONDS = 5.0

# Carpeta efímera (sistema) donde `add_source_base64` materializa los bytes antes de subirlos.

# Días tras los cuales se avisa de que la sesión de Google puede estar por caducar.
# Las cookies de NotebookLM duran ~2 semanas: avisar a los 7 deja margen para reloguear.
_SESSION_STALE_DAYS = 7.0


def _front_matter(info: Any, nb: str, sid: str, exported_at: str) -> str:
    """Front matter YAML común a las exportaciones Markdown."""
    return (
        "---\n"
        f"title: {json.dumps(info.title, ensure_ascii=False)}\n"
        f"source_id: {sid}\n"
        f"notebook_id: {nb}\n"
        f"type: {json.dumps(info.type)}\n"
        f"url: {json.dumps(info.url)}\n"
        f"exported_at: {json.dumps(exported_at)}\n"
        "---\n\n"
    )


def _slug(text: str, limit: int = 60) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    text = re.sub(r"[^a-zA-Z0-9]+", "-", text).strip("-").lower()
    return (text or "fuente")[:limit]


def _with_density_warning(payload: dict[str, Any], size_bytes: int, word_count: int | None) -> dict[str, Any]:
    """Añade `text_density_warning` solo cuando el material es sospechosamente visual.

    La clave se omite en el caso normal para no inflar cada respuesta de subida.
    """
    warning = density_warning(size_bytes, word_count)
    if warning:
        payload["text_density_warning"] = warning
    return payload


# Nombre de los .md que escribe export_markdown: "<slug-del-título>__<source_id[:8]>.md".
# Se usa para reconocer los archivos propios y no tocar jamás los ajenos.
_EXPORT_FILE = re.compile(r"^(?P<slug>[a-z0-9-]{1,60})__(?P<prefix>[A-Za-z0-9_-]{1,64})\.md$")


def _export_prefix(file_name: str) -> str | None:
    """Prefijo de `source_id` de un .md exportado por este servidor, o None si no lo es."""
    match = _EXPORT_FILE.match(file_name)
    return match.group("prefix") if match else None


# Registro de carpetas personalizadas de export_markdown: clear_cache las conserva (son
# carpetas del proyecto elegidas por el usuario) y las reporta en `custom_exports_kept`.
_EXPORT_REGISTRY = "export_dirs.json"


def _registry_path(state: AppState) -> Path:
    return state.cache.root.parent / _EXPORT_REGISTRY


def _read_export_registry(state: AppState) -> dict[str, list[str]]:
    try:
        data = json.loads(_registry_path(state).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {
        key: [value for value in values if isinstance(value, str)]
        for key, values in data.items()
        if isinstance(key, str) and isinstance(values, list)
    }


def _record_export_dir(state: AppState, notebook_id: str, out_dir: Path) -> None:
    """Recuerda una carpeta personalizada; nunca falla por un detalle de estado local."""
    try:
        registry = _read_export_registry(state)
        dirs = registry.setdefault(notebook_id, [])
        value = str(out_dir)
        if value not in dirs:
            dirs.append(value)
        target = _registry_path(state)
        private_mkdir(target.parent)
        atomic_write(target, json.dumps(registry, ensure_ascii=False))
    except Exception:  # noqa: BLE001 - el registro es informativo, no rompe la exportación
        log.warning("No se pudo registrar la carpeta de exportación personalizada")


def _pop_export_dirs(state: AppState, notebook_id: str | None) -> list[str]:
    """Saca del registro las carpetas personalizadas (no las borra) y las devuelve."""
    target = _registry_path(state)
    if not target.is_file():
        return []
    try:
        registry = _read_export_registry(state)
        if notebook_id is None:
            kept = list(dict.fromkeys(value for values in registry.values() for value in values))
            registry = {}
        else:
            kept = registry.pop(notebook_id, [])
        atomic_write(target, json.dumps(registry, ensure_ascii=False))
        return kept
    except Exception:  # noqa: BLE001 - el registro es informativo
        return []


def page_size(settings: Settings, requested: int | None) -> int:
    return clamp(requested or settings.max_chars, 1000, settings.max_chars)

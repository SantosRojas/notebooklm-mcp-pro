"""Diagnóstico: salud del servidor, cuota de la cuenta y estado de generaciones."""

from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import Annotated, Any

from mcp.server.mcpserver import MCPServer
from pydantic import Field

from .. import __version__
from ..common import _READ, _SESSION_STALE_DAYS, NotebookId
from ..errors import describe, guard
from ..runtime import ServerRuntime
from ..validators import clamp, validate_id


def register(mcp: MCPServer, runtime: ServerRuntime) -> None:
    @mcp.tool(annotations=_READ)
    @guard
    async def health_check() -> dict[str, Any]:
        """Estado del servidor y de la sesión con NotebookLM (modo, caché, autenticación)."""
        info: dict[str, Any] = {
            "version": __version__,
            "mode": runtime.settings.mode,
            "destructive_enabled": runtime.settings.destructive_enabled,
            # El workspace del proyecto donde se invoca el MCP es siempre accesible; la subida
            # de archivos depende de que el modo de escritura esté habilitado.
            "file_upload_enabled": runtime.settings.writable,
            "file_upload_hint": (
                None
                if runtime.settings.writable
                else "Activa NLM_MCP_MODE=readwrite para subir archivos del workspace."
            ),
            "strict_arguments": runtime.strict_args,
            "cache_ttl_seconds": runtime.settings.cache_ttl,
            "max_chars_per_page": runtime.settings.max_chars,
            # Solo si hay token Bearer configurado para streamable-http: nunca el token.
            "http_auth_enabled": bool(runtime.settings.auth_token),
        }
        if runtime.settings.expose_paths:
            info["workspace"] = str(runtime.settings.workspace)
            info["cache_dir"] = str(runtime.settings.cache_dir)
            info["export_root"] = str(runtime.settings.export_root)
        try:
            info["notebooks"] = len(await runtime.state.run(runtime.backend.list_notebooks()))
            info["auth"] = "ok"
        except Exception as exc:  # noqa: BLE001
            info["auth"] = "error"
            info["detail"] = describe(exc)
        try:  # versiones de dependencias para diagnóstico (no falla el health_check)
            from importlib.metadata import version as dep_version

            info["dependencies"] = {"notebooklm-py": dep_version("notebooklm-py"), "mcp": dep_version("mcp")}
        except Exception:  # noqa: BLE001
            pass
        try:  # antigüedad de la sesión: la caducidad de las cookies no avisa, rompe las lecturas
            from notebooklm.paths import get_storage_path

            session = (
                Path(runtime.settings.storage_path).expanduser()
                if runtime.settings.storage_path
                else get_storage_path(profile=runtime.settings.profile)
            )
            if session.is_file():
                edad = (time.time() - session.stat().st_mtime) / 86400
                info["session"] = {
                    "age_days": round(edad, 1),
                    "stale": edad >= _SESSION_STALE_DAYS,
                    "note": f"Han pasado más de {_SESSION_STALE_DAYS:g} días: si alguna lectura falla con error de sesión, "
                    "vuelve a ejecutar `notebooklm login`."
                    if edad >= _SESSION_STALE_DAYS
                    else None,
                }
                if runtime.settings.expose_paths:
                    info["session"]["path"] = str(session)
            else:
                info["session"] = {
                    "missing": True,
                    "note": "No existe: ejecuta `notebooklm login`.",
                }
                if runtime.settings.expose_paths:
                    info["session"]["path"] = str(session)
        except Exception as exc:  # noqa: BLE001 - un detalle extra nunca debe tumbar el health_check
            info["session"] = {"unknown": True, "detail": describe(exc)}
        return info

    @mcp.tool(annotations=_READ)
    @guard
    async def get_generation_status(
        notebook_id: NotebookId,
        task_id: Annotated[str, Field(description="ID de la tarea devuelto por generate_report.")],
        wait_seconds: Annotated[
            int,
            Field(description="0 = consulta única; hasta 600 s esperando el estado terminal."),
        ] = 0,
        poll_interval_seconds: Annotated[
            int, Field(description="Intervalo entre consultas mientras espera (1-10 s).")
        ] = 2,
    ) -> dict[str, Any]:
        """Estado de una generación iniciada con generate_report (pending / in_progress / completed / failed).

        Con `wait_seconds > 0` espera activamente hasta el estado terminal (o agotar la espera) y
        devuelve `final`, para que el agente no tenga que consultar en bucle. Con 0 responde ya."""
        nb, tid = validate_id(notebook_id, "notebook_id"), validate_id(task_id, "task_id")
        espera = clamp(wait_seconds, 0, 600)
        inicio = time.monotonic()
        deadline = inicio + espera
        while True:
            info = (
                await runtime.state.run(runtime.backend.generation_status(nb, tid), timeout_factor=2)
            ).to_dict()
            status = str(info.get("status", "")).lower()
            final = (
                status.endswith("completed") or "fail" in status or "error" in status or "removed" in status
            )
            salida = {**info, "final": final, "waited_seconds": round(time.monotonic() - inicio, 1)}
            if final or espera == 0 or time.monotonic() > deadline:
                if not final and espera > 0:
                    salida["note"] = (
                        "Aún sin terminar: vuelve a llamar con wait_seconds o consúltalo más tarde."
                    )
                return salida
            remaining = max(0.0, deadline - time.monotonic())
            await asyncio.sleep(min(clamp(poll_interval_seconds, 1, 10), remaining))

    @mcp.tool(annotations=_READ)
    @guard
    async def get_usage() -> dict[str, Any]:
        """Cuota de la cuenta (ventanas de uso y acciones con capacidad restante).

        Útil antes de lotes de ask_notebook/generate_report para no chocar con límites.
        No todas las cuentas exponen la cuota: si no, devuelve `status: disabled` y
        `enabled: false` — en ese caso confía en los límites por defecto y no reintentes."""
        usage = await runtime.state.run(runtime.backend.get_usage(), timeout_factor=2)
        out = usage.to_dict()
        out["untrusted_content"] = False
        return out

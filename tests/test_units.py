import json
import os
import re
import threading

import pytest
from conftest import GUIDE_MD, FakeBackend

from nlm_mcp import bm25, mdtools, strict_inputs
from nlm_mcp.audit import AuditLog
from nlm_mcp.cache import SourceCache
from nlm_mcp.config import Settings, load_dotenv
from nlm_mcp.models import SourceContent
from nlm_mcp.state import AppState
from nlm_mcp.validators import (
    UserError,
    resolve_export_dir,
    resolve_upload_path,
    validate_id,
    validate_regex,
    validate_upload_filename,
)


# ── config ──
def test_config_defaults_are_safe(tmp_path):
    s = Settings.from_env({"NLM_CACHE_DIR": str(tmp_path), "NLM_WORKSPACE": str(tmp_path)})
    assert s.mode == "readonly" and not s.writable and not s.destructive_enabled
    assert s.workspace == tmp_path.resolve()
    assert s.export_root == tmp_path.resolve() / ".notebooklm" / "exports"
    assert s.allowed_dirs == () and not s.allow_outside_workspace and not s.expose_paths
    assert s.default_language == "es"


def test_destructive_requires_readwrite(tmp_path):
    env = {"NLM_CACHE_DIR": str(tmp_path), "NLM_MCP_ALLOW_DESTRUCTIVE": "1"}
    assert not Settings.from_env(env).destructive_enabled
    assert Settings.from_env({**env, "NLM_MCP_MODE": "readwrite"}).destructive_enabled


@pytest.mark.parametrize(
    "env",
    [
        {"NLM_MCP_MODE": "root"},
        {"NLM_MAX_CHARS": "10"},
        {"NLM_CACHE_TTL_SECONDS": "x"},
        {"NLM_LOG_LEVEL": "LOUD"},
        {"NLM_LOG_JSON": "maybe"},
        {"NLM_TIMEOUT_SECONDS": "nope"},
    ],
)
def test_config_rejects_invalid(env, tmp_path):
    with pytest.raises(ValueError):
        Settings.from_env({"NLM_CACHE_DIR": str(tmp_path), "NLM_WORKSPACE": str(tmp_path), **env})


def test_config_accepts_fractional_timeout_and_rejects_bad_bools(tmp_path):
    base = {"NLM_CACHE_DIR": str(tmp_path), "NLM_WORKSPACE": str(tmp_path)}
    assert Settings.from_env({**base, "NLM_TIMEOUT_SECONDS": "0.5"}).timeout == 0.5
    for value in ("TRUE", "off", "no"):
        parsed = Settings.from_env({**base, "NLM_LOG_JSON": value})
        assert parsed.log_json is (value.upper() == "TRUE")
    with pytest.raises(ValueError, match="booleano"):
        Settings.from_env({**base, "NLM_LOG_JSON": "quizá"})


def test_dotenv_does_not_override(tmp_path):
    f = tmp_path / ".env"
    f.write_text("# c\nA=1\nB='dos'\n")
    env = {"A": "keep"}
    assert load_dotenv(f, env) and env == {"A": "keep", "B": "dos"}
    assert not load_dotenv(tmp_path / "nope", {})


# ── validators ──
@pytest.mark.parametrize("bad", ["../etc/passwd", "a/b", "a b", "", "x" * 200, "a\\b", "id\x00"])
def test_validate_id_rejects_traversal(bad):
    with pytest.raises(UserError):
        validate_id(bad)


def test_validate_id_accepts_uuid():
    assert validate_id("3f2a9c1e-77b4-4c0e-9d11-0a1b2c3d4e5f")


def test_regex_validation():
    with pytest.raises(UserError):
        validate_regex("(")
    assert validate_regex("abc").search("xABCx")


def test_conversation_id_validation():
    from nlm_mcp.validators import validate_conversation_id

    assert validate_conversation_id(" conv-9x_") == "conv-9x_"
    assert validate_conversation_id("id:con$#!") == "id:con$#!"  # formato interno de Google: permisivo
    with pytest.raises(UserError, match="vac"):
        validate_conversation_id("   ")
    with pytest.raises(UserError, match="inv"):
        validate_conversation_id("a\nb")  # caracteres de control


def test_settings_new_options(tmp_path):
    s = Settings.from_env(
        {
            "NLM_CACHE_DIR": str(tmp_path),
            "NLM_RETRIES": "3",
            "NLM_LOG_JSON": "1",
            "NLM_AUDIT_MAX_BYTES": "131072",
        }
    )
    assert s.retries == 3 and s.log_json is True and s.audit_max_bytes == 131072
    s2 = Settings.from_env({"NLM_CACHE_DIR": str(tmp_path), "NLM_RETRIES": "99"})
    assert s2.retries == 5  # se acota a 5


def test_upload_path_rules(tmp_path):
    allowed = tmp_path / "ok"
    allowed.mkdir()
    inside = allowed / "a.pdf"
    inside.write_text("x")
    outside = tmp_path.parent / f"{tmp_path.name}-secret.txt"
    outside.write_text("x")
    settings = Settings.from_env({"NLM_CACHE_DIR": str(tmp_path), "NLM_WORKSPACE": str(tmp_path)})
    assert resolve_upload_path(str(inside), settings) == inside.resolve()
    with pytest.raises(UserError, match="fuera"):
        resolve_upload_path(str(outside), settings)
    with pytest.raises(UserError):
        resolve_upload_path(str(allowed / "no-existe.pdf"), settings)
    with pytest.raises(UserError, match="fuera"):  # traversal con ..
        resolve_upload_path(str(allowed / ".." / ".." / outside.name), settings)
    link = allowed / "link.txt"
    try:
        link.symlink_to(outside)
    except OSError:
        pytest.skip("symlinks no disponibles")
    with pytest.raises(UserError, match="fuera"):  # symlink que escapa
        resolve_upload_path(str(link), settings)
    # escape explícito: el operador puede habilitarlo
    relaxed = Settings.from_env(
        {
            "NLM_CACHE_DIR": str(tmp_path),
            "NLM_WORKSPACE": str(tmp_path),
            "NLM_MCP_ALLOW_OUTSIDE_WORKSPACE": "1",
        }
    )
    assert resolve_upload_path(str(outside), relaxed) == outside.resolve()


def test_export_dir_stays_inside_workspace(tmp_path):
    settings = Settings.from_env({"NLM_CACHE_DIR": str(tmp_path), "NLM_WORKSPACE": str(tmp_path)})
    assert resolve_export_dir("salida", settings) == (tmp_path / "salida").resolve()
    assert resolve_export_dir(str(tmp_path / "otra"), settings) == (tmp_path / "otra").resolve()
    with pytest.raises(UserError, match="fuera"):
        resolve_export_dir(str(tmp_path.parent), settings)
    with pytest.raises(UserError, match="fuera"):
        resolve_export_dir("../fuera", settings)
    archivo = tmp_path / "archivo.txt"
    archivo.write_text("x")
    with pytest.raises(UserError, match="carpeta"):
        resolve_export_dir(str(archivo), settings)


# ── markdown ──
def test_outline_ignores_code_fences():
    titles = [h.title for h in mdtools.outline(GUIDE_MD)]
    assert "esto NO es un encabezado" not in titles
    assert titles == [
        "Guía de facturación",
        "Instalación",
        "Emisión de comprobantes",
        "Notas de crédito",
        "Uso",
    ]


def test_section_extraction_respects_levels():
    text, head = mdtools.extract_section(GUIDE_MD, "emisión")
    assert head.level == 2 and "Notas de crédito" in text and "Texto final" not in text
    sub, _ = mdtools.extract_section(GUIDE_MD, "Notas de crédito")
    assert sub.startswith("### Notas") and "Uso" not in sub


def test_section_errors():
    with pytest.raises(UserError, match="No hay"):
        mdtools.extract_section(GUIDE_MD, "inexistente")
    ambiguous = "# A\n## Paso 1\nx\n## Paso 2\ny\n"
    with pytest.raises(UserError, match="ambiguo"):
        mdtools.extract_section(ambiguous, "paso")
    with pytest.raises(UserError, match="sin encabezados|no tiene"):
        mdtools.extract_section("solo texto", "x")


def test_paginate_walks_whole_text():
    text = "".join(f"línea {i}\n" for i in range(500))
    got, off, pages = "", 0, 0
    while off is not None:
        page = mdtools.paginate(text, off, 1000)
        assert len(page["content"]) <= 1000
        got += page["content"]
        off, pages = page["next_offset"], pages + 1
    assert got == text and pages > 1


def test_paginate_offset_clamped():
    page = mdtools.paginate("abc", 999, 10)
    assert page["content"] == "" and page["next_offset"] is None


def test_grep_context():
    hits = mdtools.grep("a\nb\nfoo\nc\nd", re.compile("foo"), context=1)
    assert hits[0]["line"] == 3 and hits[0]["before"] == ["b"] and hits[0]["after"] == ["c"]


def test_chunk_keeps_heading_and_covers_text():
    chunks = mdtools.chunk(GUIDE_MD, target=200)
    assert any(c.heading == "Instalación" for c in chunks)
    assert all(c.text for c in chunks)


# ── bm25 ──
def test_bm25_ignores_accents_and_ranks():
    idx = bm25.BM25Index(
        [("a", "Cert", "# Instalación\ncertificado digital"), ("b", "Arroz", "# Cocina\nreceta de arroz")]
    )
    hits = idx.search("instalacion certificado")
    assert hits and hits[0]["source_id"] == "a"
    assert idx.search("zzzz") == [] and idx.search("") == []


# ── cache ──
def test_cache_roundtrip_ttl_and_perms(tmp_path):
    cache = SourceCache(tmp_path, ttl=1000)
    item = SourceContent("s1", "T", "contenido", 9, "http://x")
    assert cache.get("nb", "s1") is None
    cache.put("nb", item)
    assert cache.get("nb", "s1").content == "contenido"
    assert cache.char_count("nb", "s1") == 9
    assert cache.cached_ids("nb") == ["s1"]
    if os.name != "nt":
        assert oct((tmp_path / "notebooks" / "nb" / "s1.md").stat().st_mode & 0o777) == "0o600"
    cache.invalidate("nb", "s1")
    assert cache.get("nb", "s1") is None


def test_cache_permissions_are_only_applied_on_posix(tmp_path, monkeypatch):
    """os.chmod solo en POSIX: en Windows puede interferir con las ACL del usuario (Python 3.13+)."""
    from nlm_mcp import cache

    llamadas: list[tuple] = []
    monkeypatch.setattr(cache.os, "chmod", lambda *a: llamadas.append(a))

    monkeypatch.setattr(cache.os, "name", "nt")
    cache.private_mkdir(tmp_path / "win")
    cache.atomic_write(tmp_path / "win" / "dato.md", "contenido")
    assert llamadas == []

    monkeypatch.setattr(cache.os, "name", "posix")
    cache.private_mkdir(tmp_path / "posix")
    cache.atomic_write(tmp_path / "posix" / "dato.md", "contenido")
    assert [modo for _, modo in llamadas] == [0o700, 0o600]


def test_cache_char_count_falls_back_for_existing_metadata(tmp_path):
    cache = SourceCache(tmp_path, ttl=1000)
    cache.put("nb", SourceContent("s1", "T", "contenido", 9))
    meta = tmp_path / "notebooks" / "nb" / "s1.meta.json"
    info = json.loads(meta.read_text(encoding="utf-8"))
    info.pop("char_count")
    meta.write_text(json.dumps(info), encoding="utf-8")
    assert cache.char_count("nb", "s1") == len("contenido")


def test_cache_ignores_corrupt_metadata(tmp_path):
    """Un metadato corrupto o incompleto no debe tumbar las tools: se trata como cache miss."""
    cache = SourceCache(tmp_path, ttl=1000)
    cache.put("nb", SourceContent("s1", "T", "contenido", 9))
    meta = tmp_path / "notebooks" / "nb" / "s1.meta.json"
    for corrupt in ('{"fetched_at": null}', '{"fetched_at": "abc"}', "[]", "no-json"):
        meta.write_text(corrupt, encoding="utf-8")
        assert cache.get("nb", "s1") is None
        assert cache.get("nb", "s1", allow_stale=True).content == "contenido"
        assert cache.age_seconds("nb", "s1") is None
        assert cache.char_count("nb", "s1") == len("contenido")


def test_bm25_cache_is_bounded_lru(tmp_path):
    state = AppState(
        Settings.from_env({"NLM_CACHE_DIR": str(tmp_path), "NLM_WORKSPACE": str(tmp_path)}),
        FakeBackend(),
    )
    for index in range(32):
        state.bm25_for(f"nb-{index}", [])
    state.bm25_for("nb-0", [])
    state.bm25_for("nb-new", [])
    assert len(state._bm25) == 32
    assert "nb-0" in state._bm25 and "nb-1" not in state._bm25


def test_cache_ignores_orphan_temp_files(tmp_path):
    """Un .tmp-*.md de una escritura atómica interrumpida no debe aparecer como fuente."""
    cache = SourceCache(tmp_path, ttl=1000)
    cache.put("nb", SourceContent("s1", "T", "contenido", 9))
    (tmp_path / "notebooks" / "nb" / ".tmp-huérfano.md").write_text("resto")
    assert cache.cached_ids("nb") == ["s1"]


def test_cache_expiry_and_ttl_zero(tmp_path):
    cache = SourceCache(tmp_path, ttl=1)
    cache.put("nb", SourceContent("s1", "T", "c", 1))
    meta = tmp_path / "notebooks" / "nb" / "s1.meta.json"
    meta.write_text(meta.read_text().replace('"fetched_at": ', '"fetched_at": 1, "x": '))
    assert cache.get("nb", "s1") is None and cache.get("nb", "s1", allow_stale=True) is not None
    off = SourceCache(tmp_path, ttl=0)
    assert off.get("nb", "s1") is None


def test_cache_rejects_bad_ids(tmp_path):
    cache = SourceCache(tmp_path, ttl=10)
    with pytest.raises(UserError):
        cache.get("../..", "x")
    with pytest.raises(UserError):
        cache.put("nb", SourceContent("../evil", "T", "c", 1))


def test_strip_inline_images():
    base64 = "A" * 3000
    md = f"# Informe\n\n![image](data:image/jpeg;base64,{base64})\n\n### Planteamiento\nTexto."  # noqa: S105
    out = mdtools.strip_inline_images(md)
    assert "base64" not in out
    assert "_[imagen retirada]_" in out
    assert out.endswith("### Planteamiento\nTexto.")
    # data URI suelto (sin sintaxis de imagen markdown)
    out2 = mdtools.strip_inline_images("prev data:image/png;base64," + "A" * 200 + " posterior")
    assert out2 == "prev [imagen] posterior"
    # sin base64: no altera (retorno temprano)
    assert mdtools.strip_inline_images(GUIDE_MD) == GUIDE_MD
    # imágenes pequeñas (logs/URLs con base64 corto falso) quedan intactas
    intacto = "![x](data:image/gif;base64,AAAA) hola"
    assert mdtools.strip_inline_images(intacto) == "_[imagen retirada]_ hola"


def test_strip_inline_images_colapsa_rachas():
    """Un deck de diapositivas puede llevar decenas de imágenes en líneas consecutivas:
    una sola tira de marcadores en lugar de un marcador por imagen (ahorra contexto y ruido)."""
    b64 = "B" * 400
    tres = "\n\n".join(f"![s](data:image/png;base64,{b64})" for _ in range(3))
    out = mdtools.strip_inline_images(f"Intro.\n\n{tres}\n\nCierre.")
    assert out.count(mdtools.IMAGE_MARKER) == 1
    assert out.startswith("Intro.") and out.endswith("Cierre.")
    # una sola imagen conserva su forma exacta (no normaliza espacios alrededor)
    una = f"A\n\n![s](data:image/png;base64,{b64})\n\nB"
    assert mdtools.strip_inline_images(una) == f"A\n\n{mdtools.IMAGE_MARKER}\n\nB"


def test_densidad_de_texto_detecta_pdf_escaneado():
    """505 KB con 355 palabras es un deck de imágenes: el agente debe saberlo, no
    descubrirlo cuando una pregunta queda sin cobertura."""
    from nlm_mcp.textdensity import density_warning

    assert density_warning(505_000, 355) is not None
    assert density_warning(200_000, 3000) is None
    assert density_warning(0, 0) is None  # sin tamaño no se puede juzgar
    assert density_warning(1_000_000, 0) is not None  # ni palabras a la vista
    assert density_warning(1_000_000, None) is None  # sin recuento no se inventa un aviso


def test_sugerencias_de_studio_no_contaminan_la_respuesta():
    """NotebookLM a veces cierra con una oferta conversacional (flashcards, Studio).
    Ese texto no es parte de la respuesta y rompe el parseo programático."""
    from nlm_mcp.answerfmt import split_suggestions

    cuerpo = "**P1.** b) Diagnosticar y prevenir.\n\n**P2.** c) Antes de iniciar labores."
    cola = "💡 ¿Te gustaría que genere un juego de tarjetas de estudio en el panel de Studio?"
    answer, sugerencias = split_suggestions(f"{cuerpo}\n\n{cola}")
    assert answer == cuerpo
    assert "Studio" in sugerencias
    # sin cola: no inventa nada ni toca el cuerpo
    assert split_suggestions(cuerpo) == (cuerpo, None)
    # una pregunta legítima dentro de la respuesta NO se recorta
    dentro = "El material pregunta ¿cuál es el objetivo? y responde b)."
    assert split_suggestions(dentro) == (dentro, None)


def test_describe_generico_no_fuga_detalle():
    from nlm_mcp.errors import describe

    msg = describe(ImportError("detalle secreto al cargar C:\\Users\\usuario\\oculto\\x.py"))
    assert "ImportError" in msg  # la clase sí viaja: suficiente para diagnósticos simples
    assert "detalle secreto" not in msg
    assert "C:\\Users" not in msg


def test_top_terms_ignora_palabras_vacias():
    terms = bm25.top_terms("El Kardex y el kardex de arrastre: kardex, la la.", 3)
    assert terms[0] == {"term": "kardex", "count": 3}
    assert all(t["term"] not in {"el", "la", "de", "y"} for t in terms)
    assert [t["term"] for t in terms][:2] == ["kardex", "arrastre"]
    assert bm25.top_terms("", 5) == []


def test_marcador_de_imagenes_fuera_del_indice():
    # el marcador no debe colarse como término dominante...
    assert bm25.top_terms("texto " + mdtools.IMAGE_MARKER * 9 + " kardex kardex", 3)[0]["term"] == "kardex"
    # ...pero la prosa real que habla de imágenes sí se conserva
    terms = [t["term"] for t in bm25.top_terms("imagen imagen imagen retirada del anexo", 3)]
    assert "imagen" in terms


# ── auditoría ──
def test_audit_rotates_and_keeps_entries(tmp_path):
    path = tmp_path / "audit.jsonl"
    log = AuditLog(path, max_bytes=65536)
    log.record("grande", blob="x" * 70000)  # supera el mínimo y fuerza la rotación
    log.record("siguiente")
    rotated = path.with_suffix(path.suffix + ".1")
    assert rotated.is_file() and path.is_file()
    assert json.loads(path.read_text(encoding="utf-8").strip())["tool"] == "siguiente"
    assert path.with_name(path.name + ".lock").is_file()


def test_audit_concurrent_writes_do_not_lose_entries(tmp_path):
    path = tmp_path / "audit.jsonl"
    total = 40
    writers = 4

    def writer(index: int) -> None:
        log = AuditLog(path)
        for i in range(total):
            log.record("concurrente", n=index * total + i)

    threads = [threading.Thread(target=writer, args=(k,)) for k in range(writers)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(lines) == total * writers
    assert {json.loads(line)["n"] for line in lines} == set(range(total * writers))


# ── validate_upload_filename ──
@pytest.mark.parametrize(
    ("nombre", "mensaje"),
    [
        ("", "no puede estar vacío"),
        ("   ", "no puede estar vacío"),
        (".", r"no puede ser '\.'"),
        ("..", r"no puede ser '\.'"),
        ("a\x00b.txt", "caracteres de control"),
        ("a\x1fb.txt", "caracteres de control"),
        ("a\x7fb.txt", "caracteres de control"),
        ("nota:alternativa.txt", "no puede contener ':'"),
        ("archivo.txt.", r"no puede terminar en '\.'"),
        ("archivo.txt ", "no puede terminar en"),
        (" archivo.txt", "no puede empezar"),
        ("x" * 201, "más de 200 caracteres"),
    ],
)
def test_validate_upload_filename_rejects_invalid(nombre, mensaje):
    with pytest.raises(UserError, match=mensaje):
        validate_upload_filename(nombre)


@pytest.mark.parametrize(
    "nombre",
    [
        "CON",
        "con",
        "Con.txt",
        "PRN.pdf",
        "AUX",
        "aux.md",
        "NUL",
        "nul.txt",
        "COM1",
        "com9.txt",
        "LPT1",
        "lpt5.csv",
    ],
)
def test_validate_upload_filename_rejects_windows_reserved(nombre):
    with pytest.raises(UserError, match="reservado de Windows"):
        validate_upload_filename(nombre)


def test_validate_upload_filename_accepts_valid_names():
    validos = [
        "document.pdf",
        "file.txt",
        "mi-documento.md",
        "report_final_v2.pdf",
        "a.txt",
        "COM10.txt",  # solo COM1-COM9 y LPT1-LPT9 están reservados
        "consenso.pdf",  # empieza como un reservado pero no lo es
        "x" * 196 + ".txt",  # 200 caracteres exactos
    ]
    for nombre in validos:
        assert validate_upload_filename(nombre) == nombre


def test_validate_upload_filename_rejects_non_string():
    with pytest.raises(UserError, match="debe ser texto"):
        validate_upload_filename(None)  # type: ignore[arg-type]


# ── contrato de argumentos ──
def test_strict_arguments_is_idempotent_and_probes_the_sdk():
    assert strict_inputs.apply_strict_arguments() is True
    assert strict_inputs.apply_strict_arguments() is True


def test_strict_arguments_reverts_when_the_sdk_ignores_the_config(monkeypatch):
    from mcp.server.mcpserver.utilities.func_metadata import ArgModelBase

    monkeypatch.setattr(strict_inputs, "_probe_strict", lambda _fn: False)
    original = dict(ArgModelBase.model_config)
    assert strict_inputs.apply_strict_arguments() is False
    assert dict(ArgModelBase.model_config) == original

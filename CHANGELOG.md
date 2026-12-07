# Changelog

Formato basado en [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/) y
[Versionado Semántico](https://semver.org/lang/es/).

## [Sin publicar]

### Añadido

- **Autenticación Bearer en `streamable-http`**: el token estático se configura con `NLM_MCP_AUTH_TOKEN`
  (mín. 16 caracteres; nunca aparece en logs, en `health_check` ni en el `repr` de `Settings`) y el cliente
  lo envía como `Authorization: Bearer <token>`. Exponer el servidor fuera de loopback **falla al arrancar**
  si no hay token, salvo opt-in explícito con `--insecure-no-auth` (que solo emite un aviso).
  `--auth-token-env OTRA_VARIABLE` permite leer el token de otra variable. La comparación del token es en
  tiempo constante (`hmac.compare_digest`) y soporta tokens no ASCII.
- **Protección DNS rebinding** en el transporte HTTP: `NLM_MCP_ALLOWED_HOSTS` y `NLM_MCP_ALLOWED_ORIGINS`
  declaran las cabeceras `Host`/`Origin` admitidas (por defecto, solo loopback). Escuchar en `0.0.0.0`
  sin declararlos avisa de que las peticiones remotas se rechazarán con 421.
- **Validación de nombres de fichero al subir** (`add_source_file` y `add_source_base64`): se rechazan los
  nombres reservados de Windows (`CON`, `PRN`, `AUX`, `NUL`, `COM1-9`, `LPT1-9`), los Alternate Data Streams
  (`:`), los caracteres de control, los nombres terminados en `.` o espacio, el espacio inicial y los de más
  de 200 caracteres.
- **Workspace del proyecto**: el servidor trabaja por defecto sobre el directorio donde se invoca
  (`NLM_WORKSPACE`, por defecto el cwd). `add_source_file` y `export_markdown` aceptan rutas dentro del
  proyecto sin configurar carpetas estáticas; `NLM_ALLOWED_DIRS` añade raíces extra y
  `NLM_MCP_ALLOW_OUTSIDE_WORKSPACE=1` habilita el escape explícito. `NLM_UPLOAD_DIRS` se mantiene como
  alias de `NLM_ALLOWED_DIRS`.
- `py.typed`, `[project.urls]` y `pydantic` como dependencia directa (se importa en `server.py` y
  `strict_inputs.py`, pero solo llegaba de forma transitiva).
- CI: build del wheel/sdist, `twine check` y smoke test del CLI en un entorno limpio; Dependabot para
  `uv` y GitHub Actions; `SECURITY.md`, `CONTRIBUTING.md` y plantillas de issue/PR.
- `read_artifact` lee y pagina informes, cuestionarios, tarjetas, mapas mentales y tablas; devuelve audio e infografías como contenido MCP multimedia y vídeo/presentaciones como adjuntos binarios. Los adjuntos tienen límite predeterminado de 20 MiB (máximo 50 MiB).
- `save_artifact` descarga a disco cualquier artefacto descargable (informes, cuestionarios, tarjetas, mapas, tablas, audio, vídeo, infografías y presentaciones) con el mismo límite de 20 MiB/50 MiB: los binarios se escriben tal cual y no viajan como base64 por el contexto del agente. `directory` elige la carpeta dentro del workspace y el nombre se deriva del título y del ID.
- `generate_artifact` genera los demás artefactos de Studio con un solo esquema (`readwrite`): audio,
  vídeo, quiz, flashcards, mapa mental, infografía y presentación. `kind` elige el tipo;
  `variant`, `quantity` y `difficulty` ajustan las opciones; audio/vídeo/etc. devuelven `task_id` y el
  mapa mental queda guardado como nota (`note_id`). Las tablas de datos existentes se siguen leyendo y
  exportando, pero Google ya no permite crear tablas nuevas.
- `health_check` informa la **antigüedad de la sesión** (`session.age_days`, `stale` a partir de 7 días) con
  un aviso de reloguear: la caducidad de las cookies de Google no avisa y rompía las lecturas sin diagnóstico.
- `export_markdown` (notebook completo) es **incremental**: guarda el hash de cada fuente en `.manifest.json`, reescribe
  solo las que cambiaron (conservando su `exported_at`), elimina los `.md` de fuentes que ya no existen y
  devuelve `written`/`unchanged`/`removed`. `force` vuelve al comportamiento de reescribir todo.
- `mypy` (configuración laxa, `files = ["src"]`) añadido al extra `dev` y al CI, junto a `ruff` y `pytest`;
  los 10 hallazgos iniciales quedaron corregidos (tipado de `load_dotenv`, `resets_at`, `max()` de edades,
  lectura del resultado en `--check`).
- Depuración inline de imágenes incrustadas (`NLM_STRIP_IMAGES=1`, por defecto): los PDFs con visuales
  de NotebookLM llegan al Markdown con megabytes de `base64` incrustado (un PDF de 690 palabras medía
  1.2 MB); ahora se sustituyen por marcadores de texto antes de la caché — descargas ~99% más ligeras
  y sin ruido en `keyword_search`/`grep`.
- `clear_cache` acepta `purge_all: true` para vaciar la caché y las exportaciones de TODOS los
  notebooks de una sola vez (opción local; la opción anterior con `notebook_id` sigue igual).
- Los errores de descarga por fuente (`download_errors`) incluyen ahora `ref` de correlación
  (generado localmente) que coincide con la excepción completa en stderr.
- `keyword_search` y `grep` pueden **barrer todas las notebooks de la cuenta** (o las que indiques con
  `notebook_ids`) en paralelo, etiquetando cada resultado/coincidencia con su notebook de origen y aislando
  los fallos (`notebook_errors` con `ref`): una notebook caída no aborta el barrido. Sin cuota de chat.
- `source_stats`: radiografía local (caracteres, palabras, encabezados y términos dominantes por
  fuente + totales) reutilizando la caché; con `auto_sync=false` mide solo lo descargado. Sin
  `notebook_id` resume toda la caché por notebook (fuentes, caracteres y antigüedad), sin red ni cuota.
- 2 herramientas nuevas en `readonly`: `get_usage` (cuota de la cuenta: ventanas y acciones de la API
  interna de NotebookLM) y `get_chat_history` (turnos pregunta/respuesta del notebook). Además,
  `get_generation_status` acepta `wait_seconds` para esperar el estado terminal sin ciclos manuales
  del agente.
- `rename_notebook` en `readwrite` y `delete_note` en destructivo (con `confirm_title`, la librería
  soporta el borrado de notas), cerrando el CRUD de notas.
- `delete_artifact` en destructivo (informes/audio/cuestionarios: la librería soporta el borrado) y
  `export_markdown` con `source_id` para exportar una sola fuente como `.md`.
- `health_check` informa las versiones de `notebooklm-py` y `mcp` dependientes, para diagnóstico
  cuando Google rompa la API no oficial.
- `list_sources` acepta `limit` opcional (por defecto sigue devolviendo todas).
- Reintentos con backoff exponencial corto ante `NetworkError`/`ServerError`/`RateLimitError` en
  operaciones de lectura idempotentes (`NLM_RETRIES`, 0-5, por defecto 2). `ask_notebook` y las
  escrituras nunca se reintentan: un retry podría duplicar una respuesta de chat o una fuente.
- Logging JSON opcional (`NLM_LOG_JSON=1`) y `error_ref` de correlación en cada error (aparece en
  el mensaje del agente y en stderr, sin exponer trazas ni datos sensibles).
- `add_source_base64` (en `readwrite`): sube bytes ya en memoria — p. ej. un adjunto de correo — sin
  obligar a mover cientos de KB de base64 por el contexto del agente. Los bytes se materializan en un
  temporal efímero del sistema y se borran en cuanto termina la subida. No requiere ninguna carpeta
  estática: el workspace del proyecto ya está permitido.
- `health_check` informa si el acceso al workspace está disponible y solo expone rutas absolutas con
  `NLM_MCP_EXPOSE_PATHS=1`.
- `text_density_warning` en `add_source_file` y `add_source_base64`: avisa cuando el archivo trae
  pocas palabras para su tamaño (< 2 palabras/KB, o ninguna), el caso típico de un deck de imágenes
  que NotebookLM no puede cubrir. La clave solo aparece cuando hay aviso, así la respuesta normal no
  crece.
- `ask_notebook` separa la oferta conversacional de NotebookLM (flashcards, panel de Studio) en
  `suggestions`: `answer` queda como la síntesis y nada se descarta. El recorte es conservador — solo
  el último párrafo si combina un marcador de producto con tono de oferta — así que una pregunta
  legítima dentro de la respuesta no se toca.
- El desbordado de marcadores de imagen se colapsa: una racha de `_[imagen retirada]_` consecutivos
  pasa a un solo marcador, para que un PDF con decenas de visuales no llene la lectura de ruido.
  Una imagen única conserva exactamente su forma.

### Cambiado

- **`read_report` se retira**: `read_artifact` ya lee los informes con paginación, así que el flujo
  `generate_report` → `get_generation_status` → `read_artifact` cubre el mismo caso sin mantener dos
  herramientas para lo mismo. El catálogo pasa a 39 tools (24 en `readonly`).
- **`server.py` deja de ser un monolito**: el registro de las 39 herramientas se reparte por dominio en
  `nlm_mcp/tools/` (`diagnostics`, `notebooks`, `sources`, `search`, `chat`, `notes`, `artifacts`, `cache`,
  `export`, `write`, `destructive`, `resources`, `prompts`); el estado compartido vive en `runtime.py` (`ServerRuntime`) y las
  constantes/helpers sin estado en `common.py`. Cambio puramente estructural —mismos nombres, esquemas,
  mensajes y orden de registro equivalente—: `server.py` pasa de ~1.800 a ~107 líneas y la suite completa
  (206 tests) sigue verde, con `ruff` y `mypy` limpios.
- La configuración de ejemplo (`examples/opencode.json`), la del repositorio (`opencode.json`) y el fragmento
  del README pasan a la **forma nativa de OpenCode 2**: los servidores van bajo `mcp.servers` y para dejarlos
  configurados sin conectar se usa `disabled` (el inverso del antiguo `enabled`). OpenCode 2 sigue aceptando la
  forma anterior, pero ya no se recomienda en la documentación.
- **Catálogo consolidado de 27 a 24 herramientas** (menos esquemas que cargar en cada conversación y
  menos pares de herramientas casi idénticas entre las que elegir), sin perder capacidades:
  - `keyword_search` y `grep` absorben su variante «entre notebooks»: sin `notebook_id` (o con
    `notebook_ids` / `max_notebooks`) recorren varias notebooks, etiquetan cada resultado con su origen y
    aíslan los fallos por notebook (`notebook_errors` con `ref`). `keyword_search_all` y `grep_sources`
    desaparecen (el grep pasa a llamarse `grep`).
  - `get_generation_status` acepta `wait_seconds`: 0 responde al instante y >0 espera activamente el estado
    terminal devolviendo `final`. `wait_for_generation` desaparece.
  - `export_source_markdown` se integra en `export_markdown` (`source_id` opcional) y la exportación acepta
    `directory` para escribir los `.md` en la carpeta que elija el usuario (absoluta, o relativa a la de
    exportaciones del servidor); las exportaciones locales quedan registradas en la auditoría.
  - `cache_stats` se integra en `source_stats` (sin `notebook_id`, resumen de la caché por notebook):
    era un agregado derivable de los mismos datos, con la red y la cuota de por medio de más.
  - Las tres respuestas de estado local llevan `mode` (`cache` / `notebook`) para que la forma de la
    respuesta se explique sola.
- El barrido entre notebooks de `grep` y `keyword_search` vive en un solo sitio (`_sweep`): el
  aislamiento de fallos por notebook y los contadores ya no están duplicados en dos herramientas que se
  desincronizaban entre ellas. El trabajo local (leer la caché, indexar, buscar) se ejecuta fuera del
  bucle de eventos, así que un `grep` largo o una regex costosa ya no dejan al servidor sin atender
  otras llamadas mientras dura el escaneo.
- Contrato de respuestas unificado: `count` es lo devuelto y `total` lo que coincide antes del recorte
  (`list_notebooks` usaba `total`/`returned` y `list_sources` `count`/`returned`), y el barrido informa
  `sources_not_ready` (contador agregado, como `sources_ready`) para distinguir "no lo encontré" de
  "aún no estaba listo".
- El barrido de `keyword_search`/`grep` informa también **`notebooks_scanned_ids`**: con `max_notebooks`
  los contadores no dejaban saber *qué* notebooks se habían recorrido, así que un recuento que no
  cuadraba era indescifrable (y no había forma de comprobar si la notebook que te interesaba entró en el
  tope). `notebooks_scanned` se calcula ahora a partir de esa lista, de modo que ambos campos no pueden
  contradecirse.
- Verificación de calidad ampliada a `ruff format --check` y a las pruebas del barrido entre notebooks
  (210 pasaron, 1 omitida). El catálogo de solo lectura sigue en 24; `readwrite` pasa a +11 tools.

### Corregido

- **`NLM_MCP_ALLOWED_HOSTS` / `NLM_MCP_ALLOWED_ORIGINS` usan `;` como separador en todas las plataformas**:
  antes se usaba `os.pathsep`, que en Linux/Unix es `:`, así que los hosts (`host:puerto`) y las URLs
  (`https://...`) se partían en fragmentos inválidos. `NLM_ALLOWED_DIRS` mantiene `os.pathsep` porque son rutas.
- **`clear_cache` de un notebook individual queda auditado** (evento `cache_clear` con su `notebook_id`):
  antes solo se registraba el barrido completo (`cache_purge_all`).
- **Los permisos POSIX de la caché (`0700`/`0600`) ya no se aplican en Windows**: `os.chmod` puede interferir
  con las ACL del usuario a partir de Python 3.13.
- **Caché tolerante a metadatos corruptos**: `fetched_at` nulo, no numérico, un JSON que no es un objeto
  o un archivo a medias ya no lanzan `TypeError`/`AttributeError`; se tratan como *cache miss* y las tools
  siguen funcionando. Se añadieron pruebas para `null`, texto, listas y JSON inválido.
- **`export_markdown` contenido en el workspace**: `directory` ya no acepta rutas absolutas arbitrarias ni
  `..` que escapen del proyecto; se resuelven symlinks y se comprueba contención. El destino por defecto es
  `<workspace>/.notebooklm/exports/<notebook>`.
- **`clear_cache` se anuncia como destructiva** (`destructiveHint: true`): borra caché y exportaciones
  locales y los clientes MCP deben poder avisar de ello.
- **Auditoría sin secretos en URLs**: se guardan sin usuario/contraseña, query ni fragmento.
- **`health_check` no filtra rutas** por defecto; `workspace`, `cache_dir` y `session.path` solo aparecen
  con `NLM_MCP_EXPOSE_PATHS=1`.
- **`NLM_TIMEOUT_SECONDS` acepta decimales** (`0.5` ya no se rechaza) y las variables booleanas fallan
  ruidosamente ante un valor desconocido en vez de convertirlo en `False`.
- **Front matter YAML** cita `type` y `exported_at`, evitando YAML inválido con valores especiales.
- **`validate_ids` deduplica** conservando el orden: repetir un ID no descarga dos veces la misma fuente.
- `backend.read_artifact` mueve `stat()` y `read_bytes()` fuera del event loop.
- **Rotación de auditoría segura entre procesos**: la comprobación de tamaño, la rotación y el
  `append` ocurren bajo un lock de archivo (un `.lock` aparte, porque el log se renombra). Antes, dos
  procesos podían rotar a la vez y perder entradas en la ventana entre el `rename` y la escritura.
- **`clear_cache` rastrea las exportaciones personalizadas**: las carpetas elegidas con
  `export_markdown(directory=...)` se registran y se devuelven en `custom_exports_kept`. No se borran
  (son carpetas del proyecto elegidas por el usuario), pero dejan de ser invisibles y el registro se
  limpia al vaciar la caché.
- Las tools **rechazan los argumentos que no declaran**. Antes se descartaban en silencio: un
  `context` mal escrito en lugar de `context_lines` ejecutaba la herramienta con sus valores por
  defecto y devolvía otro resultado sin avisar (el peor fallo posible para algo que consumen agentes).
  El esquema publicado declara ahora `"additionalProperties": false`, la llamada falla nombrando el
  campo sobrante y `health_check` informa `strict_arguments` por si una versión futura de `mcp`
  dejara de permitir esta configuración. La comprobación se hace con el propio constructor del SDK:
  si el parche deja de surtir efecto, se revierte y se informa `false` en vez de mentir.
- `export_markdown`: escribir en una carpeta elegida (`directory`) podía **borrar archivos del usuario**.
  La limpieza recorría todos los `.md` del destino y eliminaba los que no estaban en el manifiesto; ahora
  solo considera los registrados en el propio manifiesto y con el patrón de exportación
  (`titulo__<sid8>.md`), de modo que los archivos ajenos nunca se tocan.
- `export_markdown`: una fuente que no se podía descargar (fallo transitorio o aún no lista) perdía su
  `.md` previo y se contaba como `removed`. Ahora se conserva la última exportación, su digest sigue en
  el manifiesto y la fuente se reporta en el nuevo campo `not_written` (con nota en `INDEX.md`).
- `get_source_outline` devuelve títulos de encabezados extraídos de las fuentes pero no marcaba
  `untrusted_content`, a diferencia del resto de lecturas de contenido: se unifica la marca.
- `get_chat_history` documentaba "retomar la conversación con su `conversation_id`" sin devolver nunca
  ese campo (el historial solo trae pregunta y respuesta): el texto ahora dice lo que la herramienta hace.
- `state.py`: el diccionario de candados de descarga crecía sin límite en un servidor de
  larga vida; ahora se elimina cada entrada cuando nadie la usa ni la espera.
- `keyword_search` / `grep`: los fallos de descarga de fuentes ya no quedan
  silenciados; la respuesta incluye `download_errors` (id y motivo).
- `grep`: `truncated` ya no da falsos positivos cuando las coincidencias llegan
  exactamente al tope; con regex, el escaneo se corta entre líneas tras ~5 s
  (`timed_out: true`) para que un patrón patológico no cuelgue la herramienta.
- `grep` con regex inicia su presupuesto después de descargar fuentes; ya no agota el tiempo
  mientras la red prepara una caché fría e informa qué notebooks se quedaron sin escanear.
- `export_markdown`: el manifiesto se indexa por ID completo de fuente y migra el formato anterior;
  renombrar una fuente reemplaza su archivo previo sin dejar exportaciones duplicadas.
- `source_stats` sin notebook usa el recuento guardado en metadatos y lee la caché en un hilo,
  sin cargar todo el Markdown en memoria ni bloquear el event loop.
- `keyword_search` y `grep` deduplican `notebook_ids`; el índice BM25 se conserva con LRU acotado
  en lugar de vaciarse al superar ocho notebooks.
- `get_generation_status` limita el último intervalo de espera al tiempo restante solicitado.
- `backend.py`: todas las llamadas a `notebooklm-py` usan argumentos nombrados, para que un
  cambio de orden de parámetros en la librería no invierta silenciosamente título/contenido.
- `backend.py`: los reintentos HTTP internos de `notebooklm-py` se desactivan con `ClientConfig`;
  `NLM_RETRIES` queda como única capa de reintento y la descripción del notebook usa esa misma ruta.
- `audit.jsonl`: ahora rota por tamaño (default 10 MiB, configurable con
  `NLM_AUDIT_MAX_BYTES`), conservando una generación en `.1`.
- `ask_notebook`: `conversation_id` se valida de forma permisiva (solo viaje por RPC);
  el formato interno de NotebookLM ya no puede rechazar IDs reales.
- Ciclo de CRUD de notas completado: ya se pueden borrar notas (`delete_note`).

### Añadido (infraestructura)

- Metadatos de empaquetado: `LICENSE` (MIT), `classifiers`, changelog.
- CI en GitHub Actions: `pytest` (Python 3.10–3.13 en Ubuntu; 3.13 en Windows) y
  `ruff check` + `ruff format --check` + `mypy`.
- `ruff` configurado en `[tool.ruff]` y añadido a `dev`.
- Formato normalizado con `ruff format` (`line-length = 110`): el código se escribió a mano con
  líneas algo más largas y la verificación de formato del CI fallaba en 10 archivos.

# Seguridad

## Cómo reportar una vulnerabilidad

No abras un issue público con detalles explotables. Usa
[GitHub Security Advisories](https://github.com/SantosRojas/notebooklm-mcp-pro/security/advisories/new)
o escribe a los mantenedores del repositorio indicando:

- versión afectada (`notebooklm-mcp-pro --version`);
- sistema operativo y transporte (`stdio` o `streamable-http`);
- pasos mínimos para reproducirlo;
- impacto esperado (lectura de archivos, ejecución, fuga de credenciales, denegación de servicio).

Confirmaremos la recepción y coordinaremos la divulgación. No prometemos un plazo fijo, pero tratamos
los informes de credenciales y de escritura fuera del workspace como prioritarios.

## Modelo de amenazas

Este servidor ejecuta operaciones en nombre del usuario sobre su cuenta de Google y sobre archivos
locales. Los límites de confianza son:

- **El agente MCP no es de confianza.** Puede estar influido por contenido de terceros (prompt
  injection). Por eso las herramientas de escritura no se registran en `readonly`, el borrado exige
  doble habilitación y título exacto, y el texto de las fuentes se marca `untrusted_content: true`.
- **El workspace sí es de confianza.** Por defecto el servidor puede leer y escribir en el directorio
  del proyecto donde se invoca. Para limitarlo o ampliarlo usa `NLM_WORKSPACE`, `NLM_ALLOWED_DIRS` y
  `NLM_MCP_ALLOW_OUTSIDE_WORKSPACE`. Revisa esa configuración antes de exponer el servidor.
- **`storage_state.json` es una credencial.** Equivale a la sesión de Google del usuario. No lo
  compartas, no lo subas al repositorio y protégelo con permisos del sistema operativo. En POSIX el
  servidor crea caché y auditoría con permisos privados; en Windows depende del perfil del usuario.
- **La API de NotebookLM no es oficial.** Puede cambiar sin aviso. Una actualización de
  `notebooklm-py` puede romper el adaptador; por eso la versión está acotada y las actualizaciones se
  revisan por separado.
- **El transporte HTTP exige autenticación fuera de loopback.** `--transport streamable-http` solo escucha
  en loopback por defecto. Con `--allow-remote` (o un `--host` no-loopback) el arranque **falla** si no hay
  un token Bearer en `NLM_MCP_AUTH_TOKEN`; `--insecure-no-auth` lo permite de forma explícita y solo emite
  un aviso. El token es un secreto: trátalo como una contraseña (no lo versiones, no lo imprimas).
  `NLM_MCP_ALLOWED_HOSTS`/`NLM_MCP_ALLOWED_ORIGINS` acotan las cabeceras `Host`/`Origin` admitidas
  (protección DNS rebinding); sin ellos, solo se acepta loopback. Aun con token, usa TLS: el token viaja
  en claro sobre HTTP.

## Qué NO es un problema de seguridad

- Que `readonly` no permita escribir en NotebookLM: es el comportamiento esperado.
- Que `export_markdown` no pueda escribir fuera del workspace sin `NLM_MCP_ALLOW_OUTSIDE_WORKSPACE=1`.
- Que `health_check` oculte rutas absolutas por defecto: se pueden mostrar con `NLM_MCP_EXPOSE_PATHS=1`.

## Versiones soportadas

Se corrigen vulnerabilidades en la última versión publicada. Al ser un proyecto en fase beta, no se
mantienen ramas de versiones anteriores.

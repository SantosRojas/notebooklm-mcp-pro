# Plan de skills para OpenCode: UI/UX, Clean Code y arquitectura profesional

> **Objetivo:** preparar OpenCode para crear y mantener software profesional: interfaces bien diseñadas, código limpio, arquitectura mantenible, componentes componibles, pruebas útiles y optimización basada en evidencia.
>
> **Contexto conocido:** `ub-mode` ya está instalado. No lo reinstales, reemplaces ni modifiques durante este trabajo.
>
> **Alcance:** instalación global para OpenCode, disponible en todos los proyectos, salvo que el usuario indique lo contrario.

---

## 1. Instrucciones para el agente que ejecutará este documento

Actúa como ingeniero de herramientas de desarrollo y responsable de la configuración de OpenCode.

1. Lee este documento completo antes de ejecutar comandos.
2. Comprueba el entorno y las skills ya instaladas. No asumas que una skill falta solo porque no aparece en una lista parcial.
3. Conserva `ub-mode` y todas las skills existentes. No sobrescribas directorios o archivos existentes.
4. Antes de instalar cada repositorio, inspecciona su `README`, el `SKILL.md`, la licencia y cualquier script ejecutable que incluya. No ejecutes scripts de instalación descargados sin revisar qué hacen.
5. Instala solo las skills de la sección **Instalación principal**. Las skills condicionales se instalan únicamente cuando el entorno o proyecto utiliza esa tecnología.
6. Instala para OpenCode y en ámbito global. No instales para otros agentes salvo petición explícita.
7. Si el instalador detecta una skill con el mismo ID o una carpeta existente, detente y compara ambas versiones. No uses `--force`, no sobrescribas ni elimines nada sin autorización.
8. Si un nombre de skill no coincide con el catálogo real del repositorio, consulta `--list` y la documentación actual. No inventes nombres ni continúes con un comando dudoso.
9. Ejecuta las verificaciones finales y reporta los comandos, rutas, versiones o commits conocidos, skills omitidas y errores reales. No afirmes que una skill está instalada sin comprobar su `SKILL.md` en una ruta que OpenCode descubra.
10. No cambies configuración global de OpenCode, permisos, agentes, modelos ni `AGENTS.md` como parte de la instalación, salvo que sea imprescindible y se explique antes.

La instalación de skills agrega instrucciones al agente; **no garantiza por sí sola** que el software generado sea correcto. Las pruebas, compiladores, linters, analizadores y controles de CI del proyecto siguen siendo obligatorios.

---

## 2. Preparación y diagnóstico

### 2.1 Comprobar versiones

En PowerShell:

```powershell
node --version
npm --version
opencode --version
```

La CLI `skills` requiere Node.js **22.20 o superior** según su documentación actual. Si la versión es inferior, informa el bloqueo y solicita autorización antes de actualizar Node.js.

### 2.2 Revisar skills existentes

```powershell
npx skills list
```

Comprueba también las ubicaciones que OpenCode descubre de forma nativa:

- Global: `~/.config/opencode/skills/`
- Global compatibles: `~/.agents/skills/` y `~/.claude/skills/`
- Proyecto: `.opencode/skills/`
- Proyecto compatibles: `.agents/skills/` y `.claude/skills/`

En Windows, `~` corresponde al directorio del usuario. La documentación de OpenCode es la referencia definitiva si alguna ruta difiere según la versión instalada.

Documentación: <https://opencode.ai/docs/skills/>

### 2.3 Elegir un único ámbito

Esta propuesta usa **global** para que las skills estén disponibles en todos los proyectos OpenCode. Para una skill exclusiva de un repositorio, usa instalación local en la raíz de ese proyecto y no la dupliques globalmente con el mismo ID.

---

## 3. Catálogo seleccionado

### 3.1 Diseño frontend y UI/UX

| Skill | Fuente | Para qué sirve | Uso |
|---|---|---|---|
| `frontend-design` | [anthropics/skills](https://github.com/anthropics/skills/tree/main/skills/frontend-design) | Dirección visual distintiva, tipografía, paleta, composición, jerarquía y crítica del diseño; evita interfaces genéricas. | General para interfaces web. |
| `ui-ux-pro-max` | [nextlevelbuilder/ui-ux-pro-max-skill](https://github.com/nextlevelbuilder/ui-ux-pro-max-skill) | Catálogo de estilos, paletas, tipografías, patrones UX y recomendaciones para distintos stacks. Incluye soporte para OpenCode y referencias para tecnologías web y móviles. | General; seleccionar recursos de acuerdo con el stack real. |
| `web-design-guidelines` | [vercel-labs/agent-skills](https://github.com/vercel-labs/agent-skills) | Auditoría de UI web: accesibilidad, navegación, formularios, foco, animación, tipografía, imágenes y rendimiento. | Solo interfaces web. |

**Recomendación:** instalar `frontend-design` y `ui-ux-pro-max` como base. Añadir `web-design-guidelines` para revisar interfaces web. No obligar a una app nativa Android a seguir reglas específicas de HTML/CSS.

### 3.2 Clean Code, SOLID y refactorización segura

| Skill | Fuente | Para qué sirve | Uso |
|---|---|---|---|
| `clean-code` | [patbaumgartner/clean-code-skill](https://github.com/patbaumgartner/clean-code-skill) | Reglas de Clean Code, catálogo de code smells, revisión priorizada y refactorización por pasos protegida por pruebas. Incluye guías de lenguaje para Rust, Kotlin, TypeScript/JavaScript, Python, Java, Go y C#. | General y especialmente útil para los lenguajes usados en los proyectos. |
| `debloat` | [sianachi/refactor_skills](https://github.com/sianachi/refactor_skills) | Reduce código innecesario preservando comportamiento. | Refactorización dirigida. |
| `optimize` | [sianachi/refactor_skills](https://github.com/sianachi/refactor_skills) | Busca costes que crecen con los datos: paginación, filtrado en backend, N+1, índices y procesamiento eficiente; exige medir las mejoras. | Backend, datos y rendimiento. |

`ub-mode` ya aporta disciplina de ingeniería y prácticas de calidad. Conserva esa skill; `clean-code` se añade por su catálogo concreto de olores de código y sus guías por lenguaje. Evita instalar además otros paquetes genéricos que repitan SOLID/TDD sin una necesidad clara.

### 3.3 Arquitectura Clean, Hexagonal y DDD

| Skill | Fuente | Para qué sirve | Uso |
|---|---|---|---|
| `architecture-patterns` | [wshobson/agents](https://github.com/wshobson/agents/tree/main/plugins/backend-development/skills/architecture-patterns) | Clean Architecture, Hexagonal Architecture (Ports & Adapters), Onion Architecture y patrones tácticos DDD: entidades, value objects, agregados, repositorios y eventos de dominio. | Principalmente backend. Adaptar ejemplos al lenguaje y framework del proyecto. |
| `architecture-and-design` | [danielteles/awesome-agent-skills](https://github.com/danielteles/awesome-agent-skills/tree/main/skills/architecture-and-design) | SOLID, Clean Code, límites de capas, organización por funcionalidades, adaptadores/repositorios, DDD y estrategia de pruebas para frontend TypeScript. | Solo proyectos TypeScript/frontend. |

**Regla de arquitectura:** no introducir Clean/Hexagonal, DDD, repositorios, interfaces, capas o microservicios por moda. El agente debe inspeccionar el código existente, los límites reales del dominio y los requisitos de cambio/testabilidad. Aplicar el patrón más simple que resuelva el problema.

### 3.4 Composición y APIs de componentes

| Skill | Fuente | Para qué sirve | Uso |
|---|---|---|---|
| `vercel-composition-patterns` | [vercel-labs/agent-skills](https://github.com/vercel-labs/agent-skills) | Composición React, Compound Components, elevación de estado, Context y reducción de proliferación de props booleanas. | React; no aplicar literalmente a Vue, Angular, Kotlin o Rust. |
| `component-api-design` | [danielteles/awesome-agent-skills](https://github.com/danielteles/awesome-agent-skills/tree/main/skills/component-api-design) | Contratos públicos estables de componentes, slots, composición, componentes controlados/no controlados y Compound Components. | Componentes frontend reutilizables; principalmente TypeScript. |

### 3.5 Pruebas y rendimiento frontend

| Skill | Fuente | Para qué sirve | Uso |
|---|---|---|---|
| `test-quality` | [danielteles/awesome-agent-skills](https://github.com/danielteles/awesome-agent-skills/tree/main/skills/test-quality) | Calidad de pruebas: comportamiento, aserciones significativas, determinismo, fixtures y mocks justificados. | TypeScript/frontend. |
| `e2e-testing` | [danielteles/awesome-agent-skills](https://github.com/danielteles/awesome-agent-skills/tree/main/skills/e2e-testing) | Pruebas E2E con Playwright/Cypress, selectores accesibles, aislamiento de datos, esperas fiables y análisis de flakiness. | Aplicaciones web. |
| `vercel-react-best-practices` | [vercel-labs/agent-skills](https://github.com/vercel-labs/agent-skills) | Rendimiento React/Next.js: waterfalls, bundle, renderizado servidor/cliente, data fetching y re-renderizados. | Solo React/Next.js. |

### 3.6 Skills opcionales; no instalar en la primera pasada

- **Impeccable:** <https://github.com/pbakaus/impeccable>. Alternativa potente para criticar y pulir interfaces existentes. Se solapa parcialmente con `frontend-design` y `ui-ux-pro-max`; probar después, no instalar las tres sin evaluar duplicaciones.
- **Improve Codebase Architecture:** <https://github.com/mattpocock/skills/tree/main>. Útil para investigar módulos superficiales y oportunidades de profundización arquitectónica. Su flujo menciona herramientas de subagentes específicas de Claude; probar compatibilidad real con OpenCode antes de adoptarla.
- **Solid Skills:** <https://github.com/ramziddin/solid-skills>. Contiene SOLID, TDD y Clean Architecture, pero está orientada principalmente a TypeScript/NestJS y puede duplicar `ub-mode` y `clean-code`. No instalar por defecto.

---

## 4. Instalación principal para OpenCode

Usar `npx skills add` de forma explícita para OpenCode y ámbito global. El instalador puede solicitar confirmación; revisar el destino antes de aceptarlo.

### 4.1 Instalar Clean Code multi-lenguaje

```powershell
npx skills add patbaumgartner/clean-code-skill --skill clean-code -a opencode -g
```

Revisar que el paquete instale la carpeta completa, incluyendo `references/` y las guías de lenguaje. No copiar solamente `SKILL.md` si el skill referencia archivos complementarios.

### 4.2 Instalar arquitectura backend

```powershell
npx skills add wshobson/agents --skill architecture-patterns -a opencode -g
```

Leer los ejemplos y referencias. La skill tiene ejemplos backend que pueden estar escritos en Python; traducir los principios, no copiar estructuras específicas sin evaluar el lenguaje del proyecto.

### 4.3 Instalar diseño visual

```powershell
npx skills add anthropics/skills --skill frontend-design -a opencode -g
```

### 4.4 Instalar UI/UX Pro Max

La skill dispone de CLI propio y declara soporte para OpenCode:

```powershell
npm install -g ui-ux-pro-max-cli
uipro init --ai opencode --global --dry-run
```

Revisa el resultado del `dry-run`. Si el destino y los archivos son correctos:

```powershell
uipro init --ai opencode --global
```

Comprueba Python 3 si se va a utilizar su script de búsqueda de recursos:

```powershell
python --version
```

Documentación e instalación oficial: <https://github.com/nextlevelbuilder/ui-ux-pro-max-skill>

### 4.5 Instalar auditoría de diseño web

```powershell
npx skills add vercel-labs/agent-skills --skill web-design-guidelines -a opencode -g
```

### 4.6 Instalar refactorización y optimización basada en datos

Primero consulta el catálogo para confirmar los IDs actuales:

```powershell
npx skills add sianachi/refactor_skills --list
```

Si el catálogo confirma los nombres `debloat` y `optimize`, instala:

```powershell
npx skills add sianachi/refactor_skills --skill debloat --skill optimize -a opencode -g
```

---

## 5. Instalación condicional por tecnología

No instalar estas skills globalmente hasta confirmar que se usan esos stacks en los proyectos habituales. Pueden instalarse globalmente si se trabaja con ellos con frecuencia; de lo contrario, instalarlas localmente en cada repositorio.

### 5.1 Proyectos TypeScript

```powershell
npx skills add danielteles/awesome-agent-skills --skill core-typescript --skill architecture-and-design --skill component-api-design --skill test-quality --skill e2e-testing -a opencode -g
```

La colección explica explícitamente las dependencias entre sus skills. Para cualquier proyecto TypeScript, `core-typescript` es la base; añade únicamente las demás que correspondan al trabajo.

### 5.2 Proyectos React / Next.js

Primero consulta los IDs disponibles:

```powershell
npx skills add vercel-labs/agent-skills --list
```

Después instala las skills de composición y rendimiento usando los IDs que publique el catálogo actual. Los IDs conocidos en el catálogo actual son:

```powershell
npx skills add vercel-labs/agent-skills --skill vercel-composition-patterns --skill vercel-react-best-practices -a opencode -g
```

Estas skills son específicas de React/Next.js. No usarlas como reglas universales para otras tecnologías.

### 5.3 Vue o Angular

En proyectos Vue o Angular, utilizar la skill específica de framework que ofrece `danielteles/awesome-agent-skills`, junto con `core-typescript` y `architecture-and-design`. Consulta primero su catálogo:

```powershell
npx skills add danielteles/awesome-agent-skills --list
```

Instala solo `vue` o `angular`, según corresponda. No instales a la vez los tres frameworks.

### 5.4 Android / Kotlin / Jetpack Compose

- Aprovechar `clean-code` por su guía Kotlin.
- Utilizar `ui-ux-pro-max` como apoyo de diseño, adaptando sus recomendaciones a Material 3 y Jetpack Compose.
- Utilizar `architecture-patterns` como referencia conceptual para límites de dominio, casos de uso y adaptadores, sin copiar ejemplos Python.
- No aplicar `vercel-composition-patterns`: sus ejemplos y reglas son de React. En Compose, aplicar composición idiomática de funciones, state hoisting, modifiers y slots de Compose.

### 5.5 Rust

- Aprovechar `clean-code` por su guía Rust.
- Aplicar `architecture-patterns` cuando existan límites de dominio e infraestructura que justifiquen puertos/adaptadores.
- Seguir convenciones idiomáticas de Rust y las herramientas del proyecto (`cargo fmt`, `cargo clippy`, pruebas, auditoría de dependencias cuando aplique).

---

## 6. Política de selección de skills

El agente no debe cargar todas las skills en cada tarea. Debe seleccionar las relevantes según el repositorio y el cambio.

| Tipo de tarea | Skills que deben considerarse |
|---|---|
| Nueva pantalla o experiencia web | `frontend-design`, `ui-ux-pro-max`, `web-design-guidelines`; más la skill del framework. |
| Auditoría/rediseño de UI web existente | `web-design-guidelines`, `frontend-design`, `ui-ux-pro-max`; considerar Impeccable en una segunda fase. |
| Nueva funcionalidad backend | `ub-mode`, `clean-code`, `architecture-patterns` si la complejidad lo justifica. |
| Refactorización sin cambio funcional | `ub-mode`, `clean-code`, `debloat`; pruebas de caracterización y regresión antes y después. |
| Optimización de consultas o procesamiento de grandes volúmenes | `ub-mode`, `clean-code`, `optimize`; medir antes/después. |
| Diseño de módulos o límites de dominio | `architecture-patterns`; `architecture-and-design` solo si es TypeScript/frontend. |
| Componentes React reutilizables | `vercel-composition-patterns`, `component-api-design`, `vercel-react-best-practices`. |
| Pruebas automatizadas TypeScript | `test-quality`; añadir `e2e-testing` para Playwright/Cypress. |
| Android/Kotlin/Compose | `clean-code`, `ui-ux-pro-max` y principios de arquitectura adaptados a Android; nunca reglas React como si fueran Compose. |
| Rust | `clean-code`, `ub-mode`; `architecture-patterns` solo cuando sea aplicable. |

**Prioridad en caso de conflicto:** reglas reales del repositorio, contratos públicos y requisitos del usuario primero; después convenciones idiomáticas del lenguaje/framework; luego principios de arquitectura y Clean Code. No seguir ciegamente una recomendación genérica que empeore el diseño existente.

---

## 7. Estándares de ingeniería que debe aplicar el agente

Estas reglas deben servir como contrato de trabajo. No hace falta copiar el contenido completo de cada skill dentro de `AGENTS.md`; las skills se cargan bajo demanda.

### 7.1 Antes de implementar

1. Inspeccionar estructura, lenguaje, framework, dependencias, convenciones y pruebas existentes.
2. Identificar el comportamiento actual y los contratos que no deben romperse.
3. Entender el dominio y las reglas de negocio antes de elegir clases, capas o patrones.
4. Determinar límites entre dominio, aplicación, infraestructura y presentación, solo cuando existan responsabilidades distintas.
5. Proponer una solución proporcional: evitar sobreingeniería, abstracciones especulativas y migraciones no solicitadas.
6. Identificar los casos de prueba que demuestran el comportamiento esperado.

### 7.2 Clean Code y diseño

- Nombres precisos y términos consistentes con el dominio.
- Funciones, módulos y componentes con responsabilidades coherentes.
- Preferir claridad y localidad antes que abstracciones innecesarias.
- Eliminar duplicación real, no crear frameworks internos por cada repetición trivial.
- Mantener errores explícitos; no ocultar excepciones ni fallos.
- Evitar estado global y efectos secundarios no controlados.
- Aplicar SOLID como heurística de diseño, no como obligación de crear interfaces para todo.
- Seguir las convenciones idiomáticas del lenguaje; no traducir patrones de TypeScript literalmente a Rust o Kotlin.

### 7.3 Arquitectura

- Las dependencias de negocio no deben apuntar hacia frameworks, bases de datos o servicios externos.
- Encapsular integraciones externas tras puertos/adaptadores cuando ello reduzca acoplamiento y facilite pruebas.
- Mantener las reglas de negocio independientes de detalles de transporte y persistencia cuando el dominio lo amerite.
- Usar repositorios para abstraer necesidades de persistencia, no como envoltorios triviales de cada tabla.
- Aplicar DDD cuando exista complejidad de dominio real; no inventar agregados, bounded contexts o eventos para CRUD simple.
- Documentar decisiones arquitectónicas relevantes y sus alternativas mediante ADR cuando el proyecto lo amerite.

### 7.4 Composición de UI

- Definir tokens, jerarquía visual, layout y estados de interacción antes de extender componentes.
- Preferir composición sobre componentes con muchas props booleanas.
- Reutilizar componentes cuando exista una abstracción estable, no solo para reducir líneas.
- Diseñar estados de carga, vacío, error, éxito y deshabilitado.
- Considerar accesibilidad, teclado, contraste, responsive y movimiento reducido.
- En React, evaluar Compound Components, Context y state lifting; en Jetpack Compose, aplicar patrones idiomáticos de Compose.

### 7.5 Refactorización segura

1. Establecer pruebas existentes y añadir pruebas de caracterización si el comportamiento no está protegido.
2. Ejecutar la suite antes de editar y registrar el resultado.
3. Refactorizar un olor o responsabilidad por vez, en lotes pequeños.
4. No cambiar comportamiento y estructura en el mismo paso, salvo necesidad justificada.
5. Ejecutar pruebas relevantes tras cada lote.
6. Revisar diff, compatibilidad, migraciones y contratos externos.
7. Informar riesgos o zonas sin cobertura; nunca declarar equivalencia funcional sin evidencia.

### 7.6 Optimización

- Medir antes de optimizar: tiempos, memoria, I/O, consultas, tamaño de bundle o métricas pertinentes.
- Localizar el cuello de botella real; no optimizar por intuición.
- Evaluar complejidad algorítmica, N+1, paginación, filtrado, serialización, concurrencia y uso de recursos según el caso.
- Mantener legibilidad y seguridad; una mejora microbenchmark no justifica degradar la arquitectura sin beneficio relevante.
- Medir de nuevo y documentar evidencia antes/después.

### 7.7 Quality gates antes de entregar

Ejecutar los controles disponibles y pertinentes al stack:

- Formatter y linter.
- Type checker o compilación.
- Pruebas unitarias e integración.
- Pruebas E2E cuando aplique.
- Build de producción.
- Revisión de seguridad y dependencias para cambios sensibles.
- Revisión del diff para detectar cambios no relacionados.

Reportar los comandos ejecutados y sus resultados reales. Nunca afirmar que una prueba, compilación o auditoría pasó si no se ejecutó.

---

## 8. Verificación posterior a la instalación

### 8.1 Listar skills

```powershell
npx skills list
```

### 8.2 Comprobar archivos en las rutas de OpenCode

Verifica que las skills tienen un `SKILL.md` y, cuando corresponda, sus directorios `references/`, `rules/` o `scripts/`. Para el ámbito global, comprueba `~/.config/opencode/skills/` y las ubicaciones compatibles que haya elegido el instalador.

### 8.3 Reiniciar OpenCode

Cierra y vuelve a abrir OpenCode para que vuelva a descubrir las skills instaladas.

### 8.4 Prueba de descubrimiento sin modificar proyectos

En una sesión nueva de OpenCode, pedir:

```text
No modifiques ningún archivo.

1. Enumera las skills que OpenCode detecta.
2. Confirma sus IDs exactos y rutas de origen.
3. Explica cuándo usarías ub-mode, clean-code, architecture-patterns,
   frontend-design, ui-ux-pro-max y las skills condicionales de React/TypeScript.
4. Distingue cuáles son generales y cuáles dependen del lenguaje o framework.
5. Indica cualquier skill que no se haya podido cargar y la causa.
```

### 8.5 Prueba de selección por escenarios

Solicitar al agente que explique qué skills cargaría (sin editar archivos) para:

- Crear una API en Rust con dominio, persistencia SQL y pruebas.
- Refactorizar un módulo Kotlin/Jetpack Compose conservando comportamiento.
- Rediseñar un dashboard React con accesibilidad y rendimiento.
- Investigar una consulta SQL lenta con crecimiento de volumen.

La selección debe ser contextual. Si recomienda patrones React para Compose o skills TypeScript para Rust, corregir la política de selección.

---

## 9. Resultado esperado y reporte final del agente

Al terminar, entrega un resumen con:

1. Skills instaladas correctamente y sus IDs.
2. Ruta global efectiva de cada skill.
3. Skills ya existentes que se conservaron, especialmente `ub-mode`.
4. Skills condicionales omitidas y el motivo.
5. Skills que no se instalaron por colisión, incompatibilidad o falta de confianza.
6. Resultado de `npx skills list` y prueba de descubrimiento de OpenCode.
7. Comandos ejecutados y cualquier error real.
8. Recomendaciones para mantenerlas actualizadas sin sobrescribir personalizaciones.

No borres ni reemplaces skills existentes al finalizar.

---

## 10. Fuentes oficiales y repositorios

### OpenCode y formato de skills

- [OpenCode: Skills](https://opencode.ai/docs/skills/)
- [Vercel Labs: Skills CLI](https://github.com/vercel-labs/skills)

### UI/UX y frontend

- [Anthropic: frontend-design](https://github.com/anthropics/skills/tree/main/skills/frontend-design)
- [UI/UX Pro Max](https://github.com/nextlevelbuilder/ui-ux-pro-max-skill)
- [Vercel: Agent Skills](https://github.com/vercel-labs/agent-skills)
- [Impeccable — alternativa opcional](https://github.com/pbakaus/impeccable)

### Clean Code y arquitectura

- [Clean Code multi-lenguaje](https://github.com/patbaumgartner/clean-code-skill)
- [wshobson: Architecture Patterns](https://github.com/wshobson/agents/tree/main/plugins/backend-development/skills/architecture-patterns)
- [danielteles: Awesome Agent Skills](https://github.com/danielteles/awesome-agent-skills)
- [Sianachi: Refactor Skills](https://github.com/sianachi/refactor_skills)
- [Matt Pocock: Skills — Improve Codebase Architecture](https://github.com/mattpocock/skills)

---

**Criterio final:** el objetivo no es tener el mayor número de skills instaladas. Es lograr que OpenCode seleccione las instrucciones correctas, respete la tecnología del proyecto, preserve el comportamiento existente y demuestre la calidad del resultado mediante pruebas y mediciones.

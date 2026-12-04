# Skills disponibles en este proyecto

Reglas del proyecto: `CLAUDE.md` en la raíz. Aquí va qué skill usar y cuándo. Marcar ★ las que de verdad se usan; quitar las que nunca sirven.

## Fuentes de reglas que ya se cargan solas
| Fuente | Dónde | Qué impone |
|---|---|---|
| CLAUDE.md global | `~/.claude/CLAUDE.md` | `/graphify` usa la skill graphify |
| CLAUDE.md del proyecto | `./CLAUDE.md` | ciclo por caso de uso, BD, entorno |
| Ponytail (hook) | plugin ponytail | cambio mínimo completo, `shortcut:` en atajos |
| Superpowers (hook) | plugin superpowers | revisar skills antes de actuar |
| claude-mem (hook) | plugin claude-mem | `work_state_write` como lista de tareas |

## Skills útiles para GuayacanERP
| Skill | Cuándo usarla |
|---|---|
| ★ `ponytail:ponytail` | siempre activa: el cambio más pequeño que resuelve todo |
| ★ `superpowers:test-driven-development` | cada caso de uso: pruebas primero (422, 403, e2e) |
| ★ `superpowers:verification-before-completion` | antes de decir "listo" o hacer commit |
| ★ `superpowers:systematic-debugging` | una prueba falla o algo no cuadra |
| ★ `claude-mem:mem-search` | "¿cómo lo hicimos en ADO-xx?" |
| ★ `document-skills:xlsx` | actualizar el libro de trazabilidad |
| `superpowers:brainstorming` | casos con reglas de negocio nuevas o ambiguas |
| `claude-mem:make-plan` / `claude-mem:do` | casos grandes de varias fases |
| `claude-mem:handoff` | sesión larga o cerrar el día |
| `ponytail:ponytail-review` / `code-review` | revisar el commit de un caso |
| `ponytail:ponytail-debt` | listar los `shortcut:` pendientes |
| `ponytail:ponytail-audit` | auditoría del repo completo |
| `simplify` | limpiar un cambio ya hecho |
| `security-review` | permisos, RLS, rutas públicas, pasarela |
| `example-skills:webapp-testing` | probar pantallas Angular con Playwright |
| `frontend-design:frontend-design` | pantallas nuevas del frontend |
| `graphify` | preguntas de arquitectura o relaciones entre archivos |
| `anthropic-skills:proyecto-final-guayacanerp` | entregables del proyecto final |
| `document-skills:docx` / `pdf` / `pptx` | manuales y entregables |
| `anatomy` (local, `.agents/skills/anatomy`) | figuras isométricas para la documentación |

Skill nueva propuesta por Claude: anotarla primero en la Bitácora y luego instalarla o usarla (ver `CLAUDE.md`, "Cómo cambian estas reglas").

## Problemas detectados
- Resuelto: `.claude/skills/anatomy` es un enlace relativo a `../../.agents/skills/anatomy`. En Windows, quien clone el repo necesita el Modo de desarrollador y `git config core.symlinks true`; si no, el enlace llega como un archivo de texto.

## Bitácora de mejoras
- 2026-12-04: primera versión del inventario.
- 2026-12-04: `.agents/` (27 MB, la skill anatomy completa con ejemplos) y `skills-lock.json` versionados en git.
- 2026-12-04: borrado el enlace roto `.claude/skills/anatomy`. Rehacerlo hacia `../../.agents/skills/anatomy` falló: "Se necesitan privilegios de administrador". Pendiente: decisión del usuario.
- 2026-12-04: el usuario activó el Modo de desarrollador. Enlace rehecho (relativo) y `core.symlinks=true` en este clon; `SKILL.md` se lee a través del enlace. Verificado: Claude Code detectó y cargó `anatomy` en la misma sesión, sin reiniciar.
- 2026-12-04: CI en verde por primera vez (run 47393856705). Los 5 jobs pasan: v5, v4 y adopción "TODAS LAS PRUEBAS PASARON"; backend con 195 pasan y 158 se saltan; frontend 6/6; agentes 2; iot 1. Commits:
  - `51dbcc3` ci: `.github/` en la raíz, `working-directory: guayacan-erp` y caché de pip.
  - `0589cfc` test: Nómina con periodo fijo (octubre de 2026) y cronograma relativo; desaparecen las 24 fallas.
  - `21b9a8c` test: v5 fija `timezone = America/Bogota` (el CI corre en UTC).
  - `892ad2f` test: la mora de v4 salta el trigger de la factura inmutable solo en esa línea (decisión del usuario).
  - `10d1c29` ci: espera a PostgreSQL por TCP (el servidor temporal de la inicialización cortaba la carga).
- 2026-12-04: acciones del CI a versiones con Node 24 (Node 20 está retirado en GitHub): `checkout@v5`, `setup-python@v6`, `setup-node@v5`.
- 2026-12-04: `test_pro_02_ignora_registrado_por_del_cliente` (seguridad: nadie registra a nombre de otro) se saltaba en el CI porque la base nueva trae un solo usuario. Ahora la prueba crea al otro usuario. `resultado_pruebas_v5.log` se deja igual: sus 305 OK vuelven a ser ciertos y lo lee `excel_diccionario.py`.
- 2026-12-04: `gh` ya tiene sesión (cuenta ivan-malaver). Con eso se leen los logs del CI: `gh run view <id> --log-failed`. Skill útil para vigilar el CI: `claude-mem:babysit`.

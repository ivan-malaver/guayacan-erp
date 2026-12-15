# Reglas del proyecto GuayacanERP v5.2

Claude carga este archivo en cada sesión. Mantenerlo corto: una regla por línea, con el porqué cuando no es obvio.
Inventario de skills: `.claude/SKILLS.md`. Cambios a estas reglas: anotar en la Bitácora al final.

## Forma de trabajo
- Responder en español. Código, nombres y mensajes de commit también en español, como el resto del repo.
- Cambio mínimo completo (modo ponytail): nada de opciones, capas o código "para después" que nadie pidió.
- Si una regla de negocio es ambigua, preguntar antes de implementar (ej. ADO-14: el usuario confirmó las reglas de cesión).
- Arreglos no relacionados van en su propio commit (ej. zona horaria 00a9f18 separado de ADO-12).
- Atajos con límite conocido llevan comentario `shortcut: <límite>, <cuándo mejorarlo>`.

## Cómo cambian estas reglas
- Toda regla o skill nueva que proponga Claude se anota primero en la Bitácora del archivo que corresponda (este o `.claude/SKILLS.md`) y solo después se aplica.
- Si una regla choca con otra (de este archivo, de `~/.claude/CLAUDE.md` o de un plugin), Claude pregunta al usuario antes de decidir cuál manda.

## Ciclo por caso de uso (ADO-xx, VTA-xx, PRO-xx, ...)
1. Leer antes: spec del caso, stub del servicio y triggers/funciones SQL que ya existen. Muchas reglas ya viven en la base.
2. Lógica en `services.py`; la vista queda delgada (`perform_create`/acción). Reglas duras en PostgreSQL (triggers, funciones).
3. Cada acción sensible tiene su propio permiso, sembrado en una migración nueva con sus roles.
   - CRUD que todos leen y pocos escriben: `EscribeConPermiso` + `permiso_escritura` (`guayacan/permisos.py`).
   - Ninguna vista CRUD escribe solo con tener sesión: `EscribeConPermiso`, o `http_method_names` de solo lectura si la tabla la llena la base. La sincronización (NUC-05) hereda ese permiso.
   - Los serializers heredan `ModeloSerializer`: lo que la base llena (db_default) ya no es obligatorio; no usar `extra_kwargs` para eso.
4. Pruebas mínimas por caso: flujo principal, alternos, estado inválido → 422, PATCH sobre algo que no es borrador → 422, sin permiso → 403, y una prueba de punta a punta.
5. Si el caso entrega algo a otro caso, publicar el evento (ej. `comercial.pedido_entregado` para VTA-06).
6. Suite verde antes del commit (`pytest` del backend + `ruff`). Nunca afirmar "pasa" sin haber visto la salida.
7. Documentar: README del módulo (endpoints, permiso, pendientes) y marcar el caso en el libro de trazabilidad (xlsx).
8. Un commit por caso: `Módulo: caso XXX-NN (descripción corta)`, luego push.
9. Guardar el estado en claude-mem (`work_state_write`, lista `casos-de-uso-backend`).

## Base de datos
- Migraciones numeradas en orden; aplicar a la base local `guayacan` antes de probar.
- Vistas nuevas con `security_invoker` (las vigila `test_vistas_por_finca.py`): cada finca ve solo lo suyo (RLS).
- Decisiones que exigen persona: `nucleo.exigir_persona` rechaza decisiones de agente.
- Zona horaria: `contexto.fijar` fija `TimeZone=America/Bogota` por transacción; las pruebas también.

## Entorno (Windows)
- Settings de Django separados: base, dev, prod, test.
- Frontend Angular 20 en `guayacan-erp/frontend`; `npm test` necesita `CHROME_BIN=C:/Program Files/Google/Chrome/Application/chrome.exe`.
- openpyxl: instalar por sesión con `pip install --target <scratchpad>/pylib openpyxl` y `PYTHONPATH`.

## CI y baterías SQL
- CI en GitHub Actions (`.github/` en la raíz). Después de cada push: `gh run watch`; si falla, `gh run view <id> --log-failed`.
- Las baterías SQL deben pasar en UTC y en inglés, como en el CI. En local: `PGTZ=UTC PGOPTIONS="-c lc_messages=C"`, sobre una base nueva.
- Datos de prueba sin fechas que choquen con `current_date`: fechas fijas o relativas, nunca mezcladas sobre los mismos datos.

## Bitácora de mejoras
- 2026-12-04: primera versión, sacada del historial de casos ADO, VTA, PRO, AGD y PER.
- 2026-12-04: añadida la sección "Cómo cambian estas reglas" (primero bitácora, luego aplicar; conflictos se preguntan). Pedido del usuario.
- 2026-12-04: `.agents/` y `skills-lock.json` pasan a git para que el entorno sea reproducible.
- 2026-12-09: dos reglas en "Ciclo por caso de uso" (paso 3): escribir con permiso usa `EscribeConPermiso` de `guayacan/permisos.py`; los serializers heredan `ModeloSerializer` y no se sueltan campos con `extra_kwargs` (38053a1).
- 2026-12-15: regla nueva en el paso 3: ninguna vista CRUD escribe solo con tener sesión. Salió de hallar que cualquier usuario podía darse el rol administrador (0cc02bb) y que la sincronización se saltaba los permisos (ae6557c).
- 2026-12-04: resueltos los pendientes de Nómina y CI (CI en verde, run 47393856705). La sección "Pendientes conocidos" pasa a ser "CI y baterías SQL", con 3 reglas que salieron de los fallos de hoy: zona horaria, idioma de los mensajes y fechas que chocan.

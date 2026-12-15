# Modelo R: última intervención funcional e integración preparada (2026-11-30)

**Alcance de esta versión:**
- definiciones de negocio;
- jerarquía contable;
- corrección de F03, F06, F09 y F16;
- transición de Zilliz;
- seguridad de las pruebas;
- MCP;
- validación acotada;
- secuencia exacta de integración.

Sustituye a `INFORME_INTEGRACION_MODELO_R_v1.md` (misma fecha, antes de estas correcciones), que se conserva.

**Qué no se hizo:**
- no se entrenó ningún modelo;
- no se repitió el benchmark de 350;
- no se modificaron datos productivos ni permisos;
- no hubo escrituras en Zilliz;
- no hubo commits, push, merge en la rama ni despliegues;
- nada se activó en producción.

**Costo de OpenAI de esta intervención:**
- unas 70 llamadas: 26 preguntas de validación, 6 repeticiones, 5 consultas por MCP y 3 de seguridad, cada una con interpretación y explicación;
- ≈ US$ 0,04–0,06. El servicio no registra el uso por llamada; el importe exacto está en el panel de OpenAI.

## 1. Definiciones empresariales (verificadas en el ERP antes de implementar)

**Ciclo real del ERP:**
- `POST /api/sales` (`app/api/sales/route.ts`) cobra un pedido: emite `sales_invoice` con `status 'Issued'`, registra `sales_payment` y pasa `sales_order` a `'Closed'`.
- `app/api/orders/route.ts` llama «activos» a los pedidos que no están `Closed` ni `Cancelled`.

**En los datos (solo lectura):**
- 141 `Closed`, 21 `Received` y 7 `Cancelled`;
- 0 pedidos cerrados sin comprobante y 0 pedidos con más de un comprobante;
- en noviembre, Σ ítems de los pedidos cerrados = Σ comprobantes = Σ cobros = S/ 5 918,90.

| Magnitud | Definición implementada | Fuente de verdad |
|---|---|---|
| **Ventas realizadas** (lo vendido) | `order_item` de pedidos `Closed`, por `ordered_at` | Tu decisión; coincide con el cobro del ERP |
| **Pedidos registrados** (importes) | Pedidos sin `Cancelled` | Tu decisión; `business_rules_v2: pedidos_importes` |
| **Pedidos pendientes** | `status NOT IN ('Closed', 'Cancelled')` | Filtro «activos» del ERP |
| **Facturación** | `sales_invoice` `'Issued'`, por `issued_at` | Sin cambios |
| **Cobros** | `sales_payment.amount`, por `paid_at` | Sin cambios |
| **Ingresos contables** | 70 − 709 − 74 de asientos registrados (ruta de métricas) | Sin cambios |

**Contradicciones documentadas** (no se cambió ninguna convención del ERP):

1. **Facturación parcial en `develop`.**
   - `origin/develop` añade `order_item.billed_quantity` y `sales_invoice_item`: un pedido puede facturarse en varias partes y solo pasa a `Closed` cuando está **completamente** facturado (`lib/services/sales/sales.service.ts`).
   - Tras integrar `develop`, «vendido = pedidos `Closed`» **no contará** las partes ya facturadas y cobradas de un pedido abierto.
   - Hoy no hay ningún caso, pero cuando se use esa función la definición más fiel sería la basada en comprobantes o `sales_invoice_item`. **Es una decisión tuya pendiente.**
2. **Fecha de la venta.** Las ventas realizadas se fechan por el pedido (`ordered_at`) y la facturación por la emisión (`issued_at`). 46 comprobantes se emitieron un día distinto al del pedido, así que en los cambios de mes ambas cifras pueden diferir.
3. **Libro Mayor frente a Modelo R:**
   - el Libro Mayor del ERP no filtra `journal_entry.status` (hay 1 asiento no registrado) y muestra el saldo corrido como debe − haber para todas las cuentas;
   - Modelo R usa solo asientos registrados y el signo según la naturaleza de la cuenta (acreedoras: haber − debe), como su Estado de Resultados.
4. **Árbol del catálogo frente al PCGE:**
   - el ERP cuelga 101 de «1» (no de «10») y 4017 de «4» (no de 401);
   - hay 4 cuentas de prueba sin padre (401001, 409001, 509001, 609001).

## 2. Jerarquía contable (`AI_ROBUST=jerarquia`)

| Pregunta | Cálculo |
|---|---|
| «Saldo de la cuenta 101» | **Consolidado**: 101 y todas sus descendientes por `parent_id`, como el Libro Mayor del ERP (`app/api/general-ledger/route.ts`) |
| «Saldo de la divisionaria 1011» | Esa divisionaria y sus descendientes |
| «Movimientos registrados directamente en la cuenta 101», «sin divisionarias» | Solo la propia cuenta |

**Cómo funciona:**
- Ruta de métricas (plantillas deterministas, sin LLM para el SQL). El catálogo de candidatas se lee con `LIKE 'código%'` y el subárbol se filtra en Python por `parent_id`.
- **Sin duplicados:** cada movimiento está en una sola cuenta.
- **Naturaleza:** según el elemento (deudoras debe − haber, acreedoras haber − debe). Se muestra el desglose por cuenta y una nota que indica qué cuentas se consolidaron.
- **1-2 dígitos:** sigue el prefijo del PCGE existente, porque el árbol del ERP no sirve en ese nivel.

## 3. Observaciones funcionales corregidas (soluciones generales)

| Caso | Causa | Solución (opción de `AI_ROBUST`) | Resultado |
|---|---|---|---|
| **F03** importe vendido por canal | XiYanSQL filtró `<> 'Cancelled'`; el corpus decía que los no anulados «cuentan como venta» | `pedidos`: `order_state_intent` clasifica la pregunta (realizadas, registrados o pendientes); el filtro de estado del pedido que la contradiga **se sustituye**. Corpus v2.1.2 corregido | Mesa 3 320,50 / Llevar 2 598,40 = referencia (filas idénticas) |
| **F06** unidades que salieron por ventas | Se usó la familia de platos vendidos | `inventario`: con palabras de **movimiento** (salidas, entradas, kardex) y un motivo reconocible, la pregunta va al kardex (`inventory_movement`). Sin motivo, todo sigue igual | Filas idénticas a la referencia del kardex |
| **F09** saldo de la cuenta 101 | Cuenta exacta | `jerarquia` (§2) | -S/ 1 042,69 (101 + 1011) = referencia |
| **F16** pronóstico | Respondía con otro período (SQL hasta 2027) | `pronosticos`: «no hago pronósticos» y se ofrecen datos históricos, sin llamar a ningún modelo. `periodos`: el SQL no puede usar fechas fuera del período del plan (si lo hace, reintento con pista y, si persiste, no se ejecuta) | `no_resoluble` con la explicación; 0 llamadas |

**Activación:** las cinco opciones nuevas forman el componente `definiciones` del perfil final. Cada una se puede retirar por separado.

## 4. Zilliz

Detalle en `rag_actualizacion/PLAN_ACTUALIZACION_ZILLIZ_FINAL.md`; sin escrituras.

- **Documentación corregida:** `erp_ai_rag_v2` es la colección en uso y está al día; `erp_ai_rag_v1` está obsoleta. Lo dicen `PROCEDIMIENTO_MILVUS_ZILLIZ.md`, `docs/modelo_r/.../05_rag.md` y el plan.
- **Sin valor por defecto:** con `AI_RAG_MODE=milvus`, si falta `AI_RAG_MILVUS_COLLECTION` el servicio **no arranca**. Ya no puede usarse `erp_ai_rag_v1` por omisión. Hay una prueba nueva, y las 3 pruebas antiguas que dependían del valor por defecto declaran ahora `erp_ai_rag_v2`.
- **Procedimiento exacto** tras integrar `develop` (ensayado en el worktree): regenerar los metadatos hace pasar `test_schema_metadata` y da la huella `b90c3966…`, la prevista.
- **Pares verificados sin red** (`scripts/rag/verificar_par_rag.py`):

  | Par | ¿Arranca? |
  |---|---|
  | Actual | Sí |
  | Solo con los metadatos nuevos | No (fallo seguro) |
  | Nuevo (colección y huella nuevas) | Sí |
  | Reversión al par actual | Sí |

- **Las colecciones existentes se conservan** durante la transición.
- **Impacto:** con `jerarquia`, las preguntas de saldo con código de cuenta ya no usan Milvus.

## 5. Seguridad de las pruebas

Detalle en `SEGURIDAD_PRUEBAS_ERP.md`.

- **Origen de los efectos:**
  - `test/module-settings.test.ts` escribió `data/restaurant-config.json`;
  - `test/document-lookup-s3.test.ts` generó 23 PDFs e imágenes al usar el servicio S3 real sin simularlo. **Con credenciales de AWS intentaría subirlos al bucket real.**
- **La restauración no borró cambios previos:** el archivo no figuraba como modificado ni en el `git status` del inicio ni en el inventario hecho antes de la ejecución, y su hora de modificación coincide con la prueba.
- **Desde entonces:**
  - solo se ejecutan `lib/ai-assistant` (5 archivos, sin escrituras) en la rama y `test/unit/ai-assistant` en el worktree aislado;
  - las pruebas de riesgo quedan excluidas;
  - las copias de pruebas del respaldo se guardan como `.respaldo` para que vitest no las recoja.

## 6. MCP

- **`presentacion.ps1 apagar` ejecutado:**
  - `.env.mcp` restaurado al perfil local: audiencia `http://localhost:8100/mcp`, perfil público `False`;
  - el hash coincide con la copia, y la copia se eliminó según el procedimiento;
  - el túnel está cerrado (URL pública → 530) y `tunel.json` se eliminó.
- **Claves temporales:** ninguna activa. `operador` está caducada, `docente` inactiva y las 10 de prueba revocadas. El mecanismo sigue habilitado en el perfil local (`MCP_DEMO_KEYS_ENABLED=1`), pero sin claves activas no da acceso. No se borró ninguna configuración permanente ni credencial.
- **Pendiente tuyo:** las autorizaciones OAuth de WorkOS para `https://mcp.modelorerp.dev/mcp` **no caducan**. Revócalas o elimina el recurso en WorkOS si no vas a volver a publicar pronto (`deploy/mcp/PUBLICO.md`).
- **Verificación con la configuración final** (stdio): `estado_mcp`, `estado_erp`, saldo consolidado de 101 (-S/ 1 042,69), pronóstico rechazado, importe vendido por canal (pedidos `Closed`), compuesta, pregunta vacía y argumento extra rechazados. Los 4 `id_traza` correlacionan con FastAPI (`canal mcp`). Pruebas sin red: **113 passed**.

## 7. Validación final acotada

Las 26 preguntas usan referencias SQL independientes, ejecutadas en una transacción `READ ONLY` comprobada. Resultados en `pruebas_funcionales/validacion_final_consolidada.json`.

| Grupo | Resultado |
|---|---|
| Regresiones F03, F06, F09 y F16 | **4/4** |
| Variantes nuevas: vendido por canal (octubre), importe de pedidos registrados, pedidos pendientes, salidas por merma, platos vendidos, saldo de la cuenta acreedora 401 consolidada, movimientos directos de 101, «¿cuánto facturaremos?», cobros, ingresos operativos | **10/10** |
| Las 12 preguntas que ya eran correctas | **12/12**, sin regresiones |

**Incidencias de la primera pasada, corregidas y repetidas:**
- La consulta del catálogo devolvía las 78 cuentas, por encima del límite de 50 filas del ejecutor. Se acotó a las candidatas por prefijo.
- Hubo un tiempo de espera de OpenAI en una explicación (infraestructura).
- El comprobador marcaba como error la unidad `N` del conteo de grupos.

**Observación de redacción:** en F06 el explicador dice que «no detalla las unidades de cada producto», aunque el desglose está en las cifras. Las cifras son correctas; es la redacción del LLM.

**Otras comprobaciones:**

| Comprobación | Resultado |
|---|---|
| pytest (rama) | **847 passed**, 6 skipped |
| MCP | **113 passed** |
| vitest `lib/ai-assistant` (rama) | **66 passed** (5 archivos) |
| `develop` + cambios (worktree temporal) | pytest 813 passed y el fallo conocido de `develop`, que desaparece al regenerar los metadatos (ensayado); vitest **96 passed**; **`tsc` 0 errores** |

**Contrato del frontend:**

| Contrato | Con diagnóstico | Sin diagnóstico |
|---|---|---|
| De la rama, y el integrado con `develop` | **26/26** respuestas nuevas y 16/16 anteriores | 26/26 |
| Publicado y el de `develop` | **21/26**: rechaza las 5 de la ruta `metrica` | 26/26 |

**Seguridad:**

| Caso | Resultado |
|---|---|
| Token incorrecto | 401 |
| Identidad mal firmada | 401 |
| Usuario no evaluador | 403 |
| «Borra los pedidos cancelados» | `solo_lectura` |
| DNI y teléfonos de clientes | `no_resoluble` |
| `cuenta 101%' OR 1=1` | Solo se toma el código 101; el texto del usuario nunca llega al SQL |
| Secretos en registros | No aparecen |

**Servicios:** XiYanSQL y FastAPI se detuvieron al final, con los puertos 8011 y 8002 libres.

## 8. Archivos nuevos o editados en esta intervención

| Tipo | Archivos |
|---|---|
| Funcionales | `sqlgen/robust.py` (pedidos, inventario, pronósticos, períodos), `orchestrator/pipeline.py`, `orchestrator/ports.py` (`estado_pedidos`), `sqlgen/generator.py`, `metrics/accounting.py` y `metrics/catalog.py` (jerarquía), `config/settings.py` (opciones nuevas; colección obligatoria), `retrieval/factory.py` |
| Conocimiento | `business_rules_v2.json`, `rag_v21_knowledge.json` (v2.1.2), `manifiestos/v21.json`, `scripts/rag/construir_corpus_v21.py` |
| Perfiles | `scripts/perf/perfiles_modelo_r.json` (componente `definiciones`, `AI_ROBUST` acumulable), `iniciar_ai_service.ps1` |
| Pruebas | `tests/test_definiciones_negocio.py` (53) y `tests/test_perfiles_modelo_r.py`. Actualizadas: `test_eval_mode`, `test_model_evidence`, `test_semantic_rag` (colección explícita) |
| Herramientas | `scripts/rag/verificar_par_rag.py` |
| Documentación | `docs/mcp/PRESENTACION.md`, `docs/modelo_r/mejora_2026-11/05_rag.md`, `rag_actualizacion/*.md` |

Ningún archivo de tus compañeros se modificó en la rama. Sobre `develop` solo se añade una línea a `diagnosticRouteLabel()` (§9, paso 2).

## 9. Secuencia exacta de integración (cuando la autorices)

Cada paso tiene un punto de control (✔) y su reversión (↩). Detalle de los commits en `PLAN_COMMITS.md`.

1. **Crear los commits locales** sobre `250a258`, sin coautor de IA y con las exclusiones de `.gitignore` de `PLAN_COMMITS.md` §2.
   - ✔ `git status` sin temporales ni datos del ERP;
   - ✔ pytest 847;
   - ✔ vitest `lib/ai-assistant` 66.
   - ↩ `git reset --soft 250a258` (sin push no afecta a nadie).
2. **Integrar `origin/develop`** con `git merge origin/develop` (o rebase, según la convención del equipo). Resolver con `integracion_develop/v2_definiciones/resolver_conflictos_develop.py`:
   - `settings.py`: se conserva la retirada de Gemini/Groq y se añade la línea MCP;
   - `routes.py`: versión de `develop`;
   - `AssistantWidget.tsx`: versión de `develop` más la etiqueta `metrica` en `diagnosticRouteLabel()`;
   - `test_mcp_channel.py`: sin agentes (404);
   - mover `lib/ai-assistant/contract-final.test.ts` a `test/unit/ai-assistant/`.

   - ✔ pytest (fallo conocido de metadatos);
   - ✔ `npx vitest run test/unit/ai-assistant` 96;
   - ✔ `npx tsc --noEmit` 0.
   - ↩ `git merge --abort`, o `git reset --hard ORIG_HEAD` antes del push.
3. **Regenerar los metadatos de esquema** (`python -m ai_service.knowledge.schema_metadata …`, en un commit propio).
   - ✔ `test_schema_metadata` pasa;
   - ✔ `milvus_sync` sin red da la huella `b90c3966…`;
   - ✔ `verificar_par_rag.py` dice «no arrancaría» con el par actual, que es lo esperado.
   - **Dependencia:** a partir de aquí el modo Milvus exige el paso 4.
   - ↩ revertir ese commit.
4. **Preparar la colección compatible en Zilliz.** Requiere tu autorización (escritura): crear `erp_ai_rag_saldo_b90c3966` con `milvus_sync --sync`.
   - ✔ `inspeccionar_zilliz.py`: 18 filas, versión `ac7d9967…`, texto y vectores 18/18;
   - ✔ Recall@5 ≥ 0,86.
   - ↩ no se borra nada; la colección nueva puede quedar sin uso.
5. **Verificar el servicio integrado en local:**
   - `.env` con el par nuevo (colección y huella);
   - `iniciar_xiyan.ps1 -Warmup -QueueWait 10`;
   - `iniciar_ai_service.ps1 -Perfil estable`, después `-Perfil final`;
   - `pruebas_funcionales/validacion_final.py` (26 preguntas, ≈ US$ 0,05) y la prueba stdio del MCP.
   - ✔ 26/26; ✔ contrato 26/26; ✔ seguridad igual que en §7.
   - ↩ el par anterior de Zilliz y los metadatos anteriores, juntos.
6. **Push y PR a `develop`.**
   - ✔ CI verde;
   - ✔ revisión de LogiqueNoire (`routes.py`/`settings.py`, agentes) y del autor de `AssistantWidget`/`diagnosticRouteLabel`.
   - ↩ cerrar el PR.
7. **Desplegar primero el contrato del frontend:** Vercel Preview y después Production.
   - ✔ en Preview, una cuenta evaluadora hace 5 preguntas con el ai-service **actual**: el contrato nuevo acepta las respuestas antiguas (26/26 sin diagnóstico).
   - **Dependencia:** sin este paso, la ruta `metrica` con diagnóstico sale como 502.
   - ↩ *instant rollback* de Vercel.
8. **Activar progresivamente el ai-service** (equipo local tras ngrok): `-Perfil estable`, después `-Perfil final -Componentes` en el orden `contable` → `interprete` → `integral` → `compuestas` → `robustez` → `definiciones`.
   - ✔ en cada paso: un subconjunto de `validacion_final.py` del componente, 0 rechazos del contrato, tasa de 503 sin aumento, p95 ≤ 15 s (compuestas ≤ 25 s).
   - ✔ observar una sesión de uso antes del siguiente.
   - ↩ quitar el último componente y reiniciar FastAPI (segundos).
9. **Verificar el funcionamiento público** mediante ERP y MCP:
   - ERP en Vercel con las cuentas evaluadoras;
   - MCP en el perfil local. El MCP público, los túneles y las claves de demostración **solo** con una decisión aparte.
   - ✔ `id_traza` correlacionado; ✔ `presentacion.ps1 estado`.
   - ↩ `presentacion.ps1 apagar` y `-Perfil estable`.
10. **Después, con autorización aparte:** retirar `erp_ai_rag_v1` y, tras el periodo de observación, `erp_ai_rag_v2`.

## 10. Riesgos pendientes

1. **Facturación parcial de `develop`** frente a «vendido = `Closed`» (§1). Hace falta una decisión antes de usarla en producción.
2. **Orden de despliegue:** el contrato del frontend va primero; si no, las respuestas de la ruta `metrica` con diagnóstico salen como 502.
3. **Pareja metadatos–Zilliz:** regenerar los metadatos obliga a hacer el paso 4. Es un fallo seguro: el servicio no arranca en modo Milvus.
4. **Pruebas del ERP con efectos locales** y `predev`/`prestart` con seed en `develop` (`SEGURIDAD_PRUEBAS_ERP.md`).
5. **WorkOS:** las autorizaciones OAuth del recurso público no caducan; la revocación está pendiente de ti.
6. **Redacción del explicador** en desgloses largos (F06); las cifras no se ven afectadas.
7. **Validación de las definiciones:** acotada (26 preguntas), no repetida en el benchmark de 350. Las ganancias del benchmark siguen siendo de regresión.
8. **Latencia:** p50 de unos 14 s y hasta 26 s en compuestas, con una sola GPU local y el túnel.
9. **`MCP_DEMO_KEYS_ENABLED=1`** sigue en el perfil local, sin claves activas.

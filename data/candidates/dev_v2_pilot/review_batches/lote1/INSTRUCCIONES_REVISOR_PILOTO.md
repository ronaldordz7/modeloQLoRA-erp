# Revisión ciega del piloto dev_v2 (BDEV2-0001 … BDEV2-0020)

Gracias por revisar. Su trabajo es **independiente**: interpretar cada solicitud y proponer su propia solución sin ver
la del autor. Una revisión solo cuenta si usted no ha visto el SQL Gold, los fixtures ni los resultados del autor.

## 0. Preparación (la hace el responsable del proyecto)

Entregar al revisor **solo** el paquete ciego, fuera del repositorio:

```bash
cd ~/proyectos/modeloQLoRA
tar -czf ~/revision_piloto_dev_v2.tgz -C data/candidates/dev_v2_pilot blind_package_v1 \
    -C ~/proyectos/modeloQLoRA docs/benchmarks/INSTRUCCIONES_REVISOR_PILOTO.md
sha256sum ~/revision_piloto_dev_v2.tgz      # anotar el hash en el registro de entrega
```

No entregue el repositorio completo. Si el revisor tiene acceso al repositorio, **no debe abrir**:
`data/candidates/dev_v2_pilot/pilot_20*.json*`, `review/`, `reviews*/`, `src/benchmarks/dev_v2_pilot/`,
`audits/v2.0_phase4/`, `audits/v2.0_phase5/`, `audits/v2.0_phase6/` ni el ledger.

## 1. Abrir un caso

Cada caso está en `blind_package_v1/<ID>/paquete.json`. Contiene:

- `contrato`: la solicitud JSON (12 claves).
- `esquema_mschema`: tablas y columnas disponibles (PK, columnas anulables y FK).
- `catalogos`: definiciones de las métricas, condiciones, dimensiones y políticas aplicables.
- `descripcion_funcional`: la evidencia de negocio y una lectura en prosa del contrato.
- `criterios_aceptacion_negocio` e `instrucciones`.
- `plantilla_respuesta`: el formato de su respuesta.

## 2. Información que debe usar

Use **solo** el contenido del paquete. Si el contrato admite más de una lectura, elija una, justifíquela en
`interpretacion` y anote la duda en `ambiguedades_contrato`. No consulte otros archivos del proyecto.

## 3. Proponer su SQL

- Una única sentencia `SELECT` de PostgreSQL, de solo lectura.
- Columnas de salida: la identidad de cada dimensión indicada en `catalogos.dimensiones` más las métricas pedidas,
  con el nombre de la métrica como alias.
- `ORDER BY` solo si `order_by` no está vacío. Con `limit`, desempate por el identificador de la entidad.
- Período semiabierto: inicio incluido, fin excluido.
- NULL no equivale a cero, salvo que la evidencia diga que se devuelve 0.

## 4. Resultados esperados y casos límite

Diseñe **al menos 2 escenarios propios** por caso.

- **`datos`:** filas por tabla, usando los nombres de columna del esquema y FK coherentes. Las fechas van en formato ISO
  (`AAAA-MM-DD` o `AAAA-MM-DDTHH:MM:SS`) y los importes como texto con dos decimales (p. ej. `"12.34"`). Las columnas que omita reciben un
  valor neutro.
- **`esperado`:** las columnas y filas que debería devolver una respuesta correcta. Calcúlelas **a mano, con una hoja de
  cálculo o con código que no sea SQL**. Marque `ordenado: true` solo si el contrato pide orden.
- **`casos_limite`:** qué bordes cubre: fin del período, umbral exacto, empates, NULL, tablas vacías…

Al menos un escenario debe devolver filas.

## 5. Entrega

Un archivo `revision_<su-nombre>_<AAAAMMDD>.jsonl`, con una línea JSON por caso revisado (puede entregar un subconjunto).
Cada línea sigue `plantilla_respuesta` e incluye:

- `"revisor": "<su nombre>"`
- `"revisor_humano_independiente": true`
- `"declaracion_independencia": "No he visto el SQL Gold, fixtures ni resultados del autor"`

Entréguelo al responsable, que anotará el hash del archivo.

## 6. Importación (la hace el responsable)

```bash
cd ~/proyectos/modeloQLoRA
./.venv_pgtest/bin/python src/evaluation/pg_equivalence/local_server.py start
export XIYAN_LOCAL_PG_DSN='postgresql://postgres:@/xiyan_eq_local?host=/home/ronaldo/proyectos/modeloQLoRA/.pgdata_xiyan_eq'
./venvQLoRA/bin/python src/benchmarks/dev_v2_pilot/review_import.py --submission /ruta/revision_<nombre>_<fecha>.jsonl
./venvQLoRA/bin/python src/benchmarks/certification.py --step status
./.venv_pgtest/bin/python src/evaluation/pg_equivalence/local_server.py stop
```

El importador compara el SQL del revisor con el Gold en escenarios genéricos, en los fixtures del autor y en los
escenarios del revisor. También compara el Gold con los resultados esperados del revisor y registra cada importación
en el ledger.

Las discrepancias se adjudican en `data/candidates/dev_v2_pilot/adjudications.jsonl`, una línea por discrepancia:
`{"caso", "discrepancia", "adjudicador", "resolucion"}`. El adjudicador no puede ser el autor. Después, vuelva a
ejecutar `--step status`.

## 7. Casos especiales: BDEV2-0001 y BDEV2-0009

En estos casos, los datos genéricos de prueba nunca producen filas, así que su revisión es la única fuente de escenarios
discriminantes independientes. Para cada uno entregue **al menos 3 escenarios propios**:

1. Uno en el que el total o el recuento sea **exactamente igual** al umbral del filtro del contrato. No debe aparecer.
2. Uno **apenas por encima** del umbral. Debe aparecer.
3. Uno con datos en los **bordes del período** (inicio incluido, fin exclusivo) y registros que **no** cumplen la
   condición del contrato. No deben contar.

El importador exige que sus escenarios produzcan filas y que distingan los errores típicos del umbral (por ejemplo,
`>` frente a `>=`, o no aplicar el umbral). Si no lo consiguen, se registra `MUTANTES_HAVING_NO_DISTINGUIDOS` y el caso
no avanza.

## 8. Lote inicial de 5 casos (lote1)

Casos: BDEV2-0001, BDEV2-0009 (umbral, sección 7), BDEV2-0006 (comparación de compras), BDEV2-0014 (ranking contable con
límite) y BDEV2-0018 (dominio cruzado). Responsable = quien entrega e importa; revisor = otra persona.

1. **Preparar (responsable).** `review_batch.py --step build`. Copia los 5 paquetes ciegos verificando su hash,
   añade `plantilla_envio_lote1.jsonl` y este documento, comprueba que no haya fragmentos del Gold ni literales de
   fixtures y genera `lote1.tgz` con su manifiesto. Si detecta una fuga, borra el lote y se detiene.
2. **Entregar (responsable).** Enviar solo `review_batches/lote1/lote1.tgz` y registrar la entrega real:
   `review_batch.py --step entrega --revisor "<nombre>" --medio "<correo/USB…>"`. Nadie registra entregas por otro.
3. **Revisar (revisor).** Secciones 1–5 y 7. Rellenar una línea por caso de la plantilla: SQL propio, ≥2 escenarios
   (≥3 en 0001/0009) con `datos` y `esperado` calculados sin SQL, `interpretacion` y `ambiguedades_contrato`.
4. **Precomprobar (responsable).** `review_batch.py --step precheck --submission revision_<nombre>_<fecha>.jsonl`:
   exige los 5 ids, nombre del revisor distinto del autor, declaración de independencia, escenarios mínimos y al
   menos un escenario con filas. Si falla, se devuelve al revisor sin importarlo.
5. **Importar y comparar (responsable).** Comandos de la sección 6 (PostgreSQL local por socket; detener al final).
6. **Discrepancias.** Cada discrepancia del importador va a `adjudications.jsonl` y la resuelve un adjudicador que
   no sea el autor ni el revisor del caso.
7. **Certificar.** Solo `certification.py` cambia estados. Un caso llega a GOLD_APROBADO cuando tiene a la vez: la
   revisión importada sin discrepancias abiertas, las adjudicaciones cerradas y **todas** las políticas que usa
   aprobadas en `configs/business_approvals_v2.0.json` por su responsable de negocio. La congelación exige los 20.

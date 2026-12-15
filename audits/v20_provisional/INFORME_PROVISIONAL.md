# XiYanSQL v2.0: estado provisional (no certificado)

**Estado de la compuerta:** ENTRENAMIENTO NO AUTORIZADO. G1 y G3 fallan; G2, G4, G5, G6 y G7 pasan. `--mode full` se
rechaza (comprobado, código de salida 1).

## Lo que ya está demostrado

Viene de la comparación en PostgreSQL local aislado entre los 20 Gold y la revisión técnica por IA. **No se volvió a
ejecutar:** los informes están completos (0 escenarios sin cargar) y los hashes de la entrada y de los ficheros
protegidos coinciden; ver `verificacion_<ts>.json`.

- **63 escenarios comparados**: 21 fixtures del autor y 42 escenarios de la IA. 15 de estos se completaron solo con
  filas padre. Antes se dijo 62; la cifra correcta es 63.
- **En las columnas comunes, 63 de 63 coinciden**: sin diferencias de valores, tipos, NULL ni orden, y sin errores de
  ejecución del SQL de la IA.
- **Escenarios genéricos con nombres normalizados:**
  - 18 casos son EQUIVALENTE_EN_ESCENARIOS;
  - 0001 y 0009 quedan inconclusos (sin filas), pero los escenarios dirigidos distinguen todos los mutantes del HAVING
    (3/3 y 2/2).
- **Diferencias encontradas:**
  - alias de columnas en 10 casos (afectan a EX_contrato, no a EX);
  - identificadores P-DIM en 7 casos (afectan a EX).
  - No se detectaron errores funcionales en el Gold con esta cobertura.
- **Los prompts del piloto** se reproducen byte a byte con la plantilla de entrenamiento (`I.prompts_dev_v2` 20/20 y
  comprobación en staging).

## Limitaciones

1. **La revisión es de IA, no humana.** Está marcada `revisor_humano_independiente=false`; no está en `reviews/` ni en
   el ledger y no cuenta para G1. Dos sistemas automáticos que coinciden no equivalen a una revisión independiente.
2. **P-DIM no está aprobada.** De ella depende si 7 de los 20 Gold son correctos tal como están.
3. **P-COMP no está aprobada.** Tres casos llevan un campo que el TRAIN no contiene.
4. **BENCH-S5-S6, P-ORD-2b y P-NULL no están aprobadas.** Además están abiertas las preguntas de 0007 y 0017.
5. **Los 20 casos no están congelados**: 20 en VALIDACION_AUTOMATICA, sin manifiesto.
6. **G3 no está verificado.** No hay ninguna captura real de producción en modeloQLoRA.
   - Lo que existe es documentación (`MATRIZ_COMPATIBILIDAD_CONTRATO_V20.md`, `LEEME_V183_SALDO.md`), que se declara
     «DOCUMENTADO, sin acceso al código del ERP» y con un M-Schema «no confirmado byte a byte».
   - `production_examples/` está vacío.
   - Se prepararon tres plantillas `SIN_CAPTURAR` y una solicitud en `data/contract_parity/solicitud_erp/`.
7. **El tamaño del piloto es pequeño.** Con 20 casos, cada caso vale 5 puntos de EX; no permite conclusiones
   académicas.

## Artefactos de esta fase

- `audits/v20_provisional/TABLA_DECISIONES_PILOTO.md`
- `audits/v20_provisional/verificacion_<ts>.json` (hashes)
- `data/candidates/v2.0_staging_pdim_pcomp/` (propuestas P-DIM-B y P-COMP-B, NO APLICADAS, con diff y manifiesto)
- `data/contract_parity/solicitud_erp/` (3 plantillas SIN_CAPTURAR y SOLICITUD_MINIMA_ERP.md)

## Opción exploratoria (no certificada, no implementada)

Existe una vía para obtener una señal temprana sin tocar la compuerta: generar predicciones del modelo **base**, sin
entrenamiento, sobre los 20 casos actuales, en una carpeta aparte marcada «NO CERTIFICADO», para medir solo el punto
de partida (EX con el evaluador actual) y detectar problemas de formato.

Requisitos y límites:
- Necesita GPU y un camino de generación separado, porque `generate_dev_v2.py` exige el benchmark certificado y no
  debe relajarse.
- No sirve para elegir entre A0, A1, A2 y B ni sustituye a G1.
- **Requiere autorización explícita.** No se ha implementado ni ejecutado.

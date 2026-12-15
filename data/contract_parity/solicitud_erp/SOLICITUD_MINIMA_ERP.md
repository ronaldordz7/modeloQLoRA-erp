# Solicitud al responsable del ERP: 3 capturas de prompt de producción

**Para qué:** comprobar si el modelo recibe en producción el mismo formato con el que se entrena (criterio G3). Nadie
de modeloQLoRA accede al ERP; necesitamos que nos lo envíe usted.

**Qué pedimos:** 3 capturas, una por ruta (`saldo_cuenta`, `familia`, `libre`), de una petición real reciente. Para
cada una, rellene el fichero `<ruta>_1.SIN_CAPTURAR.json` de esta carpeta:

| Campo | Qué poner |
|---|---|
| `prompt_text` | El texto **exacto** que se pasa al tokenizador, incluido el ```` ```sql ```` final. Copiar sin reformatear |
| `mensajes_chat` | La lista de mensajes que se pasa a `apply_chat_template` (roles y contenido) |
| `add_generation_prompt` | El valor real usado (`true` o `false`) |
| `sql_generado_por_el_modelo` | El SQL que devolvió el modelo, **antes** de cualquier postprocesado |
| `postprocesado_produccion` | Lo que el ERP cambia después (por ejemplo, el filtro P-4 de asientos registrados o las validaciones del adaptador) |
| `proyeccion_esperada_por_produccion` | Solo `saldo_cuenta`: las columnas que exige el adaptador de resultados, en orden |
| `version_erp_o_commit`, `fecha`, `suministrado_por` | Trazabilidad |
| `anonimizado` | `true` cuando esté anonimizado |

Para `saldo_cuenta`, indique además si la evidencia enviada hoy es la original o la ampliada v1.8.4.

**Anonimización:**
- Sustituya códigos de cuenta, RUC, números de documento, nombres e importes por valores ficticios con el mismo formato
  (misma longitud y tipo).
- No cambie nada más: ni espacios, ni orden, ni delimitadores.
- No incluya credenciales ni cadenas de conexión.

**Entrega:** devuelva los 3 JSON. Nosotros los copiamos a `data/contract_parity/production_examples/`, quitando
`estado_captura` y las claves que empiezan por `_`, y ejecutamos:

```bash
./venvQLoRA/bin/python src/evaluation/contract_parity.py
./venvQLoRA/bin/python src/training/training_gate_v20.py
```

Las diferencias que aparezcan se le comunicarán; nadie acepta riesgos en su nombre.

#!/usr/bin/env python3
"""Ejecuta el evaluador de octubre existente, solo para v1.9, sin tocar ERP.

Reutiliza exactamente el contrato, cuentas y consultas Gold del comparador de
saldo de octubre ya comprobado en v1.7 y v1.8.3. Cambia unicamente el adaptador
seleccionado y la ruta NUEVA del reporte. EX parcial; NO EX oficial del proyecto.
"""
from __future__ import annotations
import argparse
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'scripts/evaluar_ex_saldo_oct2026.py'
ADAPTER = ROOT / 'outputs/adapters/xiyansql_v19_curated_candidate_full'
REPORT = ROOT / 'outputs/metrics/xiyansql_saldo_oct2026_ex_v19_4.json'


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--mode', choices=('check', 'run'), default='check')
    args = parser.parse_args()
    if not SOURCE.is_file():
        raise SystemExit('Falta el evaluador EX de octubre ya probado: ' + str(SOURCE))
    if not (ADAPTER / 'adapter_config.json').is_file():
        raise SystemExit('Falta adaptador v1.9: ' + str(ADAPTER))
    if REPORT.exists():
        raise SystemExit('Reporte v1.9 ya existe: ' + str(REPORT))
    # Exigimos el parche del operador AND que el usuario ya validó, porque
    # sin él se rechaza incorrectamente el SQL Gold.
    source = SOURCE.read_text(encoding='utf-8')
    if 'exp.Sum, exp.Cast, exp.And' not in source:
        raise SystemExit('El evaluador EX de octubre no tiene el fix AND verificado; no se ejecuta')
    spec = importlib.util.spec_from_file_location('evaluador_octubre_local', SOURCE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.ADAPTERS = {'v19': ADAPTER}
    module.REPORT = REPORT
    try:
        template, gold_template = module.check_files()
        case = module.make_case(template, gold_template, '1011', 1)
        normalized, status = module.safe_query(case['gold'], case['code'])
        if normalized is None or status != 'ok':
            raise RuntimeError('Gold rechazado por validador: ' + str(status))
        assert module.safe_query(case['gold'].replace('SUM(jed.debit)', 'PG_SLEEP(1)', 1),
                                 case['code'])[0] is None, 'Función peligrosa permitida'
    except Exception as e:
        raise SystemExit('Prevalidación EX falló: ' + str(e)) from e
    print('PRECHECK EX v1.9: OK | Gold aceptado | PG_SLEEP bloqueado | DB solo lectura')
    if args.mode == 'check':
        print('GPU y PostgreSQL: no utilizados. Para ejecutar: --mode run')
        return
    # module.main lee --mode run, ya presente en sys.argv. El evaluador de base
    # inicia cada sesion SQL con SET TRANSACTION READ ONLY y SET LOCAL 5s.
    module.main()
    print('NOTA: EX de 4 casos de saldo, no EX oficial ni test independiente')


if __name__ == '__main__':
    main()

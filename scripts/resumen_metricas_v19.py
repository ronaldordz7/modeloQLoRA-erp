#!/usr/bin/env python3
"""Consolida resultados calculados sin inventar EX, TS o VES."""
import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
M = ROOT/'outputs/metrics'


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--models', nargs='+', choices=['v17', 'v183', 'v19'],
                        default=['v17', 'v183', 'v19'])
    args = parser.parse_args()
    found = sorted(M.glob('xiyansql_metricas_offline_v1_*.json'))
    by_label = {}
    for f in found:
        payload = json.loads(f.read_text(encoding='utf-8'))
        if not payload.get('validation_sha256') or 'models' not in payload:
            continue
        for name, r in payload['models'].items():
            if name in by_label:
                raise SystemExit('Hay múltiples reportes para ' + name + '; revisa antes de resumir')
            by_label[name] = r
    ex_path = M/'xiyansql_saldo_oct2026_ex_comparacion_4.json'
    ex_old = json.loads(ex_path.read_text(encoding='utf-8')) if ex_path.is_file() else {}
    ex_new_path = M/'xiyansql_saldo_oct2026_ex_v19_4.json'
    ex_new = json.loads(ex_new_path.read_text(encoding='utf-8')) if ex_new_path.is_file() else {}
    print('MODELO | EM texto | EM AST local | P micro | R micro | F1 micro | EX saldo oct | TS | VES')
    for label in args.models:
        x = by_label.get(label)
        m = x.get('overall_components_micro', {}) if x else {}
        exdata = (ex_old if label in ('v17', 'v183') else ex_new).get('results', {}).get(label)
        ex = f"{exdata['pass']}/{exdata['pass']+exdata['blocked']+exdata['fail']}" if exdata else 'N/D'
        def fmt(val): return 'N/D' if val is None else str(val)
        print(' | '.join([label,
            fmt(x.get('em_texto') if x else None),
            fmt(x.get('em_sqlglot_normalizado') if x else None),
            fmt(m.get('precision')), fmt(m.get('recall')), fmt(m.get('f1')),
            ex, 'N/D', 'N/D']))
    print('EM/PRF1: solo 7 validacion historica. EX: cuatro cuentas octubre; cohortes pueden variar si la BD cambio.')
    print('TS y VES no calculadas; no equivalen a EX ni a benchmarks oficiales.')
    print('Sin GPU, PostgreSQL o ERP. Reportes originales intactos.')

if __name__ == '__main__':
    main()

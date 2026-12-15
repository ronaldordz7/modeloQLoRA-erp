#!/usr/bin/env python3
"""Aplicar prompt compacto A/B v1.8.4 de forma transaccional.

Edita solo frase base de evidence.py y la constante de expectativa textual
EXPECTED_EVIDENCE en test_sqlgen_prompt.py, sin relajar los tests.
Revierte automáticamente los cambios si no pasan las 59 pruebas.
"""
from __future__ import annotations

import ast
import os
import subprocess
import sys
from pathlib import Path

ERP = Path('/mnt/d/Study/Taller Integrador I/ERP_with_LoRA/ai-service')
EVIDENCE = ERP / 'src/ai_service/sqlgen/evidence.py'
TESTS = ERP / 'tests/test_sqlgen_prompt.py'
OLD = 'Group debit and credit by account and account type; do not derive account balance.'
NEW = OLD + ' Return only account_code, account_type, total_debit, total_credit; omit ORDER BY unless requested.'

def rewrite_fixture(source: str) -> str:
    tree = ast.parse(source)
    matches = [n for n in tree.body if isinstance(n, (ast.Assign, ast.AnnAssign))
               and (any(isinstance(t, ast.Name) and t.id == 'EXPECTED_EVIDENCE' for t in n.targets)
                    if isinstance(n, ast.Assign) else isinstance(n.target, ast.Name) and n.target.id == 'EXPECTED_EVIDENCE')]
    if len(matches) != 1:
        raise RuntimeError('EXPECTED_EVIDENCE no es una asignación única; no cambiar tests automáticamente.')
    n = matches[0]
    expected = ast.literal_eval(n.value)
    if not isinstance(expected, str) or expected.count(OLD) != 1:
        raise RuntimeError('La expectativa anterior no coincide; no cambiar tests automáticamente.')
    updated = expected.replace(OLD, NEW, 1)
    lines = source.splitlines(keepends=True)
    lines[n.lineno-1:n.end_lineno] = [f'EXPECTED_EVIDENCE = {updated!r}\n']
    result = ''.join(lines)
    ast.parse(result)
    return result

def main() -> None:
    if not EVIDENCE.is_file() or not TESTS.is_file():
        raise SystemExit('No se encontraron evidence.py y test_sqlgen_prompt.py en el ERP.')
    original_evidence = EVIDENCE.read_bytes()
    original_tests = TESTS.read_bytes()
    original_text = original_evidence.decode('utf-8')
    if original_text.count(OLD) != 1 or NEW in original_text:
        raise SystemExit('La evidencia no está en el estado base esperado; no se modificó nada.')
    modified_evidence = original_text.replace(OLD, NEW, 1).encode('utf-8')
    modified_tests = rewrite_fixture(original_tests.decode('utf-8')).encode('utf-8')
    backup_e = EVIDENCE.with_name('evidence.py.v184_compact_backup')
    backup_t = TESTS.with_name('test_sqlgen_prompt.py.v184_compact_backup')
    if backup_e.exists() or backup_t.exists():
        raise SystemExit('Ya existen respaldos compactos; no se sobrescribió nada.')
    # Guardar copias exactas, abortar antes de cambiar si las copias no pueden crearse.
    backup_e.write_bytes(original_evidence)
    try:
        backup_t.write_bytes(original_tests)
    except Exception:
        backup_e.unlink(missing_ok=True)
        raise
    try:
        EVIDENCE.write_bytes(modified_evidence)
        TESTS.write_bytes(modified_tests)
        env = os.environ.copy()
        env['PYTHONPATH'] = f'{ERP / "src"}:{ERP / "tests"}'
        print('Probando contrato del ERP y conservación de fragmentos RAG...', flush=True)
        completed = subprocess.run(
            [sys.executable, '-m', 'unittest', '-q', 'test_model_evidence', 'test_sqlgen_prompt', 'test_sqlgen_pipeline'],
            cwd=ERP, env=env, check=False,
        )
        if completed.returncode:
            raise RuntimeError('Las pruebas no pasaron: cambios revertidos automáticamente.')
    except BaseException:
        EVIDENCE.write_bytes(original_evidence)
        TESTS.write_bytes(original_tests)
        print('ERP restaurado. No se modificaron pesos ni datasets.', flush=True)
        raise
    print('CAMBIO APROBADO: prompt compacto instalado; pruebas del ERP OK.')
    print('Solo se actualizó la evidencia y su expectativa textual; pruebas RAG/P-4 se conservaron.')
    print('Respaldos:', backup_e, backup_t, sep='\n')
    print('No se modificaron adaptadores, datasets ni producción desplegada.')

if __name__ == '__main__':
    main()

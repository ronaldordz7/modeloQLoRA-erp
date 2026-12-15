#!/usr/bin/env python3
"""Aplica de forma optativa una instrucción de proyección a evidence.py, solo tras A/B."""
import argparse
from pathlib import Path
from shutil import copy2

OLD = 'Group debit and credit by account and account type; do not derive account balance.'
NEW = 'Group debit and credit by account and account type; do not derive account balance. Return only account_code, account_type, total_debit and total_credit, in this order. Use GROUP BY aa.id, aa.code, aa.type; do not group by aa.name. Do not add ORDER BY when the request has an empty order_by.'

p = argparse.ArgumentParser()
p.add_argument('--mode', choices=['check','apply','restore'], default='check')
a = p.parse_args()
source = Path('/mnt/d/Study/Taller Integrador I/ERP_with_LoRA/ai-service/src/ai_service/sqlgen/evidence.py')
if not source.exists():
    raise SystemExit('No se encontró evidence.py en la ruta esperada: '+str(source))
backup = source.with_suffix('.py.v184_backup')
text = source.read_text(encoding='utf-8')
if a.mode == 'check':
    status = ('SIN_CAMBIO' if text.count(OLD)==1 and NEW not in text else 'YA_APLICADO' if text.count(NEW)==1 else 'REVISAR_MANUALMENTE')
    print('EVIDENCE:', status)
    if status == 'REVISAR_MANUALMENTE': raise SystemExit(1)
elif a.mode == 'apply':
    if text.count(OLD) != 1 or NEW in text:
        raise SystemExit('No coincide el texto original esperado. No se modifica.')
    if backup.exists():
        raise SystemExit('Ya existe un respaldo. Se evita sobrescribirlo: '+str(backup))
    copy2(source, backup)
    source.write_text(text.replace(OLD,NEW,1),encoding='utf-8')
    print('PARCHE APLICADO solo en evidencia saldo_cuenta. Respaldo:',backup)
elif a.mode == 'restore':
    if not backup.exists() or text.count(NEW)!=1:
        raise SystemExit('Respaldo ausente o archivo distinto; no se restaura automáticamente.')
    old_file = backup.read_text(encoding='utf-8')
    if old_file.count(OLD)!=1 or old_file.replace(OLD,NEW,1)!=text:
        raise SystemExit('evidence.py cambió después del parche; restaurar manualmente.')
    source.write_text(old_file,encoding='utf-8')
    print('Evidencia original restaurada. El archivo de respaldo se conserva.')

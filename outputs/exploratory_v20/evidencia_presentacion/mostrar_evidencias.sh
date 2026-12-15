#!/usr/bin/env bash
# Visor de evidencias XiYanSQL (24 capturas, 8 etapas). Solo lectura: sin GPU, sin red, sin PostgreSQL.
#   ./mostrar_evidencias.sh --lista | --captura N | --etapa N | --siguiente | --todas
set -euo pipefail
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export COLUMNS=110
exec python3 "$DIR/visor_evidencias.py" "$@"

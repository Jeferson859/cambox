#!/data/data/com.termux/files/usr/bin/bash
# Liga o alerta de movimento (ou "bash alerta.sh testar"). Passa as configuracoes pelo ambiente.
set -a
. "$(dirname "$0")/comum.sh"
set +a
exec python3 "$D/alerta.py" "$@"

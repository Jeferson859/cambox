#!/data/data/com.termux/files/usr/bin/bash
# Liga a atualizacao automatica pelo GitHub.
set -a
. "$(dirname "$0")/comum.sh"
set +a
exec python3 "$D/atualizar.py"
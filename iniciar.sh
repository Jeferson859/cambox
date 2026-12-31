#!/data/data/com.termux/files/usr/bin/bash
# Liga tudo em segundo plano. Pode rodar de novo para reiniciar.
. "$(dirname "$0")/comum.sh"
mkdir -p "$D/logs"
termux-wake-lock 2>/dev/null   # impede o Android de "dormir" o Termux
bash "$D/parar.sh" >/dev/null 2>&1
if [ "$ALERTA" = 1 ]; then
  nohup bash "$D/alerta.sh" >> "$D/logs/alerta.log" 2>&1 &
fi
if [ "$GRAVAR" = 1 ]; then
  for id in $CAMERAS; do
    nohup bash "$D/gravar.sh" "$id" >> "$D/logs/$id.log" 2>&1 &
  done
fi
if [ "${ATUALIZAR:-1}" = 1 ]; then
  nohup bash "$D/atualizar.sh" >> "$D/logs/atualizar.log" 2>&1 &
fi
# o envio tambem encurta os logs, por isso roda sempre
nohup bash "$D/enviar.sh" >> "$D/logs/envio.log" 2>&1 &
log "CamBox ligado. Ver o que acontece: bash $D/status.sh"

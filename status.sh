#!/data/data/com.termux/files/usr/bin/bash
# Mostra se esta rodando, quantos clipes esperam envio e o fim dos logs.
. "$(dirname "$0")/comum.sh"
echo "alerta de movimento: $(pgrep -f cambox/alerta.py >/dev/null && echo LIGADO || echo desligado)"
echo "atualizacao automatica: $(pgrep -f cambox/atualizar.py >/dev/null && echo LIGADA || echo desligada) versao $(cut -c1-7 "$D/tmp/versao" 2>/dev/null)"
echo "gravacao continua: $([ "$GRAVAR" = 1 ] && echo "$(pgrep -x ffmpeg | wc -l) gravando" || echo desligada)"
echo "envio rodando:  $(pgrep -f cambox/enviar.sh | wc -l)"
for id in $CAMERAS; do echo "clipes em $id: $(ls "$D/gravacoes/$id" 2>/dev/null | wc -l)"; done
echo "alertas guardados: $(ls "$D/guardados" 2>/dev/null | grep -c "json$"), $(du -sh "$D/guardados" 2>/dev/null | cut -f1)"
echo "espaco livre: $(df -h "$D" | awk 'NR==2 {print $4}')"
for f in "$D"/logs/*.log; do [ -f "$f" ] && { echo "--- $(basename "$f")"; tail -n 5 "$f"; }; done

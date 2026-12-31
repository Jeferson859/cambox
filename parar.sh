#!/data/data/com.termux/files/usr/bin/bash
# Para tudo. O ffmpeg recebe Ctrl+C (SIGINT) e fecha o clipe atual direito.
pkill -f "cambox/gravar.sh"
pkill -f "cambox/enviar.sh"
pkill -f "cambox/alerta.(sh|py)"
pkill -f "cambox/atualizar.(sh|py)"
pkill -INT -x ffmpeg
sleep 3
pkill -x ffmpeg
echo "CamBox parado."

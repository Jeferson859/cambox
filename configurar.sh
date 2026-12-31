#!/data/data/com.termux/files/usr/bin/bash
# Configura, testa e liga. Pode rodar de novo quando quiser mudar algo.
D="$(cd "$(dirname "$0")" && pwd)"
for p in python3 ffmpeg curl; do command -v $p >/dev/null || { echo "Falta $p. Rode: pkg install -y python ffmpeg curl"; exit 1; }; done
python3 "$D/configurar.py" || { [ -f "$D/segredos.sh" ] && bash "$D/iniciar.sh"; exit 1; }
mkdir -p ~/.termux/boot && cp "$D/boot-iniciar-cambox" ~/.termux/boot/ && chmod +x ~/.termux/boot/boot-iniciar-cambox
echo; echo "Testando..."
if bash "$D/alerta.sh" testar; then echo "Tudo certo!"; else echo "Algo falhou acima. Vou ligar mesmo assim; corrija e rode este script de novo."; fi
echo; bash "$D/iniciar.sh"

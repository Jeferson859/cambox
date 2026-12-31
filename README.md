# CamBox

```
CamBox - alerta de movimento de cameras iCSee no Telegram (celular Android + Termux)

Configurar / mudar algo: bash ~/cambox/configurar.sh
Testar de novo:          bash ~/cambox/alerta.sh testar
Ligar ou reiniciar:      bash ~/cambox/iniciar.sh
Ver como esta:           bash ~/cambox/status.sh
Parar:                   bash ~/cambox/parar.sh
Ajustes finos:           nano ~/cambox/config.sh  (depois rode iniciar.sh)

Alertas guardados: 15 dias em guardados/ (GUARDAR_DIAS no config.sh). Os marcados como Suspeito nao sao apagados.
Ver os marcados: mande /suspeitos ao bot.

Atualizacao: sozinha, a cada 10 minutos, por este repositorio (ATUALIZAR=0 no config.sh desliga).

Nunca compartilhe o arquivo segredos.sh.

Baseado em https://github.com/erikoliver01/cam-house (licenca MIT, ver LICENSE).
Adicionados: alerta.py, alerta.sh, guarda.py, atualizar.py, atualizar.sh, configurar.py, configurar.sh. Alterados: iniciar, parar, status, comum.
Removidas as partes que exigem root.
```

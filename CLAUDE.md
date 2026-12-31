# CamBox: notas para o Claude

Responda em português do Brasil, em passos simples. O dono não é programador e costuma usar isto pelo celular.

Este repositório é PÚBLICO. Nunca publique endereços das câmeras, nomes, usuários, senhas, tokens, chat_id, fotos ou logs.

## O que é
Um Android velho com Termux, sem root, escuta câmeras iCSee/XMEye (Xiongmai) na rede de casa e manda foto e vídeo ao Telegram quando aparece uma pessoa.

## Cuidado: a main vai direto para o aparelho
`atualizar.py` consulta a `main` a cada 10 minutos, instala e religa. Por isso:
- Prepare a mudança em um pull request e explique em palavras simples o que muda. O dono decide o merge.
- Antes, rode as verificações abaixo. Diga claramente o que não foi testado: da nuvem não dá para alcançar as câmeras.
- O retorno automático à versão anterior só cobre erro ao abrir ou queda no primeiro minuto. Ele não percebe alertas que pararam de chegar.
- Mexa em `atualizar.py`, `atualizar.sh`, `iniciar.sh`, `parar.sh` e `comum.sh` só se for preciso: um erro ali pode impedir as próximas atualizações.
- Depois do merge, peça ao dono para passar na frente de uma câmera e conferir.

Verificações:

    python3 -m py_compile *.py
    python3 -c "import alerta, configurar, atualizar"
    for f in *.sh; do bash -n "$f"; done

Para testar o Telegram sem enviar nada, use a variável `TELEGRAM_API` com um servidor falso.

## Regras do código
- Só a biblioteca padrão do Python, mais ffmpeg e curl do Termux. Aparelho fraco, 32 bits, Android 8.
- Arquivos com fim de linha LF. A pasta no aparelho precisa se chamar `cambox`: os scripts procuram os processos por esse nome.
- O atualizador instala só arquivos da raiz com nomes permitidos (função `permitido`) e não apaga arquivos removidos do repositório.
- `config.sh` e `segredos.sh` existem só no aparelho e o atualizador nunca mexe neles.

## Configurações
O `config.sh` do aparelho foi criado por uma versão antiga. Mudar o texto em `configurar.py` só vale para configurações novas.
- Já estão no aparelho, e valem mais que o padrão do código: `CLIPE_SEG=15`, `ALERTA=1`, `GRAVAR=0`, `STREAM=1`. `INTERVALO` também está lá, mas não é mais usado.
- Não estão no aparelho, então vale o padrão do código: `ANTES=5` (segundos antes do aviso), `MAXIMO=60` (tamanho máximo depois do aviso), `SO_PESSOA=1`, `ATUALIZAR=1`, `GUARDAR_DIAS=15`, `GUARDAR_LIVRE_MB=1024`.
- Para mudar algo que já está no `config.sh`, dê ao dono o comando `sed` para o Termux, seguido de `bash ~/cambox/iniciar.sh`.

## Como funciona o alerta.py
- `escutar`: uma conexão por câmera recebe os alarmes (1504). Em lentes com detecção de pessoa ligada, `VideoMotion` é ignorado.
- `Aviso`: um acontecimento em uma lente. Estica enquanto a pessoa estiver na imagem, até `MAXIMO`.
- `Fita`: mantém o vídeo de cada lente aberto e guarda 180 s na memória. É isso que permite mostrar os segundos anteriores ao aviso.
- `processar`: manda a foto na hora e o vídeo quando o acontecimento termina.
- `guarda.py`: salva cada alerta em `guardados/` por `GUARDAR_DIAS=15`, apaga os mais antigos se houver menos de `GUARDAR_LIVRE_MB=1024` livres e nunca apaga os marcados. Trata o botão "Suspeito" e o comando `/suspeitos` por getUpdates, só da conversa `CHAT_ID`. Não junte rostos de desconhecidos num catálogo: a busca parte de um alerta marcado pelo dono.
- `gravar_clipe`: junta vídeo e som sem recodificar. Se a `Fita` falhar na lente 1, usa RTSP.

## O que já foi descoberto nas câmeras reais
- DVRIP, TCP 34567: cabeçalho de 20 bytes little-endian e corpo JSON. 1000 login, 1006 KeepAlive, 1042 configuração, 1413/1410/1412 vídeo ao vivo (OPMonitor), 1500/1504 alarmes, 1560/1561 foto (OPSNAP).
- Câmera de 2 lentes: `AlarmInfo.Channel` diz a lente, começando em 0. A lente 2 não sai pelo RTSP, só pelo DVRIP, e não manda som; usa-se o som da lente 1, porque o microfone é um só.
- Eventos de pessoa: `HumanDetect` e `appEventHumanDetectAlarm`.
- O vídeo é H.265 e precisa de `-tag:v hvc1` para abrir no iPhone.
- O IPv6 até o Telegram pode travar: `alerta.py` tenta IPv4 primeiro.
- O Telegram recusa multipart vazio (HTTP 400): sem campos, use GET.
- Senha errada várias vezes bloqueia a câmera: depois de uma recusa, espere 10 minutos.

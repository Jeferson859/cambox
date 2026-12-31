"""Guarda os alertas no aparelho por alguns dias e cuida do botao "Suspeito" do Telegram.
O que for marcado como suspeito nao e apagado. Cada alerta sao ate 3 arquivos em guardados/: ID.json, ID.jpg e ID.mp4."""
import json, os, re, shutil, threading, time

E = os.environ
PASTA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "guardados")
ID = re.compile(r"\d{8}-\d{6}-\w{1,20}-\d{1,2}")
trava = threading.Lock()


def caminho(i, ext):
    return os.path.join(PASTA, f"{i}.{ext}")


def escrever(p, dados):
    os.makedirs(PASTA, mode=0o700, exist_ok=True)
    with open(p + ".novo", "wb") as f:
        f.write(dados)
    os.replace(p + ".novo", p)


def novo_id(camera, canal):
    return f"{time.strftime('%Y%m%d-%H%M%S')}-{camera}-{canal}"


def ler(i):
    try:
        with open(caminho(i, "json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def salvar(i, legenda=None, foto=None, video=None):
    """Falta de espaco ou erro de disco nunca pode impedir o alerta."""
    try:
        with trava:
            if legenda is not None:
                escrever(caminho(i, "json"), json.dumps({"legenda": legenda, "suspeito": False}).encode())
            if foto:
                escrever(caminho(i, "jpg"), foto)
            if video:
                escrever(caminho(i, "mp4"), video)
        return True
    except OSError:
        return False


def marcar(i, sim):
    with trava:
        d = ler(i)
        if d is None:
            return False
        d["suspeito"] = sim
        escrever(caminho(i, "json"), json.dumps(d).encode())
        return True


def botao(i, marcado=False):
    b = {"text": "\u2705 Suspeito (toque para desmarcar)", "callback_data": "n:" + i} if marcado else \
        {"text": "\U0001F6A8 Suspeito", "callback_data": "s:" + i}
    return json.dumps({"inline_keyboard": [[b]]})


def todos():
    """IDs guardados, do mais antigo ao mais novo."""
    try:
        return sorted({n.split(".")[0] for n in os.listdir(PASTA) if ID.fullmatch(n.split(".")[0])})
    except OSError:
        return []


def apagar(i):
    for ext in ("mp4", "jpg", "json"):
        try:
            os.remove(caminho(i, ext))
        except FileNotFoundError:
            pass


def limpar(log):
    """Apaga o que passou do prazo e, com pouco espaco, os mais antigos. Nunca os suspeitos."""
    limite = time.strftime("%Y%m%d-%H%M%S", time.localtime(time.time() - int(E.get("GUARDAR_DIAS", "15")) * 86400))
    minimo, n = int(E.get("GUARDAR_LIVRE_MB", "1024")) * 1024 * 1024, 0
    for i in todos():
        with trava:
            if (ler(i) or {}).get("suspeito"):
                continue
            if i[:15] >= limite and shutil.disk_usage(PASTA).free >= minimo:
                break
            apagar(i)
            n += 1
    if n:
        log(f"guardados: {n} alerta(s) antigo(s) apagado(s)")


def mostrar_suspeitos(avisar):
    marcados = [i for i in todos() if (ler(i) or {}).get("suspeito")]
    if not marcados:
        avisar({"text": "Nenhum alerta marcado como suspeito."})
        return
    extra = " Mostro os 10 mais recentes." if len(marcados) > 10 else ""
    avisar({"text": f"Alertas marcados como suspeito: {len(marcados)}.{extra}"})
    for i in marcados[-10:]:
        campos = {"caption": ler(i)["legenda"], "reply_markup": botao(i, True)}
        for ext, metodo, arq in (("mp4", "sendVideo", ("video", "clipe.mp4", "video/mp4")), ("jpg", "sendPhoto", ("photo", "foto.jpg", "image/jpeg"))):
            if os.path.exists(caminho(i, ext)):
                with open(caminho(i, ext), "rb") as f:
                    avisar(campos, metodo, (*arq, f.read()))
                break


def tratar(u, telegram, avisar):
    """Uma novidade do Telegram. So obedece a conversa que recebe os alertas."""
    q, m = u.get("callback_query"), u.get("message")
    if q:
        msg, dado = q.get("message") or {}, q.get("data") or ""
        acao, _, i = dado.partition(":")
        if str((msg.get("chat") or {}).get("id")) != E["CHAT_ID"] or acao not in ("s", "n") or not ID.fullmatch(i):
            return
        ok = marcar(i, acao == "s")
        texto = "Este alerta ja foi apagado do aparelho." if not ok else \
            "Marcado. Nao sera apagado do aparelho." if acao == "s" else "Desmarcado."
        telegram(E["BOT_TOKEN"], "answerCallbackQuery", {"callback_query_id": q["id"], "text": texto})
        if ok:
            telegram(E["BOT_TOKEN"], "editMessageReplyMarkup",
                     {"chat_id": E["CHAT_ID"], "message_id": msg["message_id"], "reply_markup": botao(i, acao == "s")})
    elif m and str((m.get("chat") or {}).get("id")) == E["CHAT_ID"]:
        if (m.get("text") or "").split("@")[0].strip().lower() in ("/suspeitos", "suspeitos"):
            mostrar_suspeitos(avisar)


def ouvir(telegram, avisar, log):
    proximo = 0
    while True:
        try:
            r = telegram(E["BOT_TOKEN"], "getUpdates", {"timeout": 25, "offset": proximo,
                         "allowed_updates": '["message","callback_query"]'}, espera=40)
            if not r.get("ok"):
                log("botoes do Telegram:", r.get("description"))
                time.sleep(30)
                continue
            for u in r["result"]:
                proximo = u["update_id"] + 1
                try:
                    tratar(u, telegram, avisar)
                except (ValueError, KeyError, TypeError) as e:
                    log("botoes do Telegram: ignorei uma mensagem:", type(e).__name__)
        except (OSError, ValueError, KeyError):
            time.sleep(15)


def faxina(log):
    while True:
        try:
            if os.path.isdir(PASTA):
                limpar(log)
        except (OSError, ValueError) as e:
            log("guardados: nao consegui limpar:", type(e).__name__)
        time.sleep(1800)


def ligar(telegram, avisar, log):
    threading.Thread(target=ouvir, args=(telegram, avisar, log), daemon=True).start()
    threading.Thread(target=faxina, args=(log,), daemon=True).start()

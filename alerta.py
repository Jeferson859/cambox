#!/usr/bin/env python3
"""Escuta o alarme de movimento de cada camera (DVRIP, porta 34567) e avisa no Telegram.
So usa a biblioteca padrao. As configuracoes chegam pelo ambiente (ver alerta.sh)."""
import collections, hashlib, json, os, queue, socket, struct, subprocess, sys, threading, time
import urllib.error, urllib.request, uuid
import guarda

E = os.environ
D = os.path.dirname(os.path.abspath(__file__))
API = E.get("TELEGRAM_API", "https://api.telegram.org")
PORTA_DVRIP = int(E.get("PORTA_DVRIP", "34567"))
NOMES = {"VideoMotion": "Movimento", "HumanDetect": "Pessoa detectada", "appEventHumanDetectAlarm": "Pessoa detectada",
         "VideoBlind": "Camera tampada", "VideoLoss": "Sem imagem", "StorageNotExist": "Sem cartao SD"}
# avisos sobre o cartao SD nao sao movimento
IGNORAR = {"StorageNotExist", "StorageLowSpace", "StorageFailure"}


_resolver = socket.getaddrinfo


def ipv4_primeiro(*a, **k):
    """O IPv6 ate o Telegram pode travar em algumas redes: tenta IPv4 antes."""
    return sorted(_resolver(*a, **k), key=lambda r: r[0] != socket.AF_INET)


socket.getaddrinfo = ipv4_primeiro


def log(*a):
    print(time.strftime("%d/%m %H:%M:%S"), *a, flush=True)


class SenhaErrada(Exception):
    pass


def hash_senha(s):
    m = hashlib.md5(s.encode()).digest()
    t = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
    return "".join(t[(m[2 * i] + m[2 * i + 1]) % 62] for i in range(8))


class Camera:
    def __init__(self, host, user, senha):
        self.user, self.senha, self.sid, self.seq, self.buf = user, senha, 0, 0, b""
        self.s = socket.create_connection((host, PORTA_DVRIP), 8)

    def fechar(self):
        self.s.close()

    def enviar(self, msg, corpo):
        b = json.dumps(corpo).encode() + b"\n\0"
        self.s.sendall(struct.pack("<BBHIIBBHI", 255, 0, 0, self.sid, self.seq, 0, 0, msg, len(b)) + b)
        self.seq += 1

    def receber(self, espera):
        """Devolve (id, corpo) ou None se nada chegar em `espera` segundos."""
        fim = time.monotonic() + espera
        while True:
            if len(self.buf) >= 20:
                if self.buf[0] != 255:
                    raise ConnectionError("resposta fora do formato DVRIP")
                msg, tam = struct.unpack("<HI", self.buf[14:20])
                if tam > 8_000_000:
                    raise ConnectionError("tamanho de mensagem invalido")
                if len(self.buf) >= 20 + tam:
                    corpo, self.buf = self.buf[20:20 + tam], self.buf[20 + tam:]
                    return msg, corpo
            falta = fim - time.monotonic()
            if falta <= 0:
                return None
            self.s.settimeout(falta)
            try:
                d = self.s.recv(65536)
            except socket.timeout:
                return None
            if not d:
                raise ConnectionError("a camera fechou a conexao")
            self.buf += d

    def pedir(self, msg, corpo, espera=8):
        self.enviar(msg, corpo)
        fim = time.monotonic() + espera
        while time.monotonic() < fim:
            r = self.receber(fim - time.monotonic())
            if r and r[0] == msg + 1:
                return ler_json(r[1])
        raise ConnectionError(f"a camera nao respondeu ao comando {msg}")

    def sessao(self):
        return "0x%08x" % self.sid

    def login(self):
        r = self.pedir(1000, {"EncryptType": "MD5", "LoginType": "DVRIP-Web",
                              "UserName": self.user, "PassWord": hash_senha(self.senha)})
        ret = r.get("Ret")
        if ret in (100, 515):
            self.sid = int(str(r["SessionID"]), 16)
            return
        if ret in (106, 203, 205, 206):
            raise SenhaErrada(f"usuario ou senha recusados, ou usuario bloqueado (codigo {ret})")
        raise ConnectionError(f"login recusado (codigo {ret})")

    def config(self, nome):
        return self.pedir(1042, {"Name": nome, "SessionID": self.sessao()})

    def canais(self):
        """Quantas lentes a camera tem."""
        try:
            v = self.config("Detect.MotionDetect").get("Detect.MotionDetect")
        except OSError:
            return 1
        return len(v) if isinstance(v, list) and v else 1

    def ve_pessoa(self):
        """Por lente: a camera sabe separar pessoa de outros movimentos?"""
        try:
            v = self.config("Detect.HumanDetection").get("Detect.HumanDetection")
        except OSError:
            return []
        return [isinstance(x, dict) and x.get("Enable") is True for x in (v if isinstance(v, list) else [v])]

    def abrir_video(self, canal):
        """Pede o video ao vivo de uma lente; ele chega em mensagens 1412."""
        def cmd(acao):
            return {"Name": "OPMonitor", "SessionID": self.sessao(), "OPMonitor": {"Action": acao, "Parameter": {
                "Channel": canal, "CombinMode": "NONE", "TransMode": "TCP",
                "StreamType": "Main" if E.get("STREAM", "1") == "0" else "Extra1"}}}
        r = self.pedir(1413, cmd("Claim"))
        if r.get("Ret") != 100:
            raise ConnectionError(f"video recusado (codigo {r.get('Ret')})")
        self.enviar(1410, cmd("Start"))

    def foto(self, canal=0):
        """Foto pela propria camera (OPSNAP)."""
        self.enviar(1560, {"Name": "OPSNAP", "SessionID": self.sessao(), "OPSNAP": {"Channel": canal}})
        dados, fim = b"", time.monotonic() + 10
        while time.monotonic() < fim:
            r = self.receber(fim - time.monotonic())
            if r and r[0] == 1561:
                if not dados and r[1][:1] == b"{":
                    return None
                dados += r[1]
                a, z = dados.find(b"\xff\xd8"), dados.rfind(b"\xff\xd9")
                if a >= 0 and z > a:
                    return dados[a:z + 2]
        return None


class Separador:
    """Tira os cabecalhos da camera. Entrega quadros (tipo, dados): "chave", "video" ou "som" (G.711A 8 kHz)."""
    def __init__(self):
        self.b, self.codec, self.fps = b"", "", 15

    def por(self, novo):
        b, i, saida = self.b + novo, 0, []
        while i + 16 <= len(b):
            t = b[i + 3]
            if b[i:i + 3] != b"\0\0\1" or t not in (0xF9, 0xFA, 0xFC, 0xFD, 0xFE):
                j = b.find(b"\0\0\1", i + 1)
                i = j if j >= 0 else len(b) - 2
                continue
            chave = t in (0xFC, 0xFE)
            cab = 16 if chave else 8
            tam = struct.unpack_from("<I", b, i + 12)[0] if chave else \
                struct.unpack_from("<I", b, i + 4)[0] if t == 0xFD else struct.unpack_from("<H", b, i + 6)[0]
            if tam > 4_000_000:
                i += 1
                continue
            if i + cab + tam > len(b):
                break
            dados = b[i + cab:i + cab + tam]
            if chave:
                self.codec = "hevc" if b[i + 4] & 15 == 3 or b[i + 4] == 0x12 else "h264"
                self.fps = b[i + 5] & 31 or 15
                saida.append(("chave", dados))
            elif t == 0xFD:
                saida.append(("video", dados))
            elif t == 0xFA and b[i + 4] == 0x0E and b[i + 5] == 2:
                saida.append(("som", dados))
            i += cab + tam
        self.b = b[i:]
        return saida


class Fita:
    """Recebe o video de uma lente sem parar e guarda na memoria so os ultimos segundos."""
    GUARDA = 180

    def __init__(self, c, canal):
        self.c, self.canal, self.quadros, self.trava = c, canal, collections.deque(), threading.Lock()
        self.codec, self.fps, self.parar = "", 15, False
        threading.Thread(target=self.rodar, daemon=True).start()

    def rodar(self):
        espera = 5
        while not self.parar:
            cam = None
            try:
                cam = Camera(self.c["host"], self.c["user"], self.c["senha"])
                cam.login()
                cam.abrir_video(self.canal)
                sep, ka, sinal = Separador(), time.monotonic(), time.monotonic()
                with self.trava:
                    self.quadros.clear()   # nao emenda video de antes da queda
                while not self.parar:
                    r = cam.receber(2)
                    agora = time.monotonic()
                    if r and r[0] == 1412:
                        novos = sep.por(r[1])
                        if novos:
                            sinal, espera = agora, 5
                            with self.trava:
                                self.codec, self.fps = sep.codec, sep.fps
                                self.quadros.extend((agora, tipo, d) for tipo, d in novos)
                                while self.quadros[0][0] < agora - self.GUARDA:
                                    self.quadros.popleft()
                    if agora - ka >= 10:
                        cam.enviar(1006, {"Name": "KeepAlive", "SessionID": cam.sessao()})
                        ka = agora
                    if agora - sinal > 15:
                        raise ConnectionError("o video parou de chegar")
            except SenhaErrada:
                espera = 600
            except (OSError, ValueError, KeyError) as e:
                log(f"[{self.c['id']}] video de {nome_lente(self.c, self.canal)}: {e}. Tento de novo em {espera} s")
            finally:
                if cam:
                    cam.fechar()
            if not self.parar:
                time.sleep(espera)
                espera = min(espera * 2, 60)

    def cortar(self, inicio, fim):
        """Espera o video chegar ate `fim` e devolve os quadros, comecando num quadro completo."""
        while time.monotonic() < fim + 5:
            with self.trava:
                if self.quadros and self.quadros[-1][0] >= fim:
                    break
            time.sleep(0.2)
        with self.trava:
            q = [x for x in self.quadros if x[0] <= fim]
        chaves = [i for i, x in enumerate(q) if x[1] == "chave"]
        if not chaves:
            return []
        return q[max([i for i in chaves if q[i][0] <= inicio], default=chaves[0]):]


FITAS = {}


def fita(c, canal):
    k = (c["id"], canal)
    if k not in FITAS:
        FITAS[k] = Fita(c, canal)
    return FITAS[k]


def ler_json(b):
    try:
        r = json.loads(b.rstrip(b"\n\0 ").decode("utf-8", "replace"))
        return r if isinstance(r, dict) else {}
    except ValueError:
        return {}


def telegram(token, metodo, campos, arquivo=None, espera=None):
    """arquivo = (campo, nome, tipo, bytes)"""
    lim = uuid.uuid4().hex
    p = [f'--{lim}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode() for k, v in campos.items()]
    if arquivo:
        c, nome, tipo, dados = arquivo
        p += [f'--{lim}\r\nContent-Disposition: form-data; name="{c}"; filename="{nome}"\r\nContent-Type: {tipo}\r\n\r\n'.encode(), dados, b"\r\n"]
    p.append(f"--{lim}--\r\n".encode())
    if len(p) == 1:   # sem campos: o Telegram recusa multipart vazio (HTTP 400)
        req = urllib.request.Request(f"{API}/bot{token}/{metodo}")
    else:
        req = urllib.request.Request(f"{API}/bot{token}/{metodo}", b"".join(p),
                                     {"Content-Type": f"multipart/form-data; boundary={lim}"})
    try:
        with urllib.request.urlopen(req, timeout=espera or (120 if arquivo else 20)) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        try:
            return json.load(e)
        except ValueError:
            return {"ok": False, "description": f"HTTP {e.code}"}


def avisar(campos, metodo="sendMessage", arquivo=None):
    """Envia com novas tentativas. Nunca mostra o token no log."""
    for t in range(6):
        try:
            r = telegram(E["BOT_TOKEN"], metodo, {"chat_id": E["CHAT_ID"], **campos}, arquivo)
            if r.get("ok"):
                return True
            log("Telegram recusou:", r.get("description"))
            if r.get("error_code") in (400, 401, 403, 404, 413):
                return False
            espera = (r.get("parameters") or {}).get("retry_after", 10)
        except OSError as e:
            log("sem conexao com o Telegram:", type(e).__name__)
            espera = 10 * (t + 1)
        time.sleep(espera)
    return False


def rtsp(c):
    return E.get("RTSP_TESTE") or f"rtsp://{c['host']}:554/user={c['user']}&password={c['senha']}&channel=1&stream={E.get('STREAM', '1')}.sdp"


def ffmpeg(c, saida, args, limite, entrada=None):
    if entrada is None:
        entrada = ([] if E.get("RTSP_TESTE") else ["-rtsp_transport", "tcp", "-timeout", "8000000"]) + ["-i", rtsp(c)]
    try:
        r = subprocess.run(["ffmpeg", "-nostdin", "-y", "-hide_banner", "-loglevel", "error", *entrada, *args, saida],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=limite)
        if r.returncode == 0 and os.path.getsize(saida) > 500:
            with open(saida, "rb") as f:
                return f.read()
    except (OSError, subprocess.TimeoutExpired):
        pass
    finally:
        if os.path.exists(saida):
            os.remove(saida)
    return None


def nome_lente(c, canal):
    n = c.get("lentes") or []
    if canal < len(n):
        return n[canal]
    return c["nome"] if canal == 0 else f"{c['nome']} lente {canal + 1}"


def tirar_foto(c, canal=0):
    """Pede a foto a propria camera, que e mais rapido. Se falhar, a lente 1 ainda tem o RTSP."""
    try:
        cam = Camera(c["host"], c["user"], c["senha"])
        try:
            cam.login()
            f = cam.foto(canal)
        finally:
            cam.fechar()
    except (OSError, SenhaErrada, ValueError, KeyError):
        f = None
    if f or canal:
        return f
    os.makedirs(f"{D}/tmp", exist_ok=True)
    return ffmpeg(c, f"{D}/tmp/{c['id']}.jpg", ["-frames:v", "1", "-q:v", "4"], 25)


def gravar_clipe(c, canal, inicio, fim):
    """Clipe entre dois instantes (time.monotonic), que podem ja ter passado."""
    os.makedirs(f"{D}/tmp", exist_ok=True)
    base = f"{D}/tmp/{c['id']}-{canal}"
    f = fita(c, canal)
    q = f.cortar(inicio, fim)
    try:
        if q:
            # o microfone e um so, e a camera manda o som apenas na lente 1
            som = q if canal == 0 else [x for x in fita(c, 0).cortar(inicio, fim) if x[0] >= q[0][0]]
            som = b"".join(x[2] for x in som if x[1] == "som")
            with open(base + ".bruto", "wb") as a:
                a.write(b"".join(x[2] for x in q if x[1] != "som"))
            audio = []
            if som:
                with open(base + ".som", "wb") as a:
                    a.write(som)
                audio = ["-f", "alaw", "-ar", "8000", "-ac", "1", "-i", base + ".som"]
            # hvc1: sem essa marca o iPhone nao abre video H.265
            marca = ["-tag:v", "hvc1"] if f.codec == "hevc" else []
            v = ffmpeg(c, base + ".mp4", ["-c:v", "copy", *marca, "-c:a", "aac", "-b:a", "32k", "-movflags", "+faststart"], 40,
                       ["-f", f.codec, "-framerate", str(f.fps), "-i", base + ".bruto", *audio])
            if v:
                return v
    finally:
        for x in (".bruto", ".som"):
            if os.path.exists(base + x):
                os.remove(base + x)
    if canal == 0:   # plano B: RTSP, que so grava a partir de agora
        seg = max(5, int(fim - inicio))
        for marca in (["-tag:v", "hvc1"], []):   # H.264 recusa a marca e vai sem ela
            v = ffmpeg(c, base + ".mp4", ["-t", str(seg), "-c:v", "copy", *marca, "-c:a", "aac", "-b:a", "32k", "-movflags", "+faststart"], seg + 40)
            if v:
                return v
    return None


class Aviso:
    """Um acontecimento numa lente. Dura enquanto a pessoa estiver na imagem, ate MAXIMO segundos."""
    def __init__(self, evento, t):
        self.evento, self.t, self.ultimo, self.ativo = evento, t, t, True
        self.hora = time.strftime("%d/%m %H:%M:%S")
        self.depois = max(5, int(E.get("CLIPE_SEG", "15")) - int(E.get("ANTES", "5")))
        self.maximo = int(E.get("MAXIMO", "60"))

    def fim(self):
        visto = time.monotonic() if self.ativo else self.ultimo
        return min(self.t + self.maximo, visto + self.depois)


def processar(c, canal, fila):
    """Um por lente: foto na hora, depois um clipe que comeca ANTES segundos antes do aviso."""
    seg, antes = int(E.get("CLIPE_SEG", "15")), int(E.get("ANTES", "5"))
    while True:
        av = fila.get()
        evento, hora, t = av.evento, av.hora, av.t
        try:
            leg = f"{NOMES.get(evento, evento)} - {nome_lente(c, canal)} - {hora}"
            foto = tirar_foto(c, canal)
            i = guarda.novo_id(c["id"], canal)
            bt = {"reply_markup": guarda.botao(i)} if guarda.salvar(i, leg, foto) else {}
            if foto:
                ok = avisar({"caption": leg, **bt}, "sendPhoto", ("photo", "foto.jpg", "image/jpeg", foto))
            else:
                ok = avisar({"text": leg + " (nao consegui tirar a foto)", **bt})
            log(f"[{c['id']}] alerta {'enviado' if ok else 'NAO enviado'}: {leg}")
            if seg > 0:
                while time.monotonic() < av.fim():
                    time.sleep(0.3)
                v = gravar_clipe(c, canal, t - antes, av.fim())
                if v and len(v) < 50 * 1024 * 1024:
                    guarda.salvar(i, video=v)
                    if (guarda.ler(i) or {}).get("suspeito"):   # ja marcou pela foto
                        bt = {"reply_markup": guarda.botao(i, True)}
                    avisar({"caption": leg, "supports_streaming": "true", **bt}, "sendVideo", ("video", "clipe.mp4", "video/mp4", v))
                else:
                    log(f"[{c['id']}] sem clipe desta vez")
        except Exception as e:
            log(f"[{c['id']}] erro no alerta: {type(e).__name__}")


def escutar(c):
    filas, avisos, ignorado = {}, {}, {}   # por lente
    so_pessoa, espera = E.get("SO_PESSOA", "1") == "1", 5
    while True:
        cam = None
        try:
            cam = Camera(c["host"], c["user"], c["senha"])
            cam.login()
            if int(E.get("CLIPE_SEG", "15")) > 0:
                for i in range(max(cam.canais(), len(c["lentes"]))):
                    fita(c, i)   # ja comeca a guardar os ultimos segundos
            pessoa = cam.ve_pessoa() if so_pessoa else []
            cam.enviar(1500, {"Name": "", "SessionID": cam.sessao()})   # pede os alarmes
            log(f"[{c['id']}] conectado, esperando movimento")
            espera, sinal, ka = 5, time.monotonic(), time.monotonic()
            while True:
                r = cam.receber(5)
                agora = time.monotonic()
                if r:
                    sinal = agora
                    if r[0] == 1504:
                        a = ler_json(r[1]).get("AlarmInfo") or {}
                        ev = a.get("Event", "?")
                        canal = a.get("Channel") if isinstance(a.get("Channel"), int) else 0
                        av = avisos.get(canal)
                        filtra = canal < len(pessoa) and pessoa[canal]
                        if ev in IGNORAR or (filtra and ev == "VideoMotion"):
                            if ev == "VideoMotion" and a.get("Status") == "Start" and agora - ignorado.get(canal, -1e9) > 600:
                                ignorado[canal] = agora
                                log(f"[{c['id']}] {nome_lente(c, canal)}: movimento sem pessoa, nao avisei")
                        elif a.get("Status") == "Stop":
                            if av and av.ativo and ev == av.evento:
                                av.ativo, av.ultimo = False, agora
                        elif a.get("Status") == "Start":
                            if av and agora < av.fim():   # a mesma visita: so estica o video
                                av.ativo, av.ultimo, av.evento = True, agora, ev
                            else:
                                av = avisos[canal] = Aviso(ev, agora)
                                if canal not in filas:
                                    filas[canal] = queue.Queue(maxsize=10)
                                    threading.Thread(target=processar, args=(c, canal, filas[canal]), daemon=True).start()
                                log(f"[{c['id']}] {nome_lente(c, canal)}: a camera avisou {ev}")
                                try:
                                    filas[canal].put_nowait(av)
                                except queue.Full:
                                    log(f"[{c['id']}] muitos alertas esperando, este foi pulado")
                if agora - ka >= 20:
                    cam.enviar(1006, {"Name": "KeepAlive", "SessionID": cam.sessao()})
                    ka = agora
                if agora - sinal > 70:
                    raise ConnectionError("a camera parou de responder")
        except SenhaErrada as e:
            log(f"[{c['id']}] {e}. Espero 10 min para nao bloquear a camera")
            espera = 600
        except (OSError, ValueError, KeyError) as e:
            log(f"[{c['id']}] {e}. Tento de novo em {espera} s")
        finally:
            if cam:
                cam.fechar()
        time.sleep(espera)
        espera = min(max(espera, 5) * 2, 60)


def cameras():
    r = []
    for i in E["CAMERAS"].split():
        u = i.upper()
        r.append({"id": i, "host": E[u + "_HOST"], "user": E[u + "_USER"], "senha": E[u + "_PASS"], "nome": E[u + "_NOME"],
                  "lentes": [x for x in E.get(u + "_LENTES", "").split("/") if x]})
    return r


def ligado(o):
    if isinstance(o, dict):
        return o.get("Enable") is True or any(ligado(v) for v in o.values())
    return isinstance(o, list) and any(ligado(v) for v in o)


def testar():
    tudo = True
    for c in cameras():
        print(f"== {c['nome']} ({c['host']})")
        try:
            cam = Camera(c["host"], c["user"], c["senha"])
            try:
                cam.login()
                print("   login: OK")
                mov = any(ligado(cam.config(n)) for n in ("Detect.MotionDetect", "Detect.HumanDetection"))
                print("   deteccao de movimento:", "LIGADA" if mov else "DESLIGADA -> ligue no app iCSee (Alarme)")
                tudo &= mov
                n = max(cam.canais(), len(c["lentes"]))
                print("   lentes:", n)
            finally:
                cam.fechar()
        except (OSError, SenhaErrada, ValueError, KeyError) as e:
            print("   FALHOU:", e)
            tudo = False
            continue
        for canal in range(n):
            leg = "Teste - " + nome_lente(c, canal)
            print(f"   -- {nome_lente(c, canal)}")
            foto = tirar_foto(c, canal)
            print("   foto:", "OK" if foto else "FALHOU (o alerta chega so com texto)")
            ok = avisar({"caption": leg}, "sendPhoto", ("photo", "foto.jpg", "image/jpeg", foto)) if foto else avisar({"text": leg})
            print("   Telegram:", "OK, veja a mensagem" if ok else "FALHOU")
            tudo &= bool(ok)
            if int(E.get("CLIPE_SEG", "15")) > 0:
                agora = time.monotonic()
                v = gravar_clipe(c, canal, agora, agora + 6)
                ok = v and avisar({"caption": leg}, "sendVideo", ("video", "clipe.mp4", "video/mp4", v))
                print("   video:", "OK" if ok else "FALHOU (os alertas vao so com foto)")
    return tudo


if __name__ == "__main__":
    if sys.argv[1:] == ["testar"]:
        sys.exit(0 if testar() else 1)
    log("alerta de movimento ligado")
    guarda.ligar(telegram, avisar, log)
    for c in cameras():
        threading.Thread(target=escutar, args=(c,), daemon=True).start()
    while True:
        time.sleep(3600)

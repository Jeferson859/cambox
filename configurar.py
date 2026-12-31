#!/usr/bin/env python3
"""Assistente: acha a camera na rede, liga o Telegram e escreve config.sh e segredos.sh."""
import getpass, json, os, re, secrets, shlex, shutil, socket, subprocess, sys, threading, urllib.parse
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import alerta

D = alerta.D


def perguntar(t, padrao=""):
    r = input(f"{t}{f' [{padrao}]' if padrao else ''}: ").strip()
    return r or padrao


def sim(t, padrao="s"):
    return perguntar(t + " (s/n)", padrao).lower().startswith("s")


def meu_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("192.0.2.1", 9))   # nao envia nada: so descobre o IP deste celular
        return s.getsockname()[0]
    except OSError:
        return None
    finally:
        s.close()


def procurar():
    meu = meu_ip()
    if not meu:
        return []
    base = meu.rsplit(".", 1)[0]

    def ve(ip):
        try:
            socket.create_connection((ip, alerta.PORTA_DVRIP), 1.5).close()
            return ip
        except OSError:
            return None
    print(f"Procurando cameras em {base}.x ...")
    with ThreadPoolExecutor(64) as p:
        return [i for i in p.map(ve, [f"{base}.{n}" for n in range(1, 255)]) if i]


def pedir_camera(n, livres):
    print(f"\n--- Camera {n} ---")
    ip, lentes = perguntar("IP da camera", livres[0] if livres else ""), 1
    while not re.fullmatch(r"\d{1,3}(\.\d{1,3}){3}", ip):
        ip = perguntar("IP invalido. Exemplo: 192.168.1.50")
    nome = perguntar("Nome dela (ex.: Portao)", f"Camera {n}")
    while True:
        user = perguntar("Usuario da camera", "admin")
        senha = getpass.getpass("Senha da camera (nao aparece ao digitar): ")
        try:
            c = alerta.Camera(ip, user, senha)
            try:
                c.login()
                lentes = c.canais()
            finally:
                c.fechar()
            print("Login OK!")
        except (OSError, alerta.SenhaErrada, ValueError, KeyError) as e:
            print("Nao entrou:", e)
            if sim("Tentar outro usuario/senha?"):
                continue
            if not sim("Salvar assim mesmo?", "n"):
                sys.exit("Cancelado, nada foi salvo.")
        nomes = []
        if lentes > 1:
            print(f"Esta camera tem {lentes} lentes. De um nome a cada uma.")
            nomes = [perguntar(f"Nome da lente {i + 1}", f"{nome} {i + 1}").replace("/", "-") for i in range(lentes)]
        return {"host": ip, "nome": nome, "user": user, "senha": senha, "lentes": nomes}


def ler_salvo():
    """Le config.sh e segredos.sh de uma configuracao anterior. Devolve (cameras, token, chat)."""
    v = {}
    try:
        for nome in ("config.sh", "segredos.sh"):
            with open(os.path.join(D, nome)) as f:
                for linha in f:
                    for parte in shlex.split(linha, comments=True)[:1]:
                        k, _, x = parte.partition("=")
                        v[k] = x
        cams = [{"host": v[u + "_HOST"], "nome": v[u + "_NOME"], "user": v[u + "_USER"], "senha": v[u + "_PASS"],
                 "lentes": [x for x in v.get(u + "_LENTES", "").split("/") if x]} for u in v["CAMERAS"].upper().split()]
        return cams, v["BOT_TOKEN"], v["CHAT_ID"]
    except (OSError, KeyError, ValueError):
        return [], None, None


PAGINA = """<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width">
<title>CamBox</title><body style="font:20px sans-serif;margin:24px"><h2>CamBox</h2><p>%s</p>
<form method=post><textarea name=t rows=5 style="width:100%%;font-size:18px" autocapitalize=off autocorrect=off></textarea>
<p><button style="font-size:22px;padding:12px 24px">Enviar</button></form>"""


def receber_token(porta=8080):
    """Abre uma pagina neste celular para colar o token a partir de outro. Devolve (token, usuario do bot)."""
    codigo = f"/{secrets.randbelow(9000) + 1000}"
    pronto, achado = threading.Event(), []

    class Pagina(BaseHTTPRequestHandler):
        timeout = 30

        def log_message(self, *a):   # nada de log: o token nao pode aparecer
            pass

        def responder(self, texto, status=200):
            b = (PAGINA % texto).encode()
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(b)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(b)

        def do_GET(self):
            if self.path != codigo:
                return self.send_error(404)
            self.responder("Cole aqui a mensagem do BotFather com o token e toque em Enviar.")

        def do_POST(self):
            if self.path != codigo:
                return self.send_error(404)
            n = min(int(self.headers.get("Content-Length") or 0), 20000)
            campos = urllib.parse.parse_qs(self.rfile.read(n).decode("utf-8", "replace"))
            m = re.search(r"\d{6,}:[\w-]{30,}", campos.get("t", [""])[0], re.A)
            if not m:
                return self.responder("Nao achei um token nesse texto. Copie a mensagem inteira do BotFather.")
            try:
                r = alerta.telegram(m[0], "getMe", {})
            except OSError:
                return self.responder("O celular da camera nao alcancou o Telegram. Tente de novo.")
            if not r.get("ok"):
                return self.responder("O Telegram recusou esse token. Copie de novo do BotFather.")
            self.responder("Token certo! Pode fechar esta pagina e voltar ao Termux.")
            achado.append((m[0], r["result"]["username"]))
            pronto.set()

    srv = ThreadingHTTPServer(("0.0.0.0", porta), Pagina)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        print("No iPhone, no mesmo Wi-Fi, abra o Safari e digite:\n")
        print(f"   http://{meu_ip()}:{srv.server_address[1]}{codigo}\n")
        print("Cole la o token do bot. Estou esperando...", flush=True)
        pronto.wait()
    finally:
        srv.shutdown()
        srv.server_close()
    return achado[0]


def pedir_telegram():
    print("\n--- Telegram ---")
    if shutil.which("bash"):   # o alerta ligado leria o "oi" antes daqui; o configurar.sh religa no fim
        subprocess.run(["bash", os.path.join(D, "parar.sh")], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    token, bot = receber_token()
    print(f"Bot @{bot} OK.")
    print("Agora, no Telegram, abra esse bot e mande: oi")
    while True:
        input("Depois de mandar, aperte Enter aqui...")
        try:
            ups = alerta.telegram(token, "getUpdates", {"allowed_updates": '["message","channel_post","callback_query"]'}).get("result", [])
        except OSError:
            ups = []
        vistos = {}
        for u in ups:
            m = u.get("message") or u.get("channel_post")
            if m:
                c = m["chat"]
                vistos[c["id"]] = c.get("title") or " ".join(filter(None, [c.get("first_name"), c.get("last_name")]))
        for cid, nome in reversed(list(vistos.items())):
            if sim(f"Mandar os alertas para \"{nome}\"?"):
                return token, str(cid)
        print("Nao achei a mensagem. Mande outra ao bot.")


def salvar(nome, linhas):
    cam = os.path.join(D, nome)
    fd = os.open(cam + ".novo", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write("\n".join(linhas) + "\n")
    os.replace(cam + ".novo", cam)


def pedir_cameras(cams):
    achadas = procurar()
    print("Achei: " + ", ".join(achadas) if achadas else "Nao achei nenhuma. Veja o IP no roteador.")
    while True:
        livres = [i for i in achadas if i not in [c["host"] for c in cams]]
        if cams and not sim("\nAdicionar outra camera" + (f" ({livres[0]})" if livres else "") + "?", "s" if livres else "n"):
            return cams
        cams.append(pedir_camera(len(cams) + 1, livres))


def main():
    parcial = os.path.join(D, "segredos.parcial")   # cameras ja digitadas, se parou no Telegram
    cams, token, chat = ler_salvo()
    if cams and not sim("Manter as cameras ja configuradas (" + ", ".join(c["nome"] for c in cams) + ")?"):
        cams = []
    completo = False
    if os.path.exists(parcial):
        with open(parcial) as f:
            digitadas = json.load(f)
        if sim("Usar as cameras ja digitadas (" + ", ".join(c["nome"] for c in digitadas) + ")?"):
            cams, completo = digitadas, True
    if not completo:
        cams = pedir_cameras(cams)
        salvar("segredos.parcial", [json.dumps(cams)])
    if not token or not sim("\nUsar o mesmo bot do Telegram?"):
        token, chat = pedir_telegram()
    grava = sim("\nAlem dos alertas, gravar o tempo todo e mandar tudo ao Telegram? (gasta muita internet)", "n")
    q = shlex.quote
    ids = [f"camera{i + 1}" for i in range(len(cams))]
    conf = ["# Criado pelo configurar.sh", f'CAMERAS="{" ".join(ids)}"']
    seg = ["# NAO compartilhe este arquivo"]
    for i, c in zip(ids, cams):
        u = i.upper()
        conf += [f"{u}_HOST={q(c['host'])}", f"{u}_NOME={q(c['nome'])}"]
        if c.get("lentes"):
            conf.append(f"{u}_LENTES={q('/'.join(c['lentes']))}")
        seg += [f"{u}_USER={q(c['user'])}", f"{u}_PASS={q(c['senha'])}"]
    conf += [f"CHAT_ID={q(chat)}", "",
             "# Alerta de movimento",
             "ALERTA=1        # 1 = liga, 0 = desliga",
             "SO_PESSOA=1     # 1 = so avisa quando a camera reconhece uma pessoa, 0 = qualquer movimento",
             f"CLIPE_SEG={0 if grava else 15}    # duracao do video, em segundos (0 = so foto); estica enquanto a pessoa estiver la",
             "MAXIMO=60       # tamanho maximo do video depois do aviso, em segundos",
             "ANTES=5         # quantos desses segundos sao de antes do aviso", "",
             "# Gravacao continua",
             f"GRAVAR={int(grava)}        # 1 = liga, 0 = desliga",
             "STREAM=1        # 1 = imagem leve, 0 = qualidade maxima",
             "VIDEO=copy", "SEG=300         # duracao de cada clipe", "CICLO=600       # comeca um clipe a cada tantos segundos",
             "MIN_LIVRE_MB=500"]
    seg.append(f"BOT_TOKEN={q(token)}")
    salvar("config.sh", conf)
    salvar("segredos.sh", seg)
    os.remove(parcial)
    print("\nConfiguracao salva.")


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        sys.exit("\nCancelado, nada foi salvo.")

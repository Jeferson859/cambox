#!/usr/bin/env python3
"""Busca versoes novas do CamBox no GitHub, confere, instala e religa. Se a nova nao ficar de pe, volta a anterior.
Nunca mexe em config.sh nem em segredos.sh."""
import io, json, os, re, shutil, subprocess, sys, tarfile, time, urllib.request
import alerta

REPO = os.environ.get("REPO", "Jeferson859/cambox")
D = alerta.D
CADA = 600         # segundos entre as consultas
ANTERIOR, PROVA, RUIM, VERSAO = (os.path.join(D, x) for x in ("anterior", "tmp/provando", "tmp/versao-ruim", "tmp/versao"))
log = alerta.log


def ler(p):
    try:
        with open(p) as f:
            return f.read().strip()
    except OSError:
        return ""


def gravar(p, texto):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w") as f:
        f.write(texto)


def baixar(url, limite=5_000_000):
    req = urllib.request.Request(url, headers={"User-Agent": "cambox"})
    with urllib.request.urlopen(req, timeout=30) as r:
        b = r.read(limite + 1)
    if len(b) > limite:
        raise ValueError("arquivo grande demais")
    return b


def permitido(nome):
    return bool(re.fullmatch(r"[A-Za-z][\w-]*\.(py|sh|txt|md)|LICENSE|boot-iniciar-cambox", nome)) \
        and nome != "config.sh" and not nome.startswith("segredos")


def preparar(sha):
    """Baixa para tmp/novo e testa. Devolve a pasta."""
    novo = os.path.join(D, "tmp", "novo")
    shutil.rmtree(novo, ignore_errors=True)
    os.makedirs(novo)
    with tarfile.open(fileobj=io.BytesIO(baixar(f"https://codeload.github.com/{REPO}/tar.gz/{sha}")), mode="r:gz") as t:
        for m in t:
            partes = m.name.split("/")
            if m.isfile() and len(partes) == 2 and permitido(partes[1]) and m.size < 1_000_000:
                with open(os.path.join(novo, partes[1]), "wb") as f:
                    f.write(t.extractfile(m).read())
    for x in ("alerta.py", "alerta.sh", "atualizar.py", "atualizar.sh", "comum.sh", "iniciar.sh", "parar.sh"):
        if not os.path.exists(os.path.join(novo, x)):
            raise ValueError(f"falta {x} na versao nova")
    testes = [[sys.executable, "-c", "import sys; sys.path.insert(0, sys.argv[1]); import alerta, configurar, atualizar", novo]]
    if shutil.which("bash"):
        testes += [["bash", "-n", os.path.join(novo, x)] for x in os.listdir(novo) if x.endswith(".sh")]
    for t in testes:
        r = subprocess.run(t, capture_output=True, text=True, timeout=60)
        if r.returncode:
            raise ValueError("a versao nova tem erro: " + r.stderr.strip()[-200:])
    shutil.rmtree(os.path.join(novo, "__pycache__"), ignore_errors=True)
    return novo


def copiar(de, para):
    os.makedirs(para, exist_ok=True)
    for x in os.listdir(de):
        if permitido(x) and os.path.isfile(os.path.join(de, x)):
            shutil.copyfile(os.path.join(de, x), os.path.join(para, x + ".novo"))
            os.replace(os.path.join(para, x + ".novo"), os.path.join(para, x))


def religar():
    subprocess.Popen(["bash", os.path.join(D, "iniciar.sh")], start_new_session=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    sys.exit(0)   # o iniciar.sh abre um atualizador novo


def alerta_ligado():
    return subprocess.run(["pgrep", "-f", "cambox/alerta.py"], stdout=subprocess.DEVNULL).returncode == 0


def provar(espera=60):
    """Logo depois de atualizar: a versao nova ficou de pe?"""
    sha = ler(PROVA)
    if not sha:
        return
    ok = True
    for _ in range(4):
        time.sleep(espera / 4)
        ok = ok and alerta_ligado()
    os.remove(PROVA)
    if ok or os.environ.get("ALERTA") == "0":
        gravar(VERSAO, sha)
        log("versao nova funcionando:", sha[:7])
        alerta.avisar({"text": f"CamBox atualizado ({sha[:7]})."})
        return
    log("a versao nova nao ficou de pe, voltando a anterior:", sha[:7])
    gravar(RUIM, sha)
    copiar(ANTERIOR, D)
    alerta.avisar({"text": f"A atualizacao {sha[:7]} falhou. Voltei para a versao anterior."})
    religar()


def conferir():
    sha = json.loads(baixar(f"https://api.github.com/repos/{REPO}/commits/main"))["sha"]
    if not re.fullmatch(r"[0-9a-f]{40}", sha) or sha in (ler(VERSAO), ler(RUIM)):
        return
    log("versao nova encontrada:", sha[:7])
    try:
        novo = preparar(sha)
    except ValueError as e:
        log("nao instalei:", e)
        gravar(RUIM, sha)
        return
    shutil.rmtree(ANTERIOR, ignore_errors=True)
    copiar(D, ANTERIOR)
    copiar(novo, D)
    gravar(PROVA, sha)
    log("instalada, religando")
    religar()


if __name__ == "__main__":
    log("atualizacao automatica ligada")
    provar()
    while True:
        try:
            conferir()
        except (OSError, ValueError, KeyError, tarfile.TarError, subprocess.TimeoutExpired) as e:
            log("nao consegui conferir:", type(e).__name__)
        time.sleep(CADA)
"""Vincular un celular con este PC en un paso (ver docs/DISPOSITIVOS.md).

El administrador, sentado en este PC, genera un código de un solo uso (10 minutos) y lo muestra como QR y como enlace
`academia://vincular?v=1&n=<PC>&u=<dirección>&u=<otra>&c=<código>&fp=<huella>`. La app lo canjea por un token propio de
ese dispositivo, que se puede revocar.

Reglas:
* Del código y del token solo se guarda su SHA-256 (son aleatorios de 128 y 256 bits: no hace falta sal ni un hash lento).
* El perfil lo fija quien genera el código; quien canjea no puede elegirlo.
* Un código nuevo anula el anterior. Viven en memoria: reiniciar el servidor también los anula.
* La huella (`fp`) es el SHA-256 en hexadecimal de la clave pública del certificado (SPKI, lo mismo que fija OkHttp con
  `CertificatePinner`). Solo vale para las direcciones que no son `*.ts.net`: esas tienen un certificado público normal, que
  se valida por su autoridad y se renueva solo.
"""
import hashlib
import json
import re
import secrets
import shutil
import socket
import ssl
import subprocess
import threading
import time
import urllib.parse

import config
from certificado import huella_spki
from base import ejecutar, fila, filas

DURACION = 600                 # segundos que vive un código
USO_CADA = 300                 # «último uso» se anota como mucho cada 5 minutos
COOKIE = "dispositivo"
MAX_DISPOSITIVOS = 50

_candado = threading.Lock()
_codigo = {}                   # el único código vigente: {hash, usuario, vence}


def iniciar():
    ejecutar("""CREATE TABLE IF NOT EXISTS dispositivo (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        nombre TEXT NOT NULL,
        usuario TEXT NOT NULL,            -- perfil al que entra
        token_hash TEXT NOT NULL UNIQUE,  -- SHA-256; el token en claro solo lo tiene el dispositivo
        creado REAL, usado REAL, revocado REAL)""")


def _hash(texto):
    return hashlib.sha256(texto.encode("utf-8", "replace")).hexdigest()


def limpiar_nombre(nombre):
    limpio = re.sub(r"[^\w .,()'+-]", "", str(nombre or ""))
    return re.sub(r"\s+", " ", limpio).strip()[:40] or "Celular"


# ------------------------------------------------------------- códigos y dispositivos
def crear_codigo(usuario):
    codigo = secrets.token_urlsafe(16)
    with _candado:
        _codigo.clear()
        _codigo.update(hash=_hash(codigo), usuario=usuario, vence=time.time() + DURACION)
        return codigo, _codigo["vence"]


def anular_codigo():
    with _candado:
        _codigo.clear()


def canjear(codigo, nombre):
    """(token, dispositivo) o (None, None). Comprobar y gastar el código es una sola operación: dos canjes a la vez no pasan."""
    with _candado:
        if not _codigo or not codigo or not secrets.compare_digest(_codigo["hash"], _hash(str(codigo))):
            return None, None
        usuario, vence = _codigo["usuario"], _codigo["vence"]
        _codigo.clear()
    if time.time() > vence:
        return None, None
    token = secrets.token_urlsafe(32)
    nombre = limpiar_nombre(nombre)
    cur = ejecutar("INSERT INTO dispositivo(nombre,usuario,token_hash,creado) VALUES(?,?,?,?)",
                   (nombre, usuario, _hash(token), time.time()))
    return token, {"id": cur.lastrowid, "nombre": nombre, "usuario": usuario}


def validar(token):
    """El dispositivo dueño del token, o None si no existe o se revocó."""
    d = fila("SELECT id, nombre, usuario, usado FROM dispositivo WHERE token_hash=? AND revocado IS NULL", (_hash(token),))
    if d and time.time() - (d["usado"] or 0) > USO_CADA:
        ejecutar("UPDATE dispositivo SET usado=? WHERE id=?", (time.time(), d["id"]))
    return d


def activos():
    return fila("SELECT COUNT(*) n FROM dispositivo WHERE revocado IS NULL")["n"]


def lista():
    return filas("""SELECT id, nombre, usuario, creado, usado, revocado FROM dispositivo
                    ORDER BY revocado IS NOT NULL, creado DESC LIMIT 100""")


def revocar(ident):
    try:
        ident = int(ident)
    except (TypeError, ValueError):
        return False
    return ejecutar("UPDATE dispositivo SET revocado=? WHERE id=? AND revocado IS NULL", (time.time(), ident)).rowcount == 1


def token_de(cabeceras):
    """Token que trae la petición (cabecera `Authorization: Bearer` o cookie del WebView); None si no trae ninguno."""
    m = re.match(r"(?i)bearer\s+(\S+)\s*$", cabeceras.get("Authorization") or "")
    if m:
        return m.group(1)
    m = re.search(r"(?:^|;\s*)" + COOKIE + r"=([^;\s]+)", cabeceras.get("Cookie") or "")
    return m.group(1) if m else None


def cookie(token):
    """Cookie para el WebView. Vacía = borrarla."""
    return f"{COOKIE}={token or ''}; Path=/; Max-Age={31536000 if token else 0}; HttpOnly; Secure; SameSite=Strict"


# ------------------------------------------------------------- certificado propio (opcional, apagado por defecto)
def rutas_tls():
    return config.DATOS / "tls" / "cert.pem", config.DATOS / "tls" / "clave.pem"


def huella():
    """Huella del certificado propio, o "" si el HTTPS de casa no está encendido."""
    if not puerto_tls():
        return ""
    try:
        return huella_spki(rutas_tls()[0].read_text(encoding="ascii"))
    except (OSError, ValueError, IndexError):
        return ""


def puerto_tls():
    try:
        return int(config.C.get("puerto_tls") or 0)
    except (TypeError, ValueError):
        return 0


def contexto_tls():
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    cert, clave = rutas_tls()
    ctx.load_cert_chain(cert, clave)
    return ctx


# ------------------------------------------------------------- direcciones que van en el QR
def _ip_de_casa():
    """La IP con la que este PC sale a su red (no envía nada: conectar un UDP solo elige la interfaz)."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))
            return s.getsockname()[0]
        except OSError:
            return ""


def direcciones_tailscale(estado, puerto):
    """Direcciones https de `tailscale serve status --json` que llevan a la raíz de ESTA Academia."""
    out = []
    for sitio, conf in ((estado or {}).get("Web") or {}).items():
        destino = (((conf or {}).get("Handlers") or {}).get("/") or {}).get("Proxy") or ""
        u = urllib.parse.urlparse(destino)
        nombre, _, p = sitio.rpartition(":")
        https = (((estado.get("TCP") or {}).get(p)) or {}).get("HTTPS")
        if https and nombre.endswith(".ts.net") and u.hostname in ("127.0.0.1", "localhost", "::1") and u.port == puerto:
            out.append(f"https://{nombre}" + ("" if p == "443" else f":{p}"))
    return out


def _estado_serve():
    ts = shutil.which("tailscale")
    if not ts:
        return {}
    try:
        r = subprocess.run([ts, "serve", "status", "--json"], capture_output=True, text=True, timeout=6)
        return json.loads(r.stdout or "{}") if r.returncode == 0 else {}
    except (OSError, ValueError, subprocess.SubprocessError):
        return {}


def direcciones():
    """Solo direcciones cifradas: el token nunca debe viajar por HTTP plano."""
    out = []
    publica = str(config.C.get("url_publica") or "").strip().rstrip("/")
    if publica.startswith("https://"):
        out.append(publica)
    out += direcciones_tailscale(_estado_serve(), int(config.C["puerto"]))
    if huella():
        ip = _ip_de_casa()
        if ip and not ip.startswith("127."):
            out.append(f"https://{ip}:{puerto_tls()}")
    return list(dict.fromkeys(out))


def enlace(codigo, dirs, fp, nombre=None):
    partes = [("v", "1"), ("n", limpiar_nombre(nombre or socket.gethostname()))]
    partes += [("u", u) for u in dirs] + [("c", codigo)]
    if fp:
        partes.append(("fp", fp))
    return "academia://vincular?" + urllib.parse.urlencode(partes, quote_via=urllib.parse.quote)

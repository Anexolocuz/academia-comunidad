"""Certificado propio para el HTTPS de casa (ver docs/DISPOSITIVOS.md). Solo Python estándar, igual en Linux, macOS y Windows.

Python no trae cómo crear certificados y Windows no trae openssl, así que aquí se escribe uno autofirmado con clave P-256. Solo se usa
al instalar y al renovar: las conexiones las cifra siempre el módulo `ssl`. La app no confía en una autoridad ni en el nombre, sino en la
huella de la clave pública que viaja en el QR; por eso renovar conserva la clave y nunca se reemplaza una que ya exista.
"""
import base64
import hashlib
import os
import re
import secrets
import textwrap
from datetime import datetime, timedelta, timezone

VIGENCIA_DIAS = 3650
RENOVAR_DIAS = 90              # se renueva solo, al arrancar, cuando falta menos que esto

# Curva P-256 (FIPS 186-4)
P = 2 ** 256 - 2 ** 224 + 2 ** 192 + 2 ** 96 - 1
N = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551
G = (0x6B17D1F2E12C4247F8BCE6E563A440F277037D812DEB33A0F4A13945D898C296,
     0x4FE342E2FE1A7F9B8EE7EB4A7C0F9E162BCE33576B315ECECBB6406837BF51F5)


def _sumar(a, b):
    if a is None or b is None:
        return a or b
    if a[0] == b[0]:
        if (a[1] + b[1]) % P == 0:
            return None
        m = (3 * a[0] * a[0] - 3) * pow(2 * a[1], -1, P)
    else:
        m = (b[1] - a[1]) * pow(b[0] - a[0], -1, P)
    x = (m * m - a[0] - b[0]) % P
    return x, (m * (a[0] - x) - a[1]) % P


def _por(k, punto):
    r = None
    while k:
        if k & 1:
            r = _sumar(r, punto)
        punto, k = _sumar(punto, punto), k >> 1
    return r


def _firmar(d, datos):
    z = int.from_bytes(hashlib.sha256(datos).digest(), "big")
    while True:
        k = secrets.randbelow(N - 1) + 1
        r = _por(k, G)[0] % N
        s = pow(k, -1, N) * (z + r * d) % N
        if r and s:
            return _sec(_entero(r), _entero(s))


# ------------------------------------------------------------- DER
def _tlv(tipo, *partes):
    c = b"".join(partes)
    n = len(c)
    largo = bytes([n]) if n < 128 else bytes([0x80 | (n.bit_length() + 7) // 8]) + n.to_bytes((n.bit_length() + 7) // 8, "big")
    return bytes([tipo]) + largo + c


def _sec(*partes):
    return _tlv(0x30, *partes)


def _entero(n):
    return _tlv(2, n.to_bytes(n.bit_length() // 8 + 1, "big"))


def _oid(hexa):
    return _tlv(6, bytes.fromhex(hexa))


def _bits(b):
    return _tlv(3, b"\0", b)


def _fecha(t):
    return _tlv(0x17, t.strftime("%y%m%d%H%M%SZ").encode()) if t.year < 2050 else _tlv(0x18, t.strftime("%Y%m%d%H%M%SZ").encode())


CURVA = _oid("2a8648ce3d030107")
ECDSA_SHA256 = _sec(_oid("2a8648ce3d040302"))


def _der(datos, i):
    """(inicio del contenido, fin) del elemento DER que empieza en i."""
    largo, j = datos[i + 1], i + 2
    if largo & 0x80:
        n = largo & 0x7F
        largo, j = int.from_bytes(datos[j:j + n], "big"), j + n
    if j + largo > len(datos):
        raise ValueError("certificado cortado")
    return j, j + largo


def _de_pem(pem, tipo):
    bloque = re.search(f"-----BEGIN {tipo}-----(.+?)-----END {tipo}-----", pem, re.S)
    if not bloque:
        raise ValueError(f"no es un PEM de tipo {tipo}")
    return base64.b64decode("".join(bloque.group(1).split()))


def _a_pem(der, tipo):
    return f"-----BEGIN {tipo}-----\n" + "\n".join(textwrap.wrap(base64.b64encode(der).decode(), 64)) + f"\n-----END {tipo}-----\n"


def _campos(pem):
    """(validez, SPKI) en DER de un certificado PEM."""
    der = _de_pem(pem, "CERTIFICATE")
    i, _ = _der(der, 0)                    # Certificate
    i, _ = _der(der, i)                    # TBSCertificate
    if der[i] == 0xA0:                     # versión (opcional)
        i = _der(der, i)[1]
    for _ in range(3):                     # número de serie, firma, emisor
        i = _der(der, i)[1]
    v = _der(der, i)[1]                    # validez
    s = _der(der, v)[1]                    # titular
    return der[i:v], der[s:_der(der, s)[1]]


def huella_spki(pem):
    """SHA-256 (hexadecimal) de la clave pública de un certificado PEM: lo que va en el QR."""
    return hashlib.sha256(_campos(pem)[1]).hexdigest()


def vence(pem):
    v, _ = _campos(pem)
    i = _der(v, _der(v, 0)[0])[1]          # segunda fecha
    a, b = _der(v, i)
    return datetime.strptime(v[a:b].decode(), "%y%m%d%H%M%SZ" if v[i] == 0x17 else "%Y%m%d%H%M%SZ").replace(tzinfo=timezone.utc)


# ------------------------------------------------------------- clave y certificado
def _publica(d):
    x, y = _por(d, G)
    return b"\4" + x.to_bytes(32, "big") + y.to_bytes(32, "big")


def _spki(d):
    return _sec(_sec(_oid("2a8648ce3d0201"), CURVA), _bits(_publica(d)))


def _clave_pem(d):
    return _a_pem(_sec(_entero(1), _tlv(4, d.to_bytes(32, "big")), _tlv(0xA0, CURVA), _tlv(0xA1, _bits(_publica(d)))), "EC PRIVATE KEY")


def _leer_clave(pem):
    """El número secreto de una clave creada por este módulo; ValueError si es de otro tipo."""
    der = _de_pem(pem, "EC PRIVATE KEY")
    i = _der(der, _der(der, 0)[0])[1]
    a, b = _der(der, i)
    if CURVA not in der or b - a != 32:
        raise ValueError("la clave no es P-256")
    return int.from_bytes(der[a:b], "big")


def _cert_pem(d, ahora):
    nombre = _sec(_tlv(0x31, _sec(_oid("550403"), _tlv(12, b"Academia"))))
    ident = hashlib.sha1(_publica(d)).digest()           # identificador de la clave (RFC 5280), no es una firma

    def ext(oid, valor, critica=False):
        return _sec(_oid(oid), b"\x01\x01\xff" if critica else b"", _tlv(4, valor))
    extensiones = _sec(
        ext("551d13", _sec(), True),                          # no puede firmar otros certificados
        ext("551d0f", b"\x03\x02\x07\x80", True),             # uso: firma digital
        ext("551d25", _sec(_oid("2b06010505070301"))),        # servidor TLS
        ext("551d0e", _tlv(4, ident)),
        ext("551d23", _sec(_tlv(0x80, ident))),
        ext("551d11", _sec(_tlv(0x82, b"academia"))))
    tbs = _sec(_tlv(0xA0, _entero(2)), _entero(secrets.randbits(120) + 1), ECDSA_SHA256, nombre,
               _sec(_fecha(ahora - timedelta(days=1)), _fecha(ahora + timedelta(days=VIGENCIA_DIAS))), nombre, _spki(d),
               _tlv(0xA3, extensiones))
    return _a_pem(_sec(tbs, ECDSA_SHA256, _bits(_firmar(d, tbs))), "CERTIFICATE")


def _guardar_cert(ruta, d):
    tmp = ruta.with_suffix(".tmp")
    tmp.write_text(_cert_pem(d, datetime.now(timezone.utc)), encoding="ascii")
    os.replace(tmp, ruta)


def crear(carpeta):
    """Crea clave.pem y cert.pem si faltan. True si creó algo. Nunca reemplaza una clave: habría que vincular otra vez los celulares."""
    cert, clave = carpeta / "cert.pem", carpeta / "clave.pem"
    if cert.exists() and clave.exists():
        return False
    if cert.exists():
        raise ValueError(f"existe {cert.name} pero falta {clave.name}: recupera la clave de tu respaldo o quita el certificado")
    carpeta.mkdir(parents=True, exist_ok=True, mode=0o700)
    if not clave.exists():
        with open(os.open(clave, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="ascii") as f:
            f.write(_clave_pem(secrets.randbelow(N - 1) + 1))
    _guardar_cert(cert, _leer_clave(clave.read_text(encoding="ascii")))
    return True


def renovar(carpeta):
    """Renueva el certificado si está por vencer, con la misma clave (la huella no cambia). Solo los creados aquí. True si lo renovó."""
    cert, clave = carpeta / "cert.pem", carpeta / "clave.pem"
    try:
        pem = cert.read_text(encoding="ascii")
        if vence(pem) - datetime.now(timezone.utc) > timedelta(days=RENOVAR_DIAS):
            return False
        d = _leer_clave(clave.read_text(encoding="ascii"))
        if hashlib.sha256(_spki(d)).hexdigest() != huella_spki(pem):
            return False
        _guardar_cert(cert, d)
        return True
    except (OSError, ValueError, IndexError):
        return False

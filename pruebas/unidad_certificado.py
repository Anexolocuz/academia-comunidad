#!/usr/bin/env python3
"""Certificado propio (app/certificado.py) y la pregunta del instalador. Sin red y sin instalar nada.
Uso: python3 pruebas/unidad_certificado.py"""
import contextlib
import hashlib
import io
import os
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

RAIZ = Path(__file__).resolve().parent.parent
_TMP = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ["ACADEMIA_DATOS"] = _TMP.name
sys.path[:0] = [str(RAIZ / "app"), str(RAIZ)]

import certificado as ct  # noqa: E402
import instalar  # noqa: E402

PUERTO_LIBRE_EN_RED = instalar.puerto_libre_en_red


def openssl(*args, entrada=None):
    return subprocess.run(["openssl", *args], input=entrada, capture_output=True, check=True).stdout


class Certificado(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.dir = Path(t.name) / "tls"
        self.cert, self.clave = self.dir / "cert.pem", self.dir / "clave.pem"

    def _que_vence_en(self, dias):
        d = ct._leer_clave(self.clave.read_text())
        self.cert.write_text(ct._cert_pem(d, datetime.now(timezone.utc) - timedelta(days=ct.VIGENCIA_DIAS - dias)))

    def test_multiplicar_en_la_curva(self):
        """Vectores públicos de P-256: 2G, y (n-1)G = -G."""
        self.assertEqual(ct._por(2, ct.G)[0], 0x7CF27B188D034F7E8A52380304B51AC3C08969E277F21B35A60B48FC47669978)
        self.assertEqual(ct._por(ct.N - 1, ct.G), (ct.G[0], ct.P - ct.G[1]))
        self.assertIsNone(ct._por(ct.N, ct.G))

    @unittest.skipUnless(shutil.which("openssl"), "necesita openssl")
    def test_openssl_lo_da_por_bueno(self):
        for _ in range(12):                               # varias claves: los ceros a la izquierda cambian el DER
            shutil.rmtree(self.dir, ignore_errors=True)
            ct.crear(self.dir)
            self.assertIn(b"OK", openssl("verify", "-x509_strict", "-check_ss_sig", "-CAfile", str(self.cert), str(self.cert)))
            openssl("pkey", "-in", str(self.clave), "-check", "-noout")
            pub = openssl("x509", "-in", str(self.cert), "-pubkey", "-noout")
            self.assertEqual(pub, openssl("pkey", "-in", str(self.clave), "-pubout"))
            self.assertEqual(hashlib.sha256(openssl("pkey", "-pubin", "-outform", "DER", entrada=pub)).hexdigest(),
                             ct.huella_spki(self.cert.read_text()))

    def test_conexion_real(self):
        ct.crear(self.dir)
        servidor = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        servidor.load_cert_chain(self.cert, self.clave)
        cliente = ssl.create_default_context(cafile=str(self.cert))
        a, b = socket.socketpair()

        def atender():
            with servidor.wrap_socket(a, server_side=True) as s:
                s.sendall(s.recv(9))
        h = threading.Thread(target=atender)
        h.start()
        with cliente.wrap_socket(b, server_hostname="academia") as s:
            s.sendall(b"hola")
            self.assertEqual(s.recv(9), b"hola")
            self.assertEqual(ct.huella_spki(ssl.DER_cert_to_PEM_cert(s.getpeercert(True))), ct.huella_spki(self.cert.read_text()))
        h.join(5)

    @unittest.skipIf(os.name == "nt", "Windows no usa permisos POSIX")
    def test_la_clave_nace_privada(self):
        viejo = os.umask(0)
        self.addCleanup(os.umask, viejo)
        ct.crear(self.dir)
        self.assertEqual(self.clave.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.dir.stat().st_mode & 0o777, 0o700)

    def test_nunca_reemplaza_lo_que_ya_hay(self):
        self.assertTrue(ct.crear(self.dir))
        antes = self.clave.read_text(), self.cert.read_text()
        self.assertFalse(ct.crear(self.dir))
        self.assertEqual((self.clave.read_text(), self.cert.read_text()), antes)
        huella = ct.huella_spki(antes[1])
        self.cert.unlink()                                # quedó a medias: se completa con la misma clave
        self.assertTrue(ct.crear(self.dir))
        self.assertEqual(ct.huella_spki(self.cert.read_text()), huella)
        self.clave.unlink()                               # sin su clave no se inventa otra
        self.assertRaises(ValueError, ct.crear, self.dir)
        self.assertFalse(self.clave.exists())

    def test_renovar_conserva_la_huella(self):
        ct.crear(self.dir)
        self.assertFalse(ct.renovar(self.dir))
        self._que_vence_en(30)
        huella = ct.huella_spki(self.cert.read_text())
        self.assertTrue(ct.renovar(self.dir))
        self.assertEqual(ct.huella_spki(self.cert.read_text()), huella)
        self.assertGreater(ct.vence(self.cert.read_text()), datetime.now(timezone.utc) + timedelta(days=3000))

    def test_no_toca_un_certificado_ajeno(self):
        ct.crear(self.dir)
        self._que_vence_en(30)
        cert = self.cert.read_text()
        self.clave.write_text(ct._clave_pem(12345))       # la clave no es la de ese certificado
        self.assertFalse(ct.renovar(self.dir))
        self.clave.write_text("-----BEGIN PRIVATE KEY-----\nAAAA\n-----END PRIVATE KEY-----\n")
        self.assertFalse(ct.renovar(self.dir))
        self.assertEqual(self.cert.read_text(), cert)
        self.assertFalse(ct.renovar(self.dir / "no-existe"))


class Instalador(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.datos = Path(t.name)
        for k, v in (("DATOS", self.datos), ("puerto_libre_en_red", lambda p: True)):
            p = mock.patch.object(instalar, k, v)
            p.start()
            self.addCleanup(p.stop)

    def correr(self, c, respuesta=None):
        """respuesta=None simula --auto. Falla si el instalador intenta ejecutar algún programa."""
        salida = io.StringIO()
        with mock.patch.object(instalar, "AUTO", respuesta is None), mock.patch("builtins.input", lambda _: respuesta), \
                mock.patch.object(instalar.subprocess, "run", side_effect=AssertionError("no debe ejecutar nada")), \
                contextlib.redirect_stdout(salida):
            instalar.https_de_casa(c)
        return salida.getvalue()

    @unittest.skipUnless(sys.platform == "linux", "usa 127.0.0.2")
    def test_ve_un_puerto_ocupado_en_una_sola_interfaz(self):
        with socket.create_server(("127.0.0.2", 0)) as s:
            ocupado = s.getsockname()[1]
            self.assertTrue(instalar.puerto_libre(ocupado))              # la comprobación simple no lo ve
            self.assertFalse(PUERTO_LIBRE_EN_RED(ocupado))

    def test_automatico_y_enter_no_abren_nada(self):
        for r in (None, "", "n"):
            c = {}
            self.correr(c, r)
            self.assertEqual(c["puerto_tls"], 0)
            self.assertFalse((self.datos / "tls").exists())

    def test_con_un_si_crea_y_dice_la_orden_del_cortafuegos(self):
        for sistema, programa, orden in (("Linux", "ufw", "ufw allow from"), ("Windows", "", "netsh advfirewall"),
                                         ("Linux", "firewall-cmd", "firewall-cmd --permanent"), ("Darwin", "", "permite el puerto TCP 8443")):
            c = {}
            with mock.patch.object(instalar, "SISTEMA", sistema), \
                    mock.patch.object(instalar.shutil, "which", lambda x, p=programa: x if x == p else None):
                salida = self.correr(c, "s")
            self.assertEqual(c["puerto_tls"], 8443)
            self.assertIn(orden, salida)
            self.assertIn(ct.huella_spki((self.datos / "tls" / "cert.pem").read_text()), salida)

    def test_repetir_conserva_puerto_y_clave_y_se_puede_apagar(self):
        c = {}
        self.correr(c, "s")
        clave = (self.datos / "tls" / "clave.pem").read_text()
        c["puerto_tls"] = 8450
        self.correr(c)
        self.assertEqual((c["puerto_tls"], (self.datos / "tls" / "clave.pem").read_text()), (8450, clave))
        self.assertIn("8450", self.correr(c, "n"))
        self.assertEqual(c["puerto_tls"], 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)

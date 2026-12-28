#!/usr/bin/env python3
"""Vincular un celular (app/vincular.py): códigos de un uso, tokens por dispositivo, quién puede generarlos y por dónde viajan.
Servidor real en un puerto libre, datos temporales, sin red ni IA. Uso: python3 pruebas/unidad_vincular.py"""
import http.client
import json
import os
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.parse
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

RAIZ = Path(__file__).resolve().parent.parent
_TMP = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ.update(ACADEMIA_DATOS=_TMP.name, ACADEMIA_LLAMA="http://127.0.0.1:9", ACADEMIA_SEARX="", ACADEMIA_AIGATE="")
sys.path.insert(0, str(RAIZ / "app"))

import base  # noqa: E402
base.iniciar()
import certificado  # noqa: E402
import config  # noqa: E402
import curriculo as cur  # noqa: E402
import servidor  # noqa: E402
import vincular  # noqa: E402
from base import ejecutar, fila  # noqa: E402

ANA, BETO = "ana@prueba", "beto@prueba"
CLAVE = "clave-de-prueba-larga"
HTTPS = {"X-Forwarded-Proto": "https", "X-Forwarded-For": "203.0.113.9", "Host": "pc.ejemplo.ts.net"}   # como lo manda tailscale serve
DIRS = ["https://pc.ejemplo.ts.net:15443"]


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cur.cargar()
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), servidor.Manejador)
        cls.srv.daemon_threads = True
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def setUp(self):
        self.antes = dict(config.C)
        config.C.update(usuarios_permitidos=[ANA, BETO], administradores=[ANA], clave_acceso=CLAVE, trabajos_paralelos=0, trabajos_nube=0)
        ejecutar("DELETE FROM dispositivo")
        vincular.anular_codigo()
        p = mock.patch.object(vincular, "direcciones", lambda: list(DIRS))
        p.start()
        self.addCleanup(p.stop)

    def tearDown(self):
        config.C.clear()
        config.C.update(self.antes)

    def pedir(self, metodo, ruta, datos=None, cab=None):
        c = http.client.HTTPConnection("127.0.0.1", self.srv.server_port, timeout=10)
        cab = {"X-Academia": "1"} | (cab or {})
        cuerpo = None
        if datos is not None:
            cuerpo = json.dumps(datos).encode()
            cab.setdefault("Content-Type", "application/json")
        try:
            c.request(metodo, ruta, cuerpo, cab)
            r = c.getresponse()
            txt = r.read().decode("utf-8", "replace")
            self.galleta = r.getheader("Set-Cookie")
            try:
                return r.status, json.loads(txt)
            except ValueError:
                return r.status, txt
        finally:
            c.close()

    def codigo(self, perfil=BETO):
        cod, r = self.pedir("POST", "/api/vincular/codigo", {"perfil": perfil})
        self.assertEqual(cod, 200, r)
        return r["codigo"]

    def token(self, perfil=BETO):
        cod, r = self.pedir("POST", "/api/vincular/canjear", {"codigo": self.codigo(perfil), "nombre": "S25"}, HTTPS)
        self.assertEqual(cod, 200, r)
        return r["token"]

    def con(self, token, **mas):
        return HTTPS | {"Authorization": "Bearer " + token} | mas

    def desde_otro_equipo(self):
        config.C["redes_locales"] = ["10.99.0.0/16"]          # 127.0.0.1 pasa a contar como un equipo cualquiera de la red


class Codigos(Base):
    def test_enlace_trae_lo_que_la_app_necesita(self):
        _, r = self.pedir("POST", "/api/vincular/codigo", {"perfil": BETO})
        u = urllib.parse.urlparse(r["enlace"])
        q = urllib.parse.parse_qs(u.query)
        self.assertEqual((u.scheme, u.netloc), ("academia", "vincular"))
        self.assertEqual((q["v"], q["u"], q["c"]), (["1"], DIRS, [r["codigo"]]))
        self.assertTrue(q["n"][0])
        self.assertNotIn("fp", q)                              # *.ts.net tiene certificado público: no se fija
        self.assertNotIn(BETO, r["enlace"])
        self.assertAlmostEqual(r["vence"], time.time() + 600, delta=5)

    def test_se_usa_una_sola_vez(self):
        c = self.codigo()
        self.assertEqual(self.pedir("POST", "/api/vincular/canjear", {"codigo": c}, HTTPS)[0], 200)
        cod, r = self.pedir("POST", "/api/vincular/canjear", {"codigo": c}, HTTPS)
        self.assertEqual(cod, 403)
        self.assertNotIn("token", r)
        self.assertEqual(vincular.activos(), 1)

    def test_dos_canjes_a_la_vez_solo_dan_un_token(self):
        c, salidas, barrera = vincular.crear_codigo(BETO)[0], [], threading.Barrier(12)

        def canjear():
            barrera.wait()
            salidas.append(vincular.canjear(c, "x")[0])
        hilos = [threading.Thread(target=canjear) for _ in range(12)]
        [h.start() for h in hilos]
        [h.join() for h in hilos]
        self.assertEqual(len([s for s in salidas if s]), 1)

    def test_vencido_equivocado_o_anulado_por_otro(self):
        c = self.codigo()
        with mock.patch.object(vincular.time, "time", return_value=time.time() + 601):
            self.assertEqual(vincular.canjear(c, "x"), (None, None))
        viejo, nuevo = self.codigo(), self.codigo()
        for malo in (viejo, "", None, "otro", 5, ["a"]):
            self.assertEqual(self.pedir("POST", "/api/vincular/canjear", {"codigo": malo}, HTTPS)[0], 403, malo)
        self.assertEqual(self.pedir("POST", "/api/vincular/canjear", {"codigo": nuevo}, HTTPS)[0], 200)

    def test_quien_canjea_no_elige_el_perfil(self):
        _, r = self.pedir("POST", "/api/vincular/canjear", {"codigo": self.codigo(BETO), "perfil": ANA, "usuario": ANA}, HTTPS)
        self.assertEqual(r["dispositivo"]["usuario"], BETO)

    def test_ni_el_codigo_ni_el_token_quedan_en_claro(self):
        c = self.codigo()
        self.assertNotIn(c, str(vincular._codigo))
        t = self.pedir("POST", "/api/vincular/canjear", {"codigo": c}, HTTPS)[1]["token"]
        base.db().commit()
        base.db().execute("PRAGMA wal_checkpoint(TRUNCATE)")
        for f in Path(_TMP.name).glob("academia.db*"):
            datos = f.read_bytes()
            self.assertNotIn(t.encode(), datos, f.name)
            self.assertNotIn(c.encode(), datos, f.name)
        self.assertNotIn("token", json.dumps(self.pedir("GET", "/api/vincular")[1]))

    def test_nombre_limpio(self):
        self.assertEqual(vincular.limpiar_nombre("<img src=x>\n S25 " + "a" * 90)[:12], "img srcx S25")
        self.assertLessEqual(len(vincular.limpiar_nombre("a" * 90)), 40)
        self.assertEqual(vincular.limpiar_nombre("<>"), "Celular")


class SoloDesdeEstePC(Base):
    RUTAS = (("GET", "/api/vincular", None), ("POST", "/api/vincular/codigo", {"perfil": ANA}), ("POST", "/api/vincular/revocar", {"id": 1}))

    def _rechaza(self, cab):
        for metodo, ruta, d in self.RUTAS:
            cod, r = self.pedir(metodo, ruta, d, cab)
            self.assertTrue(cod in (401, 403) or r.get("disponible") is False or "localhost" in r.get("error", ""), (ruta, cod, r))
            self.assertNotIn("codigo", r)
            self.assertNotIn("dispositivos", r)

    def test_ni_por_tailscale_ni_con_token_ni_por_un_proxy(self):
        t = self.token(ANA)
        self._rechaza({"Tailscale-User-Login": ANA})                       # el administrador, pero desde su celular
        self._rechaza(self.con(t))
        self._rechaza({"Authorization": "Bearer " + t})                    # aunque el token se use en el propio PC
        self._rechaza(HTTPS)                                               # equipo etiquetado: serve no manda cuenta
        self._rechaza({"X-Forwarded-For": "10.0.0.5"})
        self._rechaza({"Host": "pc.ejemplo.ts.net"})
        self._rechaza({"Host": "192.168.1.20:8092"})

    def test_ni_desde_otro_equipo_con_la_clave(self):
        self.desde_otro_equipo()
        self._rechaza({"Cookie": "acceso=" + servidor._firma_clave()})

    def test_perfil_que_no_existe(self):
        self.assertIn("error", self.pedir("POST", "/api/vincular/codigo", {"perfil": "nadie@x"})[1])

    def test_sin_direccion_cifrada_no_hay_codigo(self):
        with mock.patch.object(vincular, "direcciones", lambda: []):
            self.assertIn("cifrada", self.pedir("POST", "/api/vincular/codigo", {})[1]["error"])
        self.assertEqual(vincular._codigo, {})


class Tokens(Base):
    def test_entra_a_su_perfil_por_cabecera_y_por_cookie(self):
        t = self.token()
        self.assertIn("HttpOnly; Secure; SameSite=Strict", self.galleta)
        for cab in (self.con(t), HTTPS | {"Cookie": f"dispositivo={t}"}, HTTPS | {"Cookie": f"perfil=ana%40prueba; dispositivo={t}"},
                    self.con(t, Cookie="perfil=ana%40prueba")):
            cod, r = self.pedir("GET", "/api/yo", cab=cab)
            self.assertEqual((cod, r["usuario"], r["perfiles"], r["local"]), (200, BETO, [BETO], False))

    def test_nunca_administra_ni_elige_cuenta(self):
        t = self.token(ANA)                                                # aunque el perfil sea el del administrador
        for cab in (self.con(t), {"Authorization": "Bearer " + t}, self.con(t, **{"Tailscale-User-Login": ANA})):
            self.assertFalse(self.pedir("GET", "/api/config", cab=cab)[1]["editable"])
            self.assertIn("error", self.pedir("POST", "/api/horario", {"hora": "03:33"}, cab)[1])
        self.assertNotIn(ANA, str(self.pedir("GET", "/api/hermes/resumen?usuario=" + ANA, cab=self.con(self.token(BETO)))[1]))

    def test_revocado_o_inventado_no_cae_al_acceso_local_ni_al_de_la_clave(self):
        t = self.token()
        self.assertTrue(self.pedir("POST", "/api/vincular/revocar", {"id": fila("SELECT id FROM dispositivo")["id"]})[1]["ok"])
        for malo in (t, "inventado"):
            for cab in (self.con(malo), {"Authorization": "Bearer " + malo}, {"Cookie": f"dispositivo={malo}"},
                        {"Cookie": f"dispositivo={malo}; acceso={servidor._firma_clave()}"}):
                self.assertEqual(self.pedir("GET", "/api/yo", cab=cab)[0], 401, cab)
                self.assertIn("Max-Age=0", self.galleta)
        self.assertIn("error", self.pedir("POST", "/api/vincular/revocar", {"id": 9999})[1])
        self.assertEqual(self.pedir("POST", "/api/vincular/canjear", {"codigo": self.codigo()},
                                    HTTPS | {"Cookie": f"dispositivo={t}"})[0], 200)      # se puede volver a vincular

    def test_perfil_retirado_de_la_academia(self):
        t = self.token()
        config.C["usuarios_permitidos"] = [ANA]
        self.assertEqual(self.pedir("GET", "/api/yo", cab=self.con(t))[0], 401)

    def test_otra_cuenta_de_tailscale(self):
        t = self.token(BETO)
        self.assertEqual(self.pedir("GET", "/api/yo", cab=self.con(t, **{"Tailscale-User-Login": ANA}))[0], 403)
        self.assertEqual(self.pedir("GET", "/api/yo", cab=self.con(t, **{"Tailscale-User-Login": BETO}))[0], 200)
        n = vincular.activos()
        cod, r = self.pedir("POST", "/api/vincular/canjear", {"codigo": self.codigo(ANA)}, HTTPS | {"Tailscale-User-Login": BETO})
        self.assertEqual((cod, "token" in r, vincular.activos()), (403, False, n))

    def test_ultimo_uso_se_anota_sin_escribir_en_cada_peticion(self):
        t = self.token()
        self.pedir("GET", "/api/yo", cab=self.con(t))
        uno = fila("SELECT usado FROM dispositivo")["usado"]
        self.pedir("GET", "/api/yo", cab=self.con(t))
        self.assertTrue(uno)
        self.assertEqual(fila("SELECT usado FROM dispositivo")["usado"], uno)

    def test_la_exportacion_no_lleva_el_token(self):
        self.token()
        import adaptacion
        self.assertNotIn("dispositivo", adaptacion.TABLAS_USUARIO)


class Transporte(Base):
    def test_sin_https_no_se_canjea_ni_se_acepta_el_token(self):
        t, c = self.token(), self.codigo()
        self.desde_otro_equipo()
        for cab in ({}, {"X-Forwarded-Proto": "https"}, HTTPS):            # otro equipo no puede fingir el proxy
            cod, r = self.pedir("POST", "/api/vincular/canjear", {"codigo": c}, cab)
            self.assertEqual(cod, 401, cab)
            self.assertEqual(self.pedir("GET", "/api/yo", cab={"Authorization": "Bearer " + t} | cab)[0], 403)
        cod, r = self.pedir("POST", "/api/vincular/canjear", {"codigo": c}, {"Cookie": "acceso=" + servidor._firma_clave()})
        self.assertIn("HTTPS", r["error"])
        config.C["redes_locales"] = None
        self.assertEqual(self.pedir("POST", "/api/vincular/canjear", {"codigo": c}, HTTPS | {"X-Forwarded-Proto": "http"})[1].get("token"), None)
        self.assertEqual(self.pedir("POST", "/api/vincular/canjear", {"codigo": c}, HTTPS)[0], 200)     # nada de lo anterior lo gastó

    def test_origen_ajeno_host_raro_y_formularios(self):
        c = self.codigo()
        for cab, cod in ((HTTPS | {"Origin": "https://malo.example"}, 403), (HTTPS | {"Sec-Fetch-Site": "cross-site"}, 403),
                         (HTTPS | {"Host": "malo.example"}, 421), (HTTPS | {"Content-Type": "text/plain"}, 415)):
            self.assertEqual(self.pedir("POST", "/api/vincular/canjear", {"codigo": c}, cab)[0], cod, cab)
        t = self.token()
        self.assertEqual(self.pedir("POST", "/api/perfil", {"nombre": "x"}, self.con(t, Origin="https://malo.example"))[0], 403)

    def test_direcciones_de_tailscale(self):
        estado = {"TCP": {"15443": {"HTTPS": True}, "443": {"HTTPS": True}, "80": {"HTTP": True}, "9443": {"HTTPS": True}}, "Web": {
            "pc.red.ts.net:15443": {"Handlers": {"/": {"Proxy": "http://127.0.0.1:8092"}}},
            "pc.red.ts.net:443": {"Handlers": {"/": {"Proxy": "http://localhost:8092"}}},
            "pc.red.ts.net:80": {"Handlers": {"/": {"Proxy": "http://127.0.0.1:8092"}}},
            "pc.red.ts.net:9443": {"Handlers": {"/": {"Proxy": "http://127.0.0.1:9000"}}}}}
        self.assertEqual(vincular.direcciones_tailscale(estado, 8092), ["https://pc.red.ts.net:15443", "https://pc.red.ts.net"])
        for vacio in ({}, None, {"Web": None}):
            self.assertEqual(vincular.direcciones_tailscale(vacio, 8092), [])


class CertificadoPropio(Base):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        certificado.crear(vincular.rutas_tls()[0].parent)
        cls.tls = servidor.ServidorTLS(("0.0.0.0", 0), servidor.Manejador, vincular.contexto_tls())
        threading.Thread(target=cls.tls.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.tls.shutdown()
        cls.tls.server_close()
        super().tearDownClass()

    def _por_tls(self, metodo, ruta, datos=None, cab=None, ip="127.0.0.1"):
        ctx = ssl.create_default_context(cafile=str(vincular.rutas_tls()[0]))
        ctx.check_hostname = False                       # como la app: vale la huella de la clave, no el nombre
        c = http.client.HTTPSConnection(ip, self.tls.server_port, timeout=10, context=ctx)
        try:
            c.request(metodo, ruta, json.dumps(datos).encode() if datos is not None else None,
                      {"Content-Type": "application/json"} | (cab or {}))
            r = c.getresponse()
            return r.status, json.loads(r.read())
        finally:
            c.close()

    @unittest.skipUnless(shutil.which("openssl"), "necesita openssl")
    def test_la_huella_es_la_misma_que_calcula_openssl(self):
        cert = str(vincular.rutas_tls()[0])
        pub = subprocess.run(["openssl", "x509", "-in", cert, "-pubkey", "-noout"], check=True, capture_output=True).stdout
        der = subprocess.run(["openssl", "pkey", "-pubin", "-outform", "DER"], input=pub, check=True, capture_output=True).stdout
        import hashlib
        self.assertEqual(vincular.huella(), "")                            # apagado: no se anuncia
        config.C["puerto_tls"] = self.tls.server_port
        self.assertEqual(vincular.huella(), hashlib.sha256(der).hexdigest())
        self.assertIn("fp=" + vincular.huella(), self.pedir("POST", "/api/vincular/codigo", {})[1]["enlace"])

    def test_vincular_por_la_red_de_casa(self):
        c = self.codigo(BETO)
        self.desde_otro_equipo()
        config.C["clave_acceso"] = ""
        cod, r = self._por_tls("POST", "/api/vincular/canjear", {"codigo": c, "nombre": "Tablet"})
        self.assertEqual(cod, 200, r)
        cod, yo = self._por_tls("GET", "/api/yo", cab={"Authorization": "Bearer " + r["token"]})
        self.assertEqual((cod, yo["usuario"], yo["local"]), (200, BETO, False))
        with self.assertRaises(ValueError):                                # sin token: 403 en texto, nada de la API
            self._por_tls("GET", "/api/yo")

    def test_un_cliente_colgado_no_frena_a_los_demas(self):
        colgados = [socket.create_connection(("127.0.0.1", self.tls.server_port)) for _ in range(5)]
        try:
            t0 = time.time()
            self.assertEqual(self._por_tls("GET", "/api/yo")[0], 200)
            self.assertLess(time.time() - t0, 3)
        finally:
            [s.close() for s in colgados]

    def test_desde_la_red_sin_token_no_se_ve_nada(self):
        """Por la dirección de red de este equipo (no 127.0.0.1): ni datos, ni administración, ni identidades inventadas."""
        ip = vincular._ip_de_casa()
        if not ip or ip.startswith("127."):
            self.skipTest("este equipo no tiene red")
        config.C["clave_acceso"] = ""
        falsa = {"Tailscale-User-Login": ANA, "X-Forwarded-For": "127.0.0.1", "X-Forwarded-Proto": "https"}
        for cab in ({}, falsa, {"Authorization": "Bearer inventado"}):
            for metodo, ruta in (("GET", "/api/yo"), ("GET", "/api/hoy"), ("GET", "/api/config"), ("GET", "/api/vincular"),
                                 ("POST", "/api/vincular/codigo")):
                try:
                    cod, _ = self._por_tls(metodo, ruta, {} if metodo == "POST" else None, {"X-Academia": "1"} | cab, ip)
                    self.assertIn(cod, (401, 403), (ruta, cab))
                except ValueError:
                    pass                                  # 403 en texto
        c = self.codigo(ANA)
        cod, r = self._por_tls("POST", "/api/vincular/canjear", {"codigo": c, "nombre": "Tablet"}, ip=ip)
        self.assertEqual(cod, 200, r)
        cab = {"Authorization": "Bearer " + r["token"], "X-Academia": "1"}
        cod, yo = self._por_tls("GET", "/api/yo", cab=cab, ip=ip)
        self.assertEqual((cod, yo["usuario"], yo["local"]), (200, ANA, False))
        try:                                              # ANA administra, pero no desde un celular vinculado
            self.assertFalse(self._por_tls("GET", "/api/vincular", cab=cab, ip=ip)[1].get("disponible"))
        except ValueError:
            pass

    def test_un_rechazo_con_cuerpo_siempre_llega(self):
        """Rechazar sin leer lo enviado corta la conexión: la app vería un fallo de red en vez del 401 que le dice «vincula otra vez»."""
        token, d = vincular.canjear(self.codigo(BETO), "Tablet")
        vincular.revocar(d["id"])
        for i in range(20):
            cod, _ = self._por_tls("POST", "/api/lectura/sesion", {"texto": "x" * (i * 5000)}, {"Authorization": "Bearer " + token})
            self.assertEqual(cod, 401)

    def test_solo_atiende_a_la_red_privada(self):
        for ip, va in (("192.168.1.7", True), ("10.0.0.9", True), ("172.20.0.3", True), ("8.8.8.8", False), ("190.24.1.1", False)):
            self.assertEqual(self.tls.verify_request(None, (ip, 5000)), va, ip)

    def test_apagado_por_defecto(self):
        self.assertEqual(config.DEFECTO["puerto_tls"], 0)
        self.assertIsNone(servidor.iniciar_tls())


if __name__ == "__main__":
    unittest.main(verbosity=2)

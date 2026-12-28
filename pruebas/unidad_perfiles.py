#!/usr/bin/env python3
"""Los perfiles son independientes: recorre TODAS las rutas de la API como una persona (beto) sobre una base sembrada con
datos de otra (ana) y comprueba que no lee ni cambia nada suyo. También la autorización (administrador, cabecera de
Tailscale) y la configuración visible. Sin red, sin IA y con datos temporales. Uso: python3 pruebas/unidad_perfiles.py"""
import http.client
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock
from http.server import ThreadingHTTPServer
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
_TMP = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ.update(ACADEMIA_DATOS=_TMP.name, ACADEMIA_LLAMA="http://127.0.0.1:9", ACADEMIA_SEARX="", ACADEMIA_AIGATE="")
sys.path.insert(0, str(RAIZ / "app"))

_conectar = socket.socket.connect


def _solo_local(self, destino):
    if isinstance(destino, tuple) and destino[0] not in ("127.0.0.1", "::1", "localhost"):
        raise OSError("la prueba no sale a la red")
    return _conectar(self, destino)


socket.socket.connect = _solo_local
_resolver = socket.getaddrinfo
socket.getaddrinfo = lambda h, *a, **k: _resolver(h, *a, **k) if h in ("127.0.0.1", "::1", "localhost") else (_ for _ in ()).throw(
    socket.gaierror("la prueba no sale a la red"))

import base  # noqa: E402
base.iniciar()
import config  # noqa: E402
import curriculo as cur  # noqa: E402
import ia  # noqa: E402
import lecciones as lec  # noqa: E402
import servidor  # noqa: E402
from base import db, ejecutar, fila, filas  # noqa: E402

ANA, BETO = "ana@prueba", "beto@prueba"
MARCA = "SECRETODEANA"      # va en todo el contenido de ana; nadie más debe verla
IDANA = "IDDEANA"       # sus identificadores de texto: se usan para PEDIR lo suyo (el error puede repetirlos)
CLAVE = "clave-de-prueba-larga"


def _sin_programas(*a, **k):
    raise OSError("la prueba no lanza programas")


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        config.C.update(usuarios_permitidos=[ANA, BETO], administradores=[ANA], clave_acceso=CLAVE,
                        trabajos_paralelos=0, trabajos_nube=0, practica_codigo=False)
        cur.cargar()
        cls.originales = subprocess.run, subprocess.Popen
        subprocess.run = subprocess.Popen = _sin_programas
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), servidor.Manejador)
        cls.srv.daemon_threads = True
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        subprocess.run, subprocess.Popen = cls.originales

    def pedir(self, metodo, ruta, datos=None, usuario=BETO, cabeceras=None):
        c = http.client.HTTPConnection("127.0.0.1", self.srv.server_port, timeout=30)
        cab = {"X-Academia": "1"}
        if usuario:
            cab["Tailscale-User-Login"] = usuario
        cuerpo = None
        if datos is not None:
            cuerpo = datos if isinstance(datos, bytes) else json.dumps(datos).encode()
            cab["Content-Type"] = "application/json"
        try:
            c.request(metodo, ruta, cuerpo, cab | (cabeceras or {}))
            r = c.getresponse()
            return r.status, r.read().decode("utf-8", "replace")
        finally:
            c.close()


def _tablas_personales():
    out = []
    for (t,) in db().execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall():
        cols = [tuple(r) for r in db().execute(f"PRAGMA table_info({t})")]
        if any(c[1] == "usuario" for c in cols):
            out.append((t, cols))
    return out


def _sembrar(tema, area):
    """Una fila de ana en cada tabla con columna «usuario», con la marca en todo lo que sea texto libre."""
    fijos = {"usuario": ANA, "tema": tema, "area": area, "estado": "listo"}
    propia = {"id": "p_ana", "nombre": MARCA, "icono": "A", "grupo": "Artes", "color": "#000", "descripcion": MARCA, "usuario": ANA,
              "recursos": [], "modulos": [{"id": "uno", "t": MARCA, "nivel": 1, "pre": [], "temas": [f"{MARCA}|x"]}]}
    ejecutar("INSERT INTO area_extra(id,usuario,datos,creado) VALUES('p_ana',?,?,1)", (ANA, json.dumps(propia)))
    ejecutar("INSERT INTO perfil(usuario,datos,creado) VALUES(?,?,1)", (ANA, json.dumps({"nombre": MARCA, "metas": MARCA})))
    for t, cols in _tablas_personales():
        if t in ("area_extra", "perfil", "ruta_extra", "areas_version"):   # su contenido debe ser válido: arriba, a mano
            continue
        vals = {}
        for _c, nombre, tipo, _nn, _d, pk in cols:
            tipo = (tipo or "").upper()
            if nombre in fijos:
                vals[nombre] = fijos[nombre]
            elif pk and "INT" in tipo:
                vals[nombre] = 4242
            elif pk:
                vals[nombre] = IDANA
            elif "INT" in tipo or "REAL" in tipo:
                vals[nombre] = 4242 if nombre in ("cuaderno", "tarjeta") else time.time() - 3600
            else:
                vals[nombre] = json.dumps({"resumen": MARCA})      # JSON válido: las columnas que se interpretan no fallan
        ejecutar(f"INSERT OR REPLACE INTO {t}({','.join(vals)}) VALUES({','.join('?' * len(vals))})", tuple(vals.values()))


def _foto():
    return {t: [tuple(r) for r in db().execute(f"SELECT * FROM {t} WHERE usuario=? ORDER BY rowid", (ANA,))]
            for t, _ in _tablas_personales()}


class ReencolarRutas(Base):
    def setUp(self):
        ia.cola.vaciar(lambda t: True)          # lo que otras clases de prueba dejaron esperando

    @classmethod
    def tearDownClass(cls):
        ia.cola.vaciar(lambda t: True)
        for t, _ in _tablas_personales():
            ejecutar(f"DELETE FROM {t}")
        super().tearDownClass()

    def test_reencola_todas_las_rutas_sin_repetir_ni_tocar_lo_ajeno(self):
        def post(**d):
            return json.loads(self.pedir("POST", "/api/ruta/reencolar_todas", d)[1])

        def lecciones():
            return [t.etiqueta for t in ia.cola.trabajos.values() if t.tipo == "leccion" and t.usuario == BETO]
        area = next(iter(cur.areas(BETO)))
        servidor.perfil_de(BETO)
        servidor.kv_set(f"preparar_ruta:{BETO}", [area])
        servidor.kv_set(f"cola_limpiada:{BETO}", 5)
        marcada = post(simular=True, solo_marcadas=True)
        self.assertEqual(marcada["rutas"], 1)
        previo = post(simular=True)
        self.assertGreaterEqual(previo["lecciones"], marcada["lecciones"])
        self.assertGreater(previo["lecciones"], 0)
        self.assertEqual(lecciones(), [])                                   # simular no encola
        r = post()
        self.assertEqual((r["encoladas"], r["rutas"]), (previo["lecciones"], previo["rutas"]))
        self.assertEqual(len(lecciones()), r["encoladas"])
        self.assertEqual(len(set(lecciones())), r["encoladas"])
        self.assertFalse(servidor.kv_get(f"cola_limpiada:{BETO}"))
        self.assertEqual(post(simular=True)["lecciones"], 0)                # la segunda vez no repite nada
        self.assertFalse([t for t in ia.cola.trabajos.values() if t.usuario == ANA])

    def test_lo_encolado_por_alguien_inactivo_sobrevive_al_reinicio(self):
        servidor.perfil_de(BETO)
        ejecutar("INSERT OR REPLACE INTO perfil(usuario,datos,creado,actualizado) VALUES(?,'{}',1,1)", (BETO,))
        ejecutar("DELETE FROM actividad WHERE usuario=?", (BETO,))
        self.assertFalse(servidor.activo(BETO))
        temas = [t["id"] for t in cur.areas(BETO)[next(iter(cur.areas(BETO)))]["modulos"][0]["temas_obj"][:2]]
        antes = [{"tipo": "leccion", "usuario": BETO, "etiqueta": t, "prioridad": 2, "creado": 1} for t in temas]
        antes += [{"tipo": "leccion", "usuario": BETO, "etiqueta": "ya.no.existe", "prioridad": 2, "creado": 1},
                  {"tipo": "tutor", "usuario": BETO, "etiqueta": "x", "prioridad": 0, "creado": 1}]
        with mock.patch.object(servidor.salud, "_antes", antes):
            self.assertEqual(servidor._recuperar_lecciones_de_inactivos(), 2)
            self.assertEqual(servidor._recuperar_lecciones_de_inactivos(), 0)      # no repite
        self.assertEqual({t.etiqueta for t in ia.cola.trabajos.values()}, set(temas))


class Aislamiento(Base):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        servidor.perfil_de(BETO)
        cls.area = next(iter(cur.areas(BETO)))
        cls.tema = cur.areas(BETO)[cls.area]["modulos"][0]["temas_obj"][0]["id"]
        _sembrar(cls.tema, cls.area)
        cls.trabajos = {}
        for tipo in ("leccion", "tutor", "mercado", "ciencia", "explicar", "lectura"):
            t = ia.Trabajo(tipo, lambda ctx: None, 0, ANA, MARCA)
            t.fase, t.texto, t.resultado, t.estado, t.terminado = MARCA, MARCA, {"r": MARCA}, "conflicto", None
            ia.cola.trabajos[t.id] = cls.trabajos[tipo] = t

    @classmethod
    def tearDownClass(cls):
        for t in cls.trabajos.values():
            ia.cola.trabajos.pop(t.id, None)
        for t, _ in _tablas_personales():
            ejecutar(f"DELETE FROM {t}")
        super().tearDownClass()

    def _limpio(self, texto):
        return MARCA not in texto and ANA not in texto

    def test_la_siembra_se_ve_desde_su_propio_perfil(self):
        """Control: si ana no viera la marca, las pruebas de abajo no demostrarían nada."""
        for ruta in ("/api/cola", "/api/mapa", "/api/objetivos", "/api/progreso", "/api/tareas", "/api/cuaderno/nota?id=4242"):
            self.assertIn(MARCA, self.pedir("GET", ruta, usuario=ANA)[1], ruta)

    def test_trabajo_comun_de_otra_persona_solo_da_el_estado(self):
        """Pedir algo común que ya prepara otra persona devuelve SU trabajo: se puede esperar, pero sin ver el contenido."""
        t = self.trabajos["mercado"]
        cod, txt = self.pedir("GET", f"/api/trabajo?id={t.id}")
        self.assertEqual(json.loads(txt)["estado"], "conflicto")
        self.assertNotIn(MARCA, txt)
        self.assertEqual(json.loads(self.pedir("GET", f"/api/trabajo?id={self.trabajos['tutor'].id}")[1]), {"estado": "desconocido"})

    def test_la_noticia_no_muestra_el_trabajo_que_pidio_otra_persona(self):
        nid = ejecutar("INSERT INTO noticia(titulo,url,publicada) VALUES('Noticia','https://example.org/n',?)", (time.time(),)).lastrowid
        t = self.trabajos["explicar"]
        t.etiqueta = str(nid)
        try:
            cod, txt = self.pedir("GET", f"/api/noticia?id={nid}")
            self.assertEqual(json.loads(txt)["trabajo"]["id"], t.id)      # se puede esperar
            self.assertNotIn(MARCA, txt)
            self.assertIn(MARCA, self.pedir("GET", f"/api/noticia?id={nid}", usuario=ANA)[1])
        finally:
            t.etiqueta = MARCA
            ejecutar("DELETE FROM noticia WHERE id=?", (nid,))

    def test_ninguna_lectura_muestra_datos_de_otra_persona(self):
        malas = []
        ident = next(iter(self.trabajos.values())).id
        for (metodo, ruta) in sorted(servidor.RUTAS):
            if metodo != "GET":
                continue
            for q in ("", f"?id=4242&tema={self.tema}&ref={self.tema.rsplit('.', 1)[0]}&area={self.area}",
                      f"?id={IDANA}&tema=t:{IDANA}&simbolo={IDANA}&s={IDANA}", f"?id={ident}"):
                cod, txt = self.pedir("GET", ruta + q)
                if not self._limpio(txt):
                    i = max(txt.find(MARCA), txt.find(ANA))
                    malas.append((ruta + q, cod, txt[max(0, i - 80):i + 40]))
        for ruta in ("/api/cuaderno/img/4242.png", "/api/entrega/img/4242"):
            cod, txt = self.pedir("GET", ruta)
            if cod == 200 or not self._limpio(txt):
                malas.append((ruta, cod, txt[:80]))
        self.assertEqual(malas, [], "\n" + "\n".join(map(str, malas)))

    def test_ninguna_escritura_cambia_ni_devuelve_datos_de_otra_persona(self):
        antes, malas = _foto(), []
        ident = next(iter(self.trabajos.values())).id
        for (metodo, ruta) in sorted(servidor.RUTAS):
            if metodo == "GET":
                continue
            comun = {"tema": self.tema, "area": self.area, "ref": self.tema.rsplit(".", 1)[0], "simbolo": IDANA, "estado": "borrado",
                     "respuesta": "x", "texto": "x", "frente": "x", "reverso": "x", "hilo": IDANA, "titulo": "x", "nota": 3, "accion": "borrar", "permiso": "interrumpir"}
            for ident_ in (4242, IDANA, ident):
                d = comun | {"id": ident_, "tarjeta": ident_, "objetivo": ident_, "cuaderno": ident_, "trabajo": ident_, "ids": [ident_]}
                cod, txt = self.pedir(metodo, f"{ruta}?id={ident_}", d)
                if not self._limpio(txt):
                    i = max(txt.find(MARCA), txt.find(ANA))
                    malas.append((metodo, ruta, ident_, txt[max(0, i - 80):i + 40]))
                ahora = _foto()
                for t in antes:
                    if ahora[t] != antes[t]:
                        malas.append((metodo, ruta, ident_, f"cambió {t}"))
                antes = ahora
        for t in self.trabajos.values():
            if t.estado != "conflicto" or t.id not in ia.cola.trabajos:
                malas.append(("trabajo de ana", t.tipo, t.estado))
        self.assertEqual(malas, [], "\n" + "\n".join(map(str, malas)))


class Autorizacion(Base):
    def test_la_configuracion_completa_es_solo_del_administrador(self):
        c = json.loads(self.pedir("GET", "/api/config")[1])
        self.assertFalse(c["editable"])
        for k in ("usuarios_permitidos", "administradores", "clave_acceso", "ia_url", "archivo", "datos", "hosts_permitidos"):
            self.assertNotIn(k, c)
        a = json.loads(self.pedir("GET", "/api/config", usuario=ANA)[1])
        self.assertTrue(a["editable"])
        self.assertIn("ia_url", a)

    def test_la_clave_de_acceso_no_sale_por_la_api(self):
        for u in (ANA, BETO, None):
            self.assertNotIn(CLAVE, self.pedir("GET", "/api/config", usuario=u)[1])
        antes = dict(config.C)
        os.environ.update(ACADEMIA_CLAVE=CLAVE)                # guardar vuelve a leer la configuración: que la clave siga puesta
        try:
            txt = self.pedir("POST", "/api/config", {}, usuario=ANA)[1]
            self.assertEqual(config.C["clave_acceso"], CLAVE)
        finally:
            del os.environ["ACADEMIA_CLAVE"]
            config.C.clear()
            config.C.update(antes)
        self.assertTrue(json.loads(txt)["ok"])
        self.assertNotIn(CLAVE, txt)

    def test_por_tailscale_solo_se_ve_la_propia_cuenta(self):
        self.assertEqual(json.loads(self.pedir("GET", "/api/yo")[1])["perfiles"], [BETO])
        self.assertEqual(json.loads(self.pedir("GET", "/api/yo", usuario=None)[1])["perfiles"], [ANA, BETO])   # en el propio PC se elige

    def test_la_cookie_no_cambia_la_cuenta_de_tailscale(self):
        r = json.loads(self.pedir("GET", "/api/yo", cabeceras={"Cookie": "perfil=ana%40prueba"})[1])
        self.assertEqual(r["usuario"], BETO)
        self.assertEqual(self.pedir("GET", "/api/yo", usuario="otra@fuera")[0], 403)

    def test_otra_cuenta_no_administra(self):
        for ruta in ("/api/config", "/api/horario", "/api/config/detectar"):
            r = json.loads(self.pedir("POST", ruta, {"hora": "03:33", "modelo": "x", "ia_url": "http://x"})[1])
            self.assertIn("error", r, ruta)
        self.assertNotEqual(config.C.get("modelo"), "x")


class PeticionesRotas(Base):
    def test_un_cuerpo_invalido_es_un_400(self):
        for cuerpo in (b"{no json", b"[1, 2]", b'"texto"', b"\xff\xfe"):
            self.assertEqual(self.pedir("POST", "/api/perfil", cuerpo)[0], 400, cuerpo)

    def test_el_formulario_de_la_clave_con_largo_invalido_no_cuelga(self):
        antes = config.C.get("redes_locales")
        config.C["redes_locales"] = ["10.99.0.0/16"]         # el que prueba cuenta como otro equipo de la red
        try:
            for largo in ("-5", "abc"):
                with socket.create_connection(("127.0.0.1", self.srv.server_port), timeout=5) as s:
                    s.sendall(f"POST /acceso HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: {largo}\r\n\r\n".encode())
                    self.assertIn(b" 400 ", s.recv(200).split(b"\r\n")[0], largo)
        finally:
            config.C["redes_locales"] = antes


class AreasPropias(Base):
    PLAN = {"nombre": "Cocina", "icono": "C", "grupo": "Artes", "descripcion": "d",
            "modulos": [{"id": "uno", "t": "Uno", "nivel": 1, "pre_propios": [], "pre_externos": [], "temas": ["A|a", "B|b"]}]}

    def setUp(self):
        for t in ("area_extra", "ruta_extra", "perfil"):
            ejecutar(f"DELETE FROM {t}")

    def _crear(self, usuario, nombre="Cocina"):
        class Ctx:
            def fase(self, _t):
                pass

            def chat(self, *a, **k):
                return json.loads(json.dumps(AreasPropias.PLAN))
        original, ia.buscar_web = ia.buscar_web, lambda *a, **k: []
        try:
            return lec.crear_area(Ctx(), usuario, servidor.perfil_de(usuario), nombre, "")["area"]
        finally:
            ia.buscar_web = original

    def test_dos_personas_con_un_area_del_mismo_nombre(self):
        de_ana = self._crear(ANA)
        self.assertEqual(de_ana, "p_cocina")
        de_beto = self._crear(BETO)
        self.assertEqual(fila("SELECT usuario FROM area_extra WHERE id=?", (de_ana,))["usuario"], ANA)
        self.assertNotEqual(de_ana, de_beto)
        self.assertIn(de_ana, cur.areas(ANA))
        self.assertIn(de_beto, cur.areas(BETO))
        self.assertNotIn(de_beto, cur.areas(ANA))
        self.assertEqual(self._crear(BETO), de_beto)           # rehacer la propia la reemplaza, no la duplica
        self.assertEqual(self._crear(ANA), de_ana)
        self.assertEqual(len(filas("SELECT id FROM area_extra")), 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)

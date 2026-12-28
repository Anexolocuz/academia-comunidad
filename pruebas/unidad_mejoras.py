"""Pruebas de las mejoras de auditoría: libros/lecturas autónomos por ruta y módulo,
tolerancia en tarjetas truncadas, seguridad HTTP (CSRF/CSP/ETag/límites/anti-rebinding),
salud/perdidos y sintaxis JS."""
import http.client
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
_TMP = tempfile.TemporaryDirectory()
os.environ["ACADEMIA_DATOS"] = _TMP.name
sys.path.insert(0, str(RAIZ / "app"))

import base  # noqa: E402
base.iniciar()
import ciencia  # noqa: E402
import config  # noqa: E402
import curriculo as cur  # noqa: E402
import lecciones as lec  # noqa: E402
import noticias as nt  # noqa: E402
import recomendaciones as reco  # noqa: E402
import revision as rev  # noqa: E402
import salud  # noqa: E402
import servidor  # noqa: E402
from base import ejecutar, kv_get, kv_set  # noqa: E402


U = "mejoras@prueba"


class _CtxFalso:
    def __init__(self, respuestas=()):
        self.respuestas = list(respuestas)
        self.fases = []

    def fase(self, txt):
        self.fases.append(txt)

    def chat(self, mensajes, max_tokens=1800, temperatura=0.6, esquema=None, mostrar=True, semilla=None, sanear=None):
        if not self.respuestas:
            raise ValueError("sin respuesta simulada")
        r = self.respuestas.pop(0)
        if sanear:
            r = sanear(r)
        import ia
        return ia._validada(r, esquema)


class LecturasAutonomas(unittest.TestCase):
    def setUp(self):
        for tabla in ("perfil", "ruta_extra", "leccion", "avance"):
            ejecutar(f"DELETE FROM {tabla} WHERE usuario=?", (U,))
        cur._CACHE.pop(U, None)
        ejecutar("INSERT INTO perfil(usuario,datos,creado,actualizado) VALUES(?,?,?,?)",
                 (U, json.dumps({"pesos": {"fisica": 2}}), time.time(), time.time()))

    def test_ruta_y_modulo_separados_y_sin_urls_inventadas(self):
        area = cur.areas(U)["fisica"]
        mods = area["modulos"][:2]
        orig_bl = ciencia.buscar_lecturas
        orig_bf = None
        import verificacion as vf
        orig_bf = vf.buscar_fuentes

        def fake_buscar(q, n=8, **kw):
            return [
                {"titulo": f"Book for {q}", "autores": "Landau", "anio": 2020, "tipo": "libro",
                 "doi": "https://doi.org/10.1000/book1", "url": f"https://openalex.org/W{abs(hash(q)) % 9999}",
                 "abierto": None, "citas": 500, "resumen": "Comprehensive textbook."},
                {"titulo": f"Review for {q}", "autores": "Einstein", "anio": 2023, "tipo": "paper",
                 "doi": "", "url": f"https://openalex.org/R{abs(hash(q)) % 9999}",
                 "abierto": None, "citas": 80, "resumen": "Survey review."},
            ]

        ciencia.buscar_lecturas = fake_buscar
        vf.buscar_fuentes = lambda *a, **kw: []
        kv_set(f"consulta_en:{mods[0]['ref']}", "classical mechanics")
        kv_set(f"consulta_en:{mods[1]['ref']}", "electromagnetism")
        try:
            ctx = _CtxFalso([
                {"seleccion": [{"i": 0, "tipo": "libro", "por_que": "Base sólida"}]},
                {"seleccion": [{"i": 0, "tipo": "libro", "por_que": "Texto de módulo 2"}]},
            ])
            n0 = rev._guardar_lecturas_area(U, area, {
                mods[0]["id"]: ciencia.libros_y_lecturas_modulo(ctx, area, mods[0], max_items=4),
                mods[1]["id"]: ciencia.libros_y_lecturas_modulo(ctx, area, mods[1], max_items=4),
            })
            self.assertEqual(n0, 2)
            # Respaldo si la IA devuelve índice fuera de rango: usa candidatos reales igualmente
            ctx_bad = _CtxFalso([{"seleccion": [{"i": 99, "tipo": "libro", "por_que": "Inválido"}]}])
            res_fb = ciencia.libros_y_lecturas_modulo(ctx_bad, area, mods[0], max_items=2)
            self.assertEqual([x["t"] for x in res_fb], ["Book for classical mechanics", "Review for classical mechanics"])
            self.assertTrue(ciencia._es_tienda("https://www.buscalibre.pe/libro/123"))
            self.assertFalse(ciencia._es_tienda("https://openlibrary.org/works/OL2664272W"))

            # Si la IA rechaza homónimos devolviendo seleccion=[], NO guarda basura en fallback
            ciencia.buscar_lecturas = lambda q, n=8, **kw: [
                {"titulo": "Burkina Faso Vulnerability Assessment", "autores": "World Bank", "anio": 2015,
                 "tipo": "libro", "doi": "", "url": "https://doi.org/10.1596/15539", "citas": 10, "resumen": ""},
            ]
            ctx_vacio = _CtxFalso([{"seleccion": []}])
            self.assertEqual(ciencia.libros_y_lecturas_modulo(ctx_vacio, area, mods[0], max_items=4), [])

            # excluir_urls evita repetir libros entre módulos hermanos
            ciencia.buscar_lecturas = fake_buscar
            ctx_ex = _CtxFalso([{"seleccion": [{"i": 0, "tipo": "paper", "por_que": "Alternativa real"}]}])
            res_ex = ciencia.libros_y_lecturas_modulo(
                ctx_ex, area, mods[0], max_items=4, excluir_urls={res_fb[0]["u"]})
            self.assertEqual([x["t"] for x in res_ex], ["Review for classical mechanics"])
        finally:
            ciencia.buscar_lecturas = orig_bl
            vf.buscar_fuentes = orig_bf

        areas_u = cur.areas(U)
        m0_lect = areas_u["fisica"]["modulos"][0]["lecturas"]
        m1_lect = areas_u["fisica"]["modulos"][1]["lecturas"]
        self.assertEqual(len(m0_lect), 1)
        self.assertIn("classical mechanics", m0_lect[0]["t"])
        self.assertEqual(m0_lect[0]["por_que"], "Base sólida")
        self.assertEqual(len(m1_lect), 1)
        self.assertIn("electromagnetism", m1_lect[0]["t"])

        # En ruta salen ambos módulos; en módulo sale solo el suyo
        r_ruta = reco.para_area(U, "fisica", ["global"])
        r_mod0 = reco.para_modulo(U, mods[0]["ref"], ["global"])
        self.assertEqual({x["t"] for x in r_ruta["lecturas"]},
                         {"Book for classical mechanics", "Book for electromagnetism"})
        self.assertEqual([x["t"] for x in r_mod0["lecturas"]], ["Book for classical mechanics"])
        # En mapa() llegan ya listas por módulo
        mapa_f = next(x for x in cur.mapa(U) if x["id"] == "fisica")
        self.assertEqual(len(mapa_f["modulos"][0]["lecturas"]), 1)
        self.assertEqual(len(mapa_f["modulos"][1]["lecturas"]), 1)

    def test_fuentes_locales_con_doi_cuentan_y_agregada_no(self):
        tid = "fisica.mediciones.0"
        fuentes = [
            {"titulo": "OpenAlex Paper", "url": "https://doi.org/10.1000/real", "tipo": "paper", "doi": "10.1000/real"},
            {"titulo": "Agregada sin revisar", "url": "https://doi.org/10.1000/ag", "tipo": "paper", "doi": "10.1000/ag", "agregada": {"modelo": "gemma"}},
            {"titulo": "Web sin verificar", "url": "https://blog.ejemplo/x", "tipo": "web"},
        ]
        ejecutar("""INSERT INTO leccion(usuario,tema,contenido,ejercicios,fuentes,modelo,creado)
                    VALUES(?,?,?,?,?,?,?)""",
                 (U, tid, "## 🎯 Objetivos\n## Parte 1 · x", "{}", json.dumps(fuentes), "gemma-4", time.time()))
        urls = [f["url"] for f in reco._fuentes_de(U, [tid], solo_verificadas=True)]
        self.assertEqual(urls, ["https://doi.org/10.1000/real"])


class ToleranciaTarjetas(unittest.TestCase):
    def test_descarta_tarjeta_13_truncada_y_conserva_leccion(self):
        buenas_q = [{"tipo": "opcion", "pregunta": f"P{i}?", "opciones": ["a", "b", "c", "d"], "correcta": 0, "explicacion": "E"}
                    for i in range(6)]
        tarjetas = [{"frente": f"F{i}", "reverso": f"R{i}"} for i in range(13)] + [{"reverso": "solo reverso"}]
        ctx = _CtxFalso([{"quiz": buenas_q, "tarjetas": tarjetas}])
        ej = lec.generar_ejercicios(ctx, {"t": "Control"}, {"nombre": "Robótica"}, "## Tema\nContenido")
        self.assertEqual(len(ej["tarjetas"]), 13)
        self.assertEqual(len(ej["quiz"]), 6)


class SeguridadYCuerpo(unittest.TestCase):
    def _dummy_handler(self, headers, body=b"", client=("127.0.0.1", 55555)):
        h = servidor.Manejador.__new__(servidor.Manejador)
        h.client_address = client
        h.headers = http.client.HTTPMessage()
        for k, v in headers.items():
            h.headers[k] = v
        h.rfile = io.BytesIO(body)
        h.wfile = io.BytesIO()
        sent = {"code": None, "headers": {}, "body": b""}
        h.send_response = lambda c, m=None: sent.__setitem__("code", c)
        h.send_header = lambda k, v: sent["headers"].__setitem__(k.lower(), v)
        h.end_headers = lambda: servidor.Manejador.end_headers(h) if False else None
        return h, sent

    def test_csp_y_etag_304(self):
        d = tempfile.mkdtemp(prefix="ac_web_")
        try:
            f = Path(d) / "prueba.js"
            f.write_bytes(b"console.log(1);")
            h, _ = self._dummy_handler({"Accept-Encoding": "identity"})
            resp = {"code": None, "headers": {}, "written": b""}
            h.send_response = lambda c, m=None: resp.__setitem__("code", c)
            h.send_header = lambda k, v: resp["headers"].__setitem__(k, v)
            h.end_headers = lambda: servidor.Manejador.end_headers(h)
            orig_super = http.server.BaseHTTPRequestHandler.end_headers
            http.server.BaseHTTPRequestHandler.end_headers = lambda self: None
            try:
                h.wfile = io.BytesIO()
                h.archivo(f)
                self.assertEqual(resp["code"], 200)
                self.assertIn("Content-Security-Policy", resp["headers"])
                etag = resp["headers"].get("ETag")
                self.assertTrue(etag)
                # Segunda petición con If-None-Match → 304
                h2, _ = self._dummy_handler({"If-None-Match": etag})
                resp2 = {"code": None, "headers": {}}
                h2.send_response = lambda c, m=None: resp2.__setitem__("code", c)
                h2.send_header = lambda k, v: resp2["headers"].__setitem__(k, v)
                h2.end_headers = lambda: None
                h2.wfile = io.BytesIO()
                h2.archivo(f)
                self.assertEqual(resp2["code"], 304)
                self.assertEqual(h2.wfile.getvalue(), b"")
            finally:
                http.server.BaseHTTPRequestHandler.end_headers = orig_super
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def test_cuerpo_limites_y_validacion(self):
        h_bad, _ = self._dummy_handler({"Content-Length": "abc"})
        with self.assertRaises(servidor._ErrorHTTP) as cm:
            h_bad.cuerpo()
        self.assertEqual(cm.exception.codigo, 400)

        h_big, _ = self._dummy_handler({"Content-Length": "5000000"})
        with self.assertRaises(servidor._ErrorHTTP) as cm2:
            h_big.cuerpo(max_bytes=2_000_000)
        self.assertEqual(cm2.exception.codigo, 413)

    def test_csrf_sec_fetch_y_post_navegador_sin_json(self):
        import urllib.request
        srv = servidor.ThreadingHTTPServer(("127.0.0.1", 0), servidor.Manejador)
        port = srv.server_address[1]
        import threading
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            # Sec-Fetch-Site: cross-site → 403
            req = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/cola/limpiar",
                data=b"{}", method="POST",
                headers={"Content-Type": "application/json", "Sec-Fetch-Site": "cross-site"},
            )
            with self.assertRaises(urllib.error.HTTPError) as e1:
                urllib.request.urlopen(req)
            self.assertEqual(e1.exception.code, 403)

            # Navegador (Origin presente) enviando POST vacío sin X-Academia ni JSON → 403
            req2 = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/cola/limpiar",
                data=b"", method="POST",
                headers={"Origin": f"http://127.0.0.1:{port}"},
            )
            with self.assertRaises(urllib.error.HTTPError) as e2:
                urllib.request.urlopen(req2)
            self.assertEqual(e2.exception.code, 403)

            # Con X-Academia: 1 pasa
            req3 = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/cola/limpiar",
                data=b"", method="POST",
                headers={"Origin": f"http://127.0.0.1:{port}", "X-Academia": "1"},
            )
            with urllib.request.urlopen(req3) as r3:
                self.assertEqual(r3.status, 200)
                self.assertIn("Content-Security-Policy", r3.headers)
        finally:
            srv.shutdown()
            srv.server_close()

    def test_validar_peer_bloquea_rebinding(self):
        class _Sock:
            def __init__(self, ip):
                self.ip = ip
            def getpeername(self):
                return (self.ip, 80)

        with self.assertRaises(Exception):
            nt._validar_peer(_Sock("127.0.0.1"))
        with self.assertRaises(Exception):
            nt._validar_peer(_Sock("192.168.1.1"))
        nt._validar_peer(_Sock("93.184.216.34"))


class SaludYSintaxisJS(unittest.TestCase):
    def test_limpiar_perdidos_y_js_valido(self):
        prev = kv_get("cola_perdidos")
        try:
            kv_set("cola_perdidos", [{"tipo": "verificar", "etiqueta": "tema:fisica.mediciones.0"}])
            self.assertEqual(len(salud.perdidos_visibles()), 1)
            self.assertEqual(salud.limpiar_perdidos(), 1)
            self.assertEqual(salud.perdidos_visibles(), [])
        finally:
            kv_set("cola_perdidos", prev)

        node = shutil.which("node")
        if not node:
            self.skipTest("node no instalado")
        for f in sorted((RAIZ / "web").glob("*.js")):
            res = subprocess.run([node, "--check", str(f)], capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, f"Error JS en {f.name}: {res.stderr}")


class BlindajeIALocal(unittest.TestCase):
    def test_frenado_searxng_detecta_motores_suspendidos(self):
        import ia
        orig_get = ia._get_json
        orig_cfg = dict(config.C)
        ia._busq["cache"].clear()
        ia._busq["pausa_hasta"] = 0.0
        ia._busq["intervalo"] = ia.INTERVALO_BUSQUEDA
        ia._busq["motores_caidos"] = set()
        config.C["searx_url"] = "http://127.0.0.1:8888"
        ia._get_json = lambda u, t=20: {
            "results": [{"url": "https://es.wikipedia.org/wiki/Control", "title": "Control", "content": "texto"}],
            "unresponsive_engines": [["brave", "Suspended: too many requests"]],
        }
        try:
            res = ia.buscar_web("control automatico prueba")
            self.assertEqual(len(res), 1)
            self.assertGreater(ia._busq["intervalo"], ia.INTERVALO_BUSQUEDA)
            self.assertIn("brave", ia._busq["motores_caidos"])
        finally:
            ia._get_json = orig_get
            config.C.clear()
            config.C.update(orig_cfg)

    def test_comparar_lotes_y_saneo_truncado(self):
        import verificacion as vf
        fs = [{"titulo": "F0", "url": "https://doi.org/10.1/x", "texto": "texto fuente",
               "clase": "paper", "fiabilidad": {"nivel": 4, "tipo": "académica", "dominio": "doi.org"}}]
        afirm = [f"Afirmacion {i}" for i in range(7)]  # >5: divide en 2 lotes (5 + 2)
        ctx = _CtxFalso([
            {"resultados": [{"afirmacion": f"Afirmacion {i}", "veredicto": "confirmada", "apoyan": [0],
                             "contradicen": [], "matiz": "ok"} for i in range(5)],
             "diferencias": [{"aspecto": "A", "detalle": "D", "fuentes": [0]}], "conclusion": "Lote 1."},
            {"resultados": [
                {"afirmacion": "Afirmacion 5", "veredicto": "confirmada", "apoyan": [0], "contradicen": [], "matiz": "ok"},
                {"afirmacion": "Afirmacion 6", "veredicto": "sin evidencia", "apoyan": [], "contradicen": [], "matiz": ""},
                {"veredicto": "confirmada"},  # truncada sin "afirmacion" → descartada por sanear
            ], "diferencias": [{"aspecto": "A", "detalle": "duplicada", "fuentes": [0]}], "conclusion": "Lote 2."},
        ])
        r = vf.comparar(ctx, afirm, fs)
        self.assertEqual(len(r["resultados"]), 7)
        self.assertEqual(len(r["diferencias"]), 1)
        self.assertIn("Lote 1.", r["conclusion"])

    def test_citas_agrupadas_equilibrar_verificar_pronostico_y_openalex(self):
        # 1) Citas agrupadas [P1, P2] y preservación de intervalos matemáticos [1, 2] y x[3]
        out = lec.limpiar_citas("Texto [P1, P2, P9] y web [1] [99] con x[3] y rango [1, 2] y [P0].", n_web=2, n_papers=2)
        self.assertIn("[P1] [P2]", out)
        self.assertNotIn("[P9]", out)
        self.assertNotIn("[99]", out)
        self.assertNotIn("[P0]", out)
        self.assertIn("x[3]", out)
        self.assertIn("rango [1, 2]", out)

        # 2) Compactar por secciones
        comp = lec._compactar_leccion("## 🎯 Obj\nA\n\n## Parte 1\n" + "B" * 3000 + "\n\n## Parte 2\n" + "C" * 3000, limite=2500)
        self.assertLessEqual(len(comp), 2500)
        self.assertIn("Parte 1", comp)
        self.assertIn("Parte 2", comp)

        # 3) Equilibrar opciones + verificar claves
        q = {"tipo": "opcion", "pregunta": "¿Por qué pasa X?",
             "opciones": ["Corta A", "Esta es una explicación sumamente detallada y precisa que delata la respuesta correcta.", "Corta C", "Corta D"],
             "correcta": 1}
        self.assertTrue(lec.opciones_sesgadas(q))
        ctx_eq = _CtxFalso([{"ajustes": [{"i": 0, "opciones": [
            "Esta es una alternativa falsa A redactada con el mismo rigor técnico y extensión comparable.",
            q["opciones"][1],
            "Esta es una alternativa falsa C redactada con el mismo rigor técnico y extensión comparable.",
            "Esta es una alternativa falsa D redactada con el mismo rigor técnico y extensión comparable.",
        ]}]}])
        lec.equilibrar_opciones(ctx_eq, [q])
        self.assertFalse(lec.opciones_sesgadas(q))

        ctx_ver = _CtxFalso([{"respuesta": 1}, {"respuesta": 0}])  # 1 confirma, 1 discrepa
        q2 = {"tipo": "opcion", "pregunta": "Q2", "opciones": ["a", "b", "c", "d"], "correcta": 2}
        conf = lec.verificar_claves(ctx_ver, "Tema X", [q, q2], minimo=1)
        self.assertEqual(len(conf), 1)
        self.assertEqual(conf[0]["pregunta"], "¿Por qué pasa X?")

        # 4) _sanear_pronostico y clave OpenAlex en nube/secretos
        import acciones as ac, nube, secretos
        saneado = ac._sanear_pronostico({"p_sube": 140, "escenarios": [{"probabilidad": -5, "noticias": [0, "x"]}] * 4})
        self.assertEqual(saneado["p_sube"], 99)
        self.assertEqual(saneado["escenarios"][0]["probabilidad"], 0)
        self.assertEqual(saneado["escenarios"][0]["noticias"], [0])

        prev_oa = secretos.obtener("openalex")
        try:
            adm = nube.guardar_admin({"openalex_clave": "oa_demo_clave_1234"})
            self.assertTrue(adm["tiene_openalex"])
            self.assertEqual(secretos.obtener("openalex"), "oa_demo_clave_1234")
        finally:
            secretos.guardar("openalex", prev_oa)


class IdiomasYFuentesInvestigacion(unittest.TestCase):
    def setUp(self):
        for tabla in ("perfil",):
            ejecutar(f"DELETE FROM {tabla} WHERE usuario=?", (U,))

    def test_perfil_idioma_nativo_y_sabe(self):
        self.assertEqual(cur.idiomas_de(None), ["es"])
        self.assertEqual(cur.idiomas_de({"idioma_nativo": "es-CO", "idiomas_sabe": ["en-US", "Español", "fr", "en"]}),
                         ["es", "en", "fr"])

        # Guardar vía r_perfil normaliza y no duplica el idioma nativo dentro de idiomas_sabe
        res = servidor.r_perfil(U, {}, {"idioma_nativo": "es", "idiomas_sabe": ["en", "es", "fr"]}, None)
        self.assertTrue(res["ok"])
        p = servidor.perfil_de(U)
        self.assertEqual(p["idioma_nativo"], "es")
        self.assertEqual(p["idiomas_sabe"], ["en", "fr"])
        tp = lec.texto_perfil(p)
        self.assertIn("Idioma nativo: Español", tp)
        self.assertIn("Inglés", tp)

    def test_filtro_idioma_y_consultas_idiomas(self):
        # Lituano descartado incluso al estudiar japonés para quien sabe es + en
        self.assertFalse(ciencia._idioma_aceptable("Japonų kalbos vadovėlis. D. 1 : (JLPT 5 lygis)", (), ("es", "en", "ja")))
        # Ruso en cirílico descartado si solo sabe español e inglés (salvo si estudia ruso)
        self.assertFalse(ciencia._idioma_aceptable("Русская грамматика", (), ("es", "en")))
        self.assertTrue(ciencia._idioma_aceptable("Русская грамматика", (), ("es", "ru")))
        # Metadato Open Library en alemán descartado para quien sabe solo es + en
        self.assertFalse(ciencia._idioma_aceptable("Einführung in die Physik", ("ger",), ("es", "en")))
        self.assertTrue(ciencia._idioma_aceptable("Introducción a la física", ("spa",), ("es",)))
        # Quien solo sabe español no recibe libros en inglés en materias técnicas
        self.assertFalse(ciencia._idioma_aceptable("Introduction to Control Systems Engineering", (), ("es",)))
        self.assertTrue(ciencia._idioma_aceptable("Introduction to Control Systems Engineering", (), ("es", "en")))

        # Las consultas de módulos de idiomas se limpian a inglés/español buscable
        area_zh = cur.areas()["chino"]
        mod_hsk1 = next(m for m in area_zh["modulos"] if m["id"] == "hsk1")
        target, q_bibs, q_es, q_en = ciencia._consultas_modulo_idioma(area_zh, mod_hsk1, ("es", "en"))
        self.assertEqual(target, "zh")
        self.assertTrue(any("Chinese" in q and "HSK 1" in q for q in q_bibs + q_en))
        self.assertTrue(any("Chino" in q for q in q_bibs + q_es))
        self.assertFalse(ciencia._menciona_idioma_objetivo("Gramática española", "manual", "zh"))
        self.assertTrue(ciencia._menciona_idioma_objetivo("HSK 1 Standard Course", "Mandarin Chinese", "zh"))

    def test_respaldo_arxiv_doaj_hal_wikibooks_sin_openalex(self):
        orig_cons = ciencia._consultar
        orig_cr = ciencia._crossref
        orig_ax = ciencia._arxiv
        orig_dj = ciencia._doaj
        orig_hl = ciencia._hal
        kv_set("papers:test control teoria", None)
        kv_set("frontera:test control teoria", None)
        ciencia._consultar = lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("429"))
        ciencia._crossref = lambda q, n: []
        ciencia._arxiv = lambda q, n=6: [{
            "titulo": "Optimal Control Survey", "autores": "Smith", "anio": 2025, "revista": "arXiv",
            "citas": 0, "tipo": "preprint", "doi": "https://arxiv.org/abs/2501.00001",
            "url": "https://arxiv.org/abs/2501.00001", "abierto": "https://arxiv.org/pdf/2501.00001",
            "resumen": "Control review abstract.", "idiomas": ["en"], "openalex": "https://arxiv.org/abs/2501.00001"
        }]
        ciencia._doaj = lambda q, n=6, idiomas=None: [{
            "titulo": "Control Digital Aplicado", "autores": "Pérez", "anio": 2024, "revista": "DOAJ",
            "citas": 0, "tipo": "article", "doi": "https://doi.org/10.1000/doaj1",
            "url": "https://doi.org/10.1000/doaj1", "abierto": "https://doi.org/10.1000/doaj1",
            "resumen": "Artículo abierto de control.", "idiomas": ["es"], "openalex": "https://doi.org/10.1000/doaj1"
        }]
        ciencia._hal = lambda q, n=5, idiomas=None: []
        try:
            ps = ciencia.buscar("test control teoria", n=4)
            self.assertEqual(len(ps), 2)
            fr = ciencia.frontera("test control teoria", n=4)
            self.assertEqual(len(fr), 2)
            self.assertEqual({x["clase"] for x in fr}, {"preprint nuevo", "revisión"})
        finally:
            ciencia._consultar = orig_cons
            ciencia._crossref = orig_cr
            ciencia._arxiv = orig_ax
            ciencia._doaj = orig_dj
            ciencia._hal = orig_hl

    def test_fuentes_json_valido_y_completo(self):
        cfg = json.loads((RAIZ / "config" / "fuentes.json").read_text(encoding="utf-8"))
        regiones = set(cfg["regiones"])
        urls = [f["u"] for f in cfg["fuentes"]]
        self.assertEqual(len(urls), len(set(urls)), "URLs duplicadas en config/fuentes.json")
        areas_lectura = {f["area"] for f in cfg["fuentes"] if f.get("tipo") == "lectura"}
        # Todos los idiomas del catálogo tienen al menos 1 feed de lectura
        for idi_id in ("chino", "coreano", "japones", "ruso", "aleman", "ingles", "frances", "portugues"):
            self.assertIn(idi_id, areas_lectura, f"Falta feed de lectura para {idi_id}")
        for f in cfg["fuentes"]:
            self.assertTrue(f["u"].startswith(("http://", "https://")))
            if f.get("tipo") != "lectura":
                self.assertIn(f.get("region"), regiones, f"Región desconocida en {f['n']}")


if __name__ == "__main__":
    unittest.main()

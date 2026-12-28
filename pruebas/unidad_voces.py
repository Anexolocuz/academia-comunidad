#!/usr/bin/env python3
"""Capa «Voces» de las noticias (app/voces.py). Sin internet ni IA: respuestas grabadas con la forma de cada API.
Uso: python3 pruebas/unidad_voces.py"""
import copy
import json
import os
import socket
import sys
import tempfile
import time
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

RAIZ = Path(__file__).resolve().parent.parent
_TMP = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ.update(ACADEMIA_DATOS=_TMP.name, ACADEMIA_LLAMA="http://127.0.0.1:9", ACADEMIA_SEARX="", ACADEMIA_AIGATE="")
sys.path.insert(0, str(RAIZ / "app"))

import base  # noqa: E402
base.iniciar()
import ciencia  # noqa: E402
import config  # noqa: E402
import ia  # noqa: E402
import noticias as nt  # noqa: E402
import secretos  # noqa: E402
import voces  # noqa: E402
from base import ejecutar, fila  # noqa: E402

TITULO = "Acme Robotics will close its Medellin factory in 2027"
ART = ("Acme Robotics will close its Medellin factory. “We cannot keep the plant open at these costs,” said chief executive Laura Peña. "
       "Union leader Pedro Ruiz said the closure will leave 400 families without income.")
FS = [{"fuente": "Diario Uno", "titulo": TITULO, "url": "https://uno.example/a", "texto": ART, "resumen": ART, "leido": True,
       "origen": "rss", "firma": "Ana Gómez", "fiabilidad": {"nivel": 3, "tipo": "medio de calidad", "dominio": "uno.example"}},
      {"fuente": "Diario Dos", "titulo": TITULO, "url": "https://dos.example/b", "texto": "The factory employs 400 people.", "resumen": "",
       "leido": True, "origen": "rss", "firma": "", "fiabilidad": {"nivel": 3, "tipo": "medio de calidad", "dominio": "dos.example"}},
      {"fuente": "Diario Tres", "titulo": TITULO, "url": "https://tres.example/c", "texto": "It closes in 2027.", "resumen": "",
       "leido": True, "origen": "rss", "firma": "", "fiabilidad": {"nivel": 2, "tipo": "general", "dominio": "tres.example"}}]
COMPARACION = {"afirmaciones": [{"texto": "La planta cierra en 2027", "tipo": "hecho", "fuentes": [0, 1, 2]},
                                {"texto": "Quedan 400 familias sin ingreso", "tipo": "cifra", "fuentes": [0]},
                                {"texto": "a", "tipo": "hecho", "fuentes": [1]}, {"texto": "b", "tipo": "hecho", "fuentes": [2]}],
               "diferencias": [{"aspecto": "Empleos", "detalle": "400 familias o 400 personas"}],
               "enfoques": [{"fuente": i, "angulo": "x", "tono": "neutral", "omite": ""} for i in range(3)],
               "contradicciones": [], "conclusion": "c"}


def voz(**k):
    return {"nombre": "Laura Peña", "rol": "directora ejecutiva de Acme", "figura_publica": True, "tipo": "directivo",
            "relacion": "parte interesada", "afirma": "No pueden sostener la planta", "cita": "We cannot keep the plant open at these costs",
            "fuente": 0} | k


VOCES = {"voces": [voz(), voz(nombre="Pedro Ruiz", rol="líder sindical Pedro Ruiz", figura_publica=False, tipo="afectado", relacion="afectada",
                              afirma="Pedro Ruiz advierte por las familias", cita="Pedro Ruiz said the closure will leave 400 families"),
                   voz(nombre="Inventada", cita="esta frase no aparece en ninguna parte"), voz(fuente=1)],
         "punto_de_vista": ["Si una empresa debe priorizar el empleo local"], "consulta_cientifica": "plant closure employment effects"}


class Ctx:
    def __init__(self, *respuestas):
        self.r, self.prompts = list(respuestas), []

    def fase(self, t):
        pass

    def chat(self, mensajes, esquema=None, **k):
        self.prompts.append(mensajes[-1]["content"])
        r = self.r.pop(0)
        if isinstance(r, Exception):
            raise r
        r = copy.deepcopy(r)
        errores = ia.errores_esquema(r, esquema)
        assert not errores, errores
        return r


class Base(unittest.TestCase):
    def setUp(self):
        self.antes = dict(config.C)
        config.C["voces_conectores"] = []
        ejecutar("DELETE FROM noticia")
        base.kv_set("voces_x", {})
        secretos.guardar("voces", "")
        ejecutar("INSERT INTO noticia(id,titulo,url,fuente,publicada,resumen,tipo) VALUES(1,?,?,?,?,?,'noticia')",
                 (TITULO, "https://uno.example/a", "Diario Uno", time.time(), ART))
        for obj, nombre, valor in ((nt, "fuentes_de", lambda nid, **k: ({"titulo": TITULO}, copy.deepcopy(FS))),
                                   (nt, "url_publica", lambda u: "://" in u and "127.0.0.1" not in u and "192.168." not in u),
                                   (ia, "buscar_web", lambda *a, **k: []),
                                   (ciencia, "buscar", lambda *a, **k: [{"autores": "Roe", "titulo": "Closures", "anio": 2020, "url": "https://doi.org/1"}]),
                                   (socket, "create_connection", self._sin_red)):
            p = mock.patch.object(obj, nombre, valor)
            p.start()
            self.addCleanup(p.stop)

    def tearDown(self):
        config.C.clear()
        config.C.update(self.antes)

    @staticmethod
    def _sin_red(*a, **k):
        raise AssertionError("una prueba intentó salir a internet")

    def profundo(self):
        return json.loads(fila("SELECT profundo FROM noticia WHERE id=1")["profundo"] or "{}")

    def grabar(self, respuestas):
        """Sustituye la red: {trozo de la URL: respuesta o error}. Devuelve la lista de peticiones hechas."""
        pedidas = []

        def _json(url, params=None, cabeceras=None, datos=None):
            pedidas.append((url, params or {}, cabeceras or {}, datos))
            for trozo, r in respuestas.items():
                if trozo in url + " " + str(params):
                    if isinstance(r, Exception):
                        raise r
                    return copy.deepcopy(r)
            raise AssertionError("petición no grabada: " + url)
        p = mock.patch.object(voces, "_json", _json)
        p.start()
        self.addCleanup(p.stop)
        return pedidas


class Capa(Base):
    def test_solo_quedan_voces_con_cita_comprobada(self):
        d = voces.capa(Ctx(VOCES), 1)
        self.assertEqual([v["nombre"] for v in d["voces"]], ["Laura Peña", ""])
        self.assertEqual(d["descartadas"], 2)                         # la inventada y la atribuida a otra fuente
        self.assertEqual(d["voces"][0]["url"], "https://uno.example/a")

    def test_de_un_particular_no_queda_el_nombre(self):
        d = voces.capa(Ctx(VOCES), 1)
        self.assertNotRegex(json.dumps(d["voces"], ensure_ascii=False), "Pedro|Ruiz")
        self.assertIn("sindical", d["voces"][1]["rol"])

    def test_periodistas_y_expertos_no_salen_de_la_ia(self):
        d = voces.capa(Ctx(VOCES), 1)
        self.assertEqual(d["periodistas"], [{"nombre": "Ana Gómez", "medio": "Diario Uno", "url": "https://uno.example/a"}])
        self.assertEqual(d["expertos"][0]["titulo"], "Closures")

    def test_no_cambia_la_verificacion(self):
        nt.comparar(Ctx(COMPARACION), 1, con_voces=False)
        sola = self.profundo()
        self.assertNotIn("voces", sola)
        nt.comparar(Ctx(COMPARACION, VOCES), 1)
        con = self.profundo()
        quitar = lambda c: {k: v for k, v in c.items() if k != "creado"}
        self.assertEqual(quitar(sola["comparacion"]), quitar(con["comparacion"]))
        e = con["voces"]["espectro"]
        self.assertEqual(e["establecido"], ["La planta cierra en 2027"])
        self.assertEqual(e["discutido"], ["Empleos: 400 familias o 400 personas"])
        self.assertEqual(e["punto_de_vista"], VOCES["punto_de_vista"])

    def test_si_fallan_las_voces_la_comparacion_no_se_pierde(self):
        with mock.patch("builtins.print"):
            nt.comparar(Ctx(COMPARACION, ValueError("se cayó: detalle interno")), 1)
        pr = self.profundo()
        self.assertEqual(len(pr["comparacion"]["afirmaciones"]), 4)
        self.assertNotIn("detalle interno", pr["voces"]["error"])

    def test_la_rutina_diaria_no_pide_voces(self):
        with mock.patch.object(nt, "comparar") as cmp, mock.patch.object(nt, "explicar"), mock.patch.object(nt, "analizar"):
            nt.a_fondo_completo(Ctx(), 1)
        self.assertFalse(cmp.call_args.kwargs["con_voces"])

    def test_una_sola_busqueda_en_searxng_y_solo_de_la_misma_historia(self):
        hechas = []

        def buscar(q, n=6, idioma="es"):
            hechas.append(q)
            return [{"titulo": "Acme Robotics Medellin factory statement", "url": "https://acme.example/n", "texto": "close factory"},
                    {"titulo": "Recetas de cocina", "url": "https://otra.example/x", "texto": "nada"}]
        ctx = Ctx(VOCES)
        with mock.patch.object(ia, "buscar_web", buscar), mock.patch.object(nt, "_texto_articulo", lambda *a: ""):
            voces.capa(ctx, 1)
        self.assertEqual(len(hechas), 1)
        self.assertIn("acme.example", ctx.prompts[0])
        self.assertNotIn("otra.example", ctx.prompts[0])


class Opinion(Base):
    def _hn(self, n=8, texto="Closing this plant is a terrible decision, number {}"):
        return {"'story'": {"hits": [{"objectID": "77", "title": TITULO, "num_comments": n}, {"objectID": "78", "title": "Otra cosa", "num_comments": 900}]},
                "comment,story_77": {"hits": [{"objectID": str(100 + i), "author": f"persona{i}", "comment_text": "<p>" + texto.format(i) + "</p>"}
                                              for i in range(n)]}}

    def test_apagada_no_sale_a_la_red(self):
        with mock.patch.object(voces, "_abrir", self._sin_red):
            self.assertIsNone(voces.capa(Ctx(VOCES), 1)["opinion"])

    def test_los_conteos_los_hace_el_codigo_y_las_citas_son_literales(self):
        config.C["voces_conectores"] = ["hn"]
        self.grabar(self._hn())
        r = {"pregunta": "¿Debe cerrar?", "mensajes": [{"i": 0, "postura": "en_contra"}, {"i": 0, "postura": "a_favor"}, {"i": 1, "postura": "en_contra"},
             {"i": 2, "postura": "en_contra"}, {"i": 3, "postura": "en_contra"}, {"i": 4, "postura": "matizada"}, {"i": 5, "postura": "no_opina"}]}
        o = voces.capa(Ctx(VOCES, r), 1)["opinion"]
        self.assertEqual({p["postura"]: p["n"] for p in o["posturas"]}, {"en_contra": 4, "matizada": 1})
        self.assertEqual((o["total"], o["sin_postura"], o["leidos"]), (5, 3, 8))
        ej = o["posturas"][0]["ejemplos"]
        self.assertEqual(len(ej), 3)
        self.assertEqual(ej[0], {"cita": "Closing this plant is a terrible decision, number 0", "lugar": "Hacker News",
                                 "url": "https://news.ycombinator.com/item?id=100"})
        self.assertNotIn("persona", json.dumps(o))                    # ningún nombre de usuario

    def test_pocos_mensajes_no_son_opinion_publica(self):
        config.C["voces_conectores"] = ["hn"]
        self.grabar(self._hn(3))
        self.assertTrue(voces.capa(Ctx(VOCES), 1)["opinion"]["pocos"])   # y no se llama a la IA (Ctx no tiene más respuestas)

    def test_un_mensaje_por_persona_y_sin_datos_personales(self):
        config.C["voces_conectores"] = ["hn"]
        h = self._hn(2, "Hola @pepe y @ana@red.example, escríbeme a yo@correo.example o al +57 300 123 4567 desde 2024-10-01")
        h["comment,story_77"]["hits"][1]["author"] = "persona0"
        self.grabar(h)
        ms, _ = voces.reunir(TITULO, 0)
        self.assertEqual(len(ms), 1)
        self.assertNotRegex(ms[0]["texto"], "pepe|ana|correo.example|4567")
        self.assertIn("2024-10-01", ms[0]["texto"])

    def test_bluesky(self):
        voces.guardar("bluesky", True, {"usuario": "yo.example", "clave": "abcd-efgh"})
        post = lambda i, **a: {"uri": f"at://did:plc:u{i}/app.bsky.feed.post/r{i}", "author": {"handle": "h"} | a,
                               "record": {"text": f"Opinión <b>pública</b> bastante larga número {i}"}}
        ped = self.grabar({"createSession": {"accessJwt": "JWT"}, "searchPosts": {"posts": [
            post(1), post(2, labels=[{"val": "!no-unauthenticated"}])]}})
        ms, lugares = voces.reunir(TITULO, 0)
        self.assertEqual([m["url"] for m in ms], ["https://bsky.app/profile/did:plc:u1/post/r1"])
        self.assertIn("<b>", ms[0]["texto"])                          # texto plano: se conserva y lo escapa la interfaz
        self.assertEqual(ped[1][2]["Authorization"], "Bearer JWT")
        self.assertNotIn("abcd-efgh", ped[1][0] + str(ped[1][1]))

    def test_mastodon_solo_usa_lo_publico(self):
        voces.guardar("mastodon", True, {"servidor": "social.example", "clave": "TOK"})
        s = lambda i, v: {"visibility": v, "account": {"acct": f"u{i}"}, "url": f"https://social.example/@u{i}/1", "created_at": "2027-01-01",
                          "content": f"<p>Una opinión suficientemente larga {i}</p>"}
        ped = self.grabar({"social.example": {"statuses": [s(1, "public"), s(2, "private"), s(3, "direct"), s(4, "unlisted")]}})
        self.assertEqual(len(voces.reunir(TITULO, 0)[0]), 1)
        self.assertTrue(ped[0][0].startswith("https://social.example/api/v2/search"))

    def test_x_tiene_tope_diario(self):
        voces.guardar("x", True, {"clave": "TOK"})
        ped = self.grabar({"api.x.com": {"data": [{"id": "9", "author_id": "1", "text": "Una opinión suficientemente larga sobre esto"}]}})
        for _ in range(voces.X_MAX_DIA + 2):
            _, lugares = voces.reunir(TITULO, 0)
        self.assertEqual(len(ped), voces.X_MAX_DIA)
        self.assertIn("tope", lugares[0]["error"])
        self.assertTrue(all(p[1]["max_results"] == 10 for p in ped))

    def test_un_conector_caido_no_tumba_a_los_demas(self):
        voces.guardar("bluesky", True, {"usuario": "yo", "clave": "k"})
        config.C["voces_conectores"] = ["hn", "bluesky"]
        self.grabar(self._hn() | {"createSession": voces.ErrorConector("rechazó los datos de acceso")})
        ms, lugares = voces.reunir(TITULO, 0)
        self.assertEqual(len(ms), 8)
        self.assertEqual([x.get("error") for x in lugares], [None, "rechazó los datos de acceso"])
        self.grabar({"algolia": {"hits": "raro"}, "createSession": {}, "searchPosts": {"posts": None}})
        self.assertEqual([x["error"] for x in voces.reunir(TITULO, 0)[1]], ["respondió con un formato inesperado"] * 2)


class RedYClaves(Base):
    def test_solo_https_y_direcciones_publicas(self):
        with mock.patch.object(voces, "_abrir", self._sin_red):
            for u in ("http://social.example/x", "https://127.0.0.1/x", "https://192.168.1.1/x", "file:///etc/passwd"):
                with self.assertRaises(voces.ErrorConector):
                    voces._json(u)

    def test_no_sigue_redirecciones(self):
        self.assertIsNone(voces._SinRedireccion().redirect_request(None, None, 302, "", {}, "https://otro.example"))

    def test_el_error_no_revela_la_clave(self):
        e = urllib.error.HTTPError("https://a.example/?t=SECRETO", 401, "SECRETO", {}, None)
        with mock.patch.object(voces, "_abrir", side_effect=e), self.assertRaises(voces.ErrorConector) as c:
            voces._json("https://a.example/")
        self.assertNotIn("SECRETO", str(c.exception))

    def test_claves_guardadas_pero_nunca_devueltas(self):
        voces.guardar("mastodon", True, {"servidor": "https://social.example/algo", "clave": "TOKENLARGO1234"})
        d = json.dumps(voces.estado())
        self.assertNotIn("TOKENLARGO", d)
        self.assertIn("1234", d)
        self.assertNotIn("TOKENLARGO", json.dumps(config.C))
        voces.guardar("mastodon", True, {"servidor": "https://social.example", "clave": ""})      # vacío = conservar
        self.assertEqual(voces._cred("mastodon", "clave"), "TOKENLARGO1234")
        with self.assertRaises(ValueError):                           # otro servidor no hereda el token
            voces.guardar("mastodon", True, {"servidor": "https://otro.example", "clave": ""})
        self.assertEqual(voces._cred("mastodon", "clave"), "")
        voces.guardar("x", True, {"clave": "K"})
        voces.olvidar("x")
        self.assertEqual((voces._cred("x", "clave"), "x" in voces.activos()), ("", False))

    def test_datos_invalidos(self):
        for args in (("nada", True), ("bluesky", True), ("mastodon", False, {"servidor": "http://a.example"}),
                     ("mastodon", False, {"servidor": "https://u:p@a.example"}), ("x", True, {"clave": "a\nb"})):
            with self.assertRaises(ValueError):
                voces.guardar(*args)

    def test_apagados_por_defecto_y_fuera_de_la_api_de_nube(self):
        import nube
        self.assertEqual(config.DEFECTO["voces_conectores"], [])
        self.assertFalse(any({"voces", "comparar"} & g["tipos"] for g in nube.GRUPOS.values()))


class Firma(unittest.TestCase):
    def test_firma(self):
        ld = lambda x: f'<script type="application/ld+json">{json.dumps(x)}</script>'
        for h, esperado in ((ld({"@graph": [{"@type": "NewsArticle", "author": [{"@type": "Person", "name": "Ana Gómez"}]}]}), "Ana Gómez"),
                            (ld({"author": {"@type": "Organization", "name": "Agencia de Noticias"}}), ""),
                            ('<meta content="Luis Paz" name="author">', "Luis Paz"), ('<meta name="author" content="https://x.example/a">', ""),
                            ("<script type='application/ld+json'>{roto</script>", ""), ("", "")):
            self.assertEqual(nt.firma_de(h), esperado, h)


if __name__ == "__main__":
    unittest.main(verbosity=1)

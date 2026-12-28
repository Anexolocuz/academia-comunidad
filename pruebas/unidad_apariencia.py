"""Pruebas de la interfaz: actividad por área en /api/mapa, navegación completa, paletas legibles y fuentes con licencia."""
import json
import math
import os
import re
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
import curriculo as cur  # noqa: E402
from base import ejecutar  # noqa: E402

U, OTRO = "apariencia@prueba", "otra@prueba"


def anotar(usuario, area, tipo, fecha):
    ejecutar("INSERT INTO actividad(usuario,tipo,area,valor,fecha) VALUES(?,?,?,?,?)", (usuario, tipo, area, 1, fecha))


class Actividad(unittest.TestCase):
    def setUp(self):
        ejecutar("DELETE FROM actividad")
        ejecutar("DELETE FROM area_extra")
        hoy = time.localtime()
        self.mediodia = [time.mktime((hoy.tm_year, hoy.tm_mon, hoy.tm_mday - n, 12, 0, 0, 0, 0, -1)) for n in range(20)]

    def dias(self, usuario=U):
        return {a["id"]: a["dias14"] for a in cur.mapa(usuario)}

    def test_sin_actividad_es_cero_en_todas(self):
        d = self.dias()
        self.assertTrue(d)
        self.assertEqual(set(d.values()), {0})

    def test_cuenta_dias_distintos_y_no_registros(self):
        for area, n in (("fisica", 1), ("matematicas", 4), ("filosofia", 7)):
            for i in range(n):
                for tipo in ("tiempo", "repaso", "leccion"):
                    anotar(U, area, tipo, self.mediodia[i])
        d = self.dias()
        self.assertEqual((d["fisica"], d["matematicas"], d["filosofia"]), (1, 4, 7))

    def test_la_ventana_son_14_dias_con_hoy(self):
        for i in range(20):
            anotar(U, "fisica", "tiempo", self.mediodia[i])
        self.assertEqual(self.dias()["fisica"], 14)

    def test_lo_que_anota_el_sistema_no_es_estudio(self):
        anotar(U, "fisica", "nivel", self.mediodia[0])
        anotar(U, "fisica", "apunte_eval", self.mediodia[1])
        self.assertEqual(self.dias()["fisica"], 0)

    def test_cada_perfil_ve_solo_lo_suyo(self):
        anotar(OTRO, "fisica", "tiempo", self.mediodia[0])
        self.assertEqual(self.dias()["fisica"], 0)
        self.assertEqual(self.dias(OTRO)["fisica"], 1)

    def test_areas_personales(self):
        datos = {"id": "obj9_1", "nombre": "Mía", "modulos": [{"id": "m", "t": "M", "nivel": 1, "pre": [], "temas": ["T|D"]}]}
        ejecutar("INSERT INTO area_extra(id,usuario,datos,creado) VALUES(?,?,?,?)", ("obj9_1", U, json.dumps(datos), time.time()))
        anotar(U, "obj9_1", "tiempo", self.mediodia[0])
        self.assertEqual(self.dias()["obj9_1"], 1)
        self.assertNotIn("obj9_1", self.dias(OTRO))


# ------------------------------------------------------------- color
def rgb(h):
    h = h.lstrip("#")
    h = "".join(c * 2 for c in h) if len(h) == 3 else h
    return [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]


def lineal(c):
    return [v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in c]


def srgb(c):
    return [min(1, max(0, 12.92 * v if v <= 0.0031308 else 1.055 * v ** (1 / 2.4) - 0.055)) for v in c]


def contraste(a, b):
    x, y = sorted((0.2126 * r + 0.7152 * g + 0.0722 * z for r, g, z in (lineal(a), lineal(b))), reverse=True)
    return (x + 0.05) / (y + 0.05)


def oklab(c):
    r, g, b = lineal(c)
    x, y, z = ((p * r + q * g + s * b) ** (1 / 3) for p, q, s in (
        (0.4122214708, 0.5363325363, 0.0514459929), (0.2119034982, 0.6806995451, 0.1073969566), (0.0883024619, 0.2817188376, 0.6299787005)))
    return [0.2104542553 * x + 0.7936177850 * y - 0.0040720468 * z, 1.9779984951 * x - 2.4285922050 * y + 0.4505937099 * z,
            0.0259040371 * x + 0.7827717662 * y - 0.8086757660 * z]


def de_oklab(c):
    m, a, b = c
    x, y, z = ((m + p * a + q * b) ** 3 for p, q in ((0.3963377774, 0.2158037573), (-0.1055613458, -0.0638541728), (-0.0894841775, -1.2914855480)))
    return srgb([max(0, v) for v in (4.0767416621 * x - 3.3077115913 * y + 0.2309699292 * z, -1.2684380046 * x + 2.6097574011 * y - 0.3413193965 * z,
                                     -0.0041960863 * x - 0.7034186147 * y + 1.7076147010 * z)])


def mezcla(a, b, t):
    return [t * x + (1 - t) * y for x, y in zip(a, b)]


def actividad(t):
    """Los cuatro tonos de actividad (de más a menos), con las mismas fórmulas de estilo.css."""
    m, a, b = oklab(rgb(t["acento"]))
    c = math.hypot(a, b)
    c2 = max(c, min(c * 1.4, 0.16))
    vivo = [min(0.8, max(0.5, m)), a * c2 / (c or 1), b * c2 / (c or 1)]
    apagado = mezcla(oklab(rgb(t["suave"])), oklab(rgb(t["panel"])), 0.84)
    return [vivo, mezcla(vivo, apagado, 0.66), mezcla(vivo, apagado, 0.34), apagado]


CLAVES = {"fondo", "panel", "panel2", "texto", "suave", "borde", "acento", "acento-t", "bien", "mal", "medio"}
TEMAS = RAIZ / "web" / "temas"


def paletas():
    return {x["id"]: json.loads((TEMAS / f"{x['id']}.json").read_text(encoding="utf-8")) for x in json.loads((TEMAS / "index.json").read_text(encoding="utf-8"))}


class Paletas(unittest.TestCase):
    def test_indice_y_archivos_coinciden(self):
        indice = json.loads((TEMAS / "index.json").read_text(encoding="utf-8"))
        self.assertEqual({x["id"] for x in indice}, {p.stem for p in TEMAS.glob("*.json")} - {"index"})
        self.assertEqual(len({x["nombre"] for x in indice}), len(indice))
        for x in indice:
            p = paletas()[x["id"]]
            self.assertEqual((p["nombre"], p["descripcion"]), (x["nombre"], x["descripcion"]), x["id"])
            for modo in ("claro", "oscuro"):
                self.assertEqual(set(p[modo]), CLAVES, (x["id"], modo))
                for v in p[modo].values():
                    self.assertRegex(v, r"^#[0-9a-f]{6}$")

    def test_texto_y_botones_se_leen_aa(self):
        malos = []
        for ident, p in paletas().items():
            for modo in ("claro", "oscuro"):
                t = {k: rgb(v) for k, v in p[modo].items()}
                pares = [(k, f, t[k], t[f]) for k in ("texto", "suave", "acento", "bien", "mal", "medio") for f in ("fondo", "panel", "panel2")]
                pares.append(("acento-t", "acento", t["acento-t"], t["acento"]))
                pares += [(k, "su etiqueta", t[k], mezcla(t[k], t["panel"], 0.2)) for k in ("bien", "mal", "medio")]
                malos += [f"{ident} {modo}: {a} sobre {b} {contraste(x, y):.2f}" for a, b, x, y in pares if contraste(x, y) < 4.5]
        self.assertEqual(malos, [])

    def test_la_actividad_se_distingue(self):
        malos = []
        for ident, p in paletas().items():
            for modo in ("claro", "oscuro"):
                g = actividad(p[modo])
                peor = min(contraste(de_oklab(c), rgb(p[modo]["panel"])) for c in g)
                salto = min(math.dist(a, b) for a, b in zip(g, g[1:]))
                if peor < 3 or salto < 0.03:
                    malos.append(f"{ident} {modo}: contraste {peor:.2f}, salto {salto:.3f}")
        self.assertEqual(malos, [])

    def test_la_base_es_la_de_la_hoja_de_estilos(self):
        css = (RAIZ / "web" / "estilo.css").read_text(encoding="utf-8")
        base_ = paletas()["frontera"]
        bloques = {"claro": [re.search(r"\n:root \{(.*?)\n\}", css, re.S)[1]],
                   "oscuro": [re.search(r':not\(\[data-theme="light"\]\) \{(.*?)\}', css, re.S)[1], re.search(r'\n:root\[data-theme="dark"\] \{(.*?)\}', css, re.S)[1]]}
        for modo, bs in bloques.items():
            for b in bs:
                for k, v in base_[modo].items():
                    self.assertEqual(re.search(rf"--{k}: (#\w+);", b)[1], v, (modo, k))


class Interfaz(unittest.TestCase):
    def setUp(self):
        self.js = {p.name: p.read_text(encoding="utf-8") for p in (RAIZ / "web").glob("*.js")}
        self.nav = self.js["nav.js"].split("const ICONOS")[0]

    def test_cada_vista_esta_en_una_seccion(self):
        vistas = {v for t in self.js.values() for v in re.findall(r"^VISTAS\.(\w+) =", t, re.M)}
        self.assertGreaterEqual(len(vistas), 28)
        en_nav = set(re.findall(r'\["(\w+)", "', self.nav)) | {x for g in re.findall(r"dentro: \[(.*?)\]", self.nav) for x in re.findall(r'"(\w+)"', g)}
        self.assertEqual(vistas ^ en_nav, set())

    def test_los_archivos_de_la_portada_existen(self):
        html = (RAIZ / "web" / "index.html").read_text(encoding="utf-8")
        css = (RAIZ / "web" / "estilo.css").read_text(encoding="utf-8")
        for f in re.findall(r'(?:src|href)="([^"#]+)"', html) + re.findall(r"url\((fuentes/[^)]+)\)", css):
            self.assertTrue((RAIZ / "web" / f).exists(), f)

    def test_cada_fuente_trae_su_licencia(self):
        for f in (RAIZ / "web" / "fuentes").glob("*.woff2"):
            lic = f.with_name(f.stem + "-LICENCIA.txt")
            self.assertIn("SIL OPEN FONT LICENSE", lic.read_text(encoding="utf-8").upper(), f.name)

    def test_nada_se_pide_a_internet(self):
        css = (RAIZ / "web" / "estilo.css").read_text(encoding="utf-8")
        self.assertNotRegex(css, r"url\([\"']?https?:|@import")


if __name__ == "__main__":
    r = unittest.main(exit=False, verbosity=1).result
    sys.exit(0 if r.wasSuccessful() else 1)

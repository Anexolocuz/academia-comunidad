"""Pruebas unitarias para el control de calidad configurable (`app/calidad.py`)."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

_TMP = tempfile.mkdtemp(prefix="academia-calidad-")
os.environ["ACADEMIA_DATOS"] = _TMP

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "app"))

import base  # noqa: E402
base.iniciar()
import calidad  # noqa: E402
import config  # noqa: E402
import ia  # noqa: E402
import servidor  # noqa: E402

calidad.iniciar()
U1 = "ana@prueba"
U2 = "beto@prueba"


def _leccion_limpia():
    return {
        "tema": "sistemas.programacion.0",
        "contenido": "## 🎯 Objetivos\n1. Entender la suma: 2 + 2 = 4.\n\n## Parte 1 · Bases\nTexto claro con cita [1].",
        "fuentes": json.dumps([{"titulo": "Fuente oficial", "url": "https://docs.python.org/3/"}]),
        "ejercicios": json.dumps({
            "quiz": [{
                "tipo": "opcion",
                "pregunta": "¿Qué devuelve 2 + 2 en Python?",
                "opciones": ["Devuelve 3", "Devuelve 4", "Devuelve 5", "Devuelve 6"],
                "correcta": 1,
                "explicacion": "La suma de 2 y 2 es 4.",
            }],
            "tarjetas": [{"frente": "2+2", "reverso": "4"}],
        }),
    }


class CalidadReglasTest(unittest.TestCase):
    def setUp(self):
        base.ejecutar("DELETE FROM calidad_hallazgo")
        base.ejecutar("DELETE FROM leccion")
        base.ejecutar("DELETE FROM auditoria_pregunta")

    def test_pista_larga(self):
        lec = _leccion_limpia()
        ej = json.loads(lec["ejercicios"])
        ej["quiz"][0]["opciones"][1] = "Devuelve exactamente el entero cuatro porque la suma aritmética básica da 4."
        lec["ejercicios"] = json.dumps(ej)
        hs = calidad.reglas(lec)
        self.assertTrue(any(h["tipo"] == "pista_larga" and h["pregunta"] == 0 for h in hs))

    def test_sin_fuentes(self):
        lec = _leccion_limpia()
        lec["fuentes"] = "[]"
        hs = calidad.reglas(lec)
        self.assertTrue(any(h["tipo"] == "sin_fuentes" for h in hs))

    def test_fuga_prompt(self):
        lec = _leccion_limpia()
        lec["contenido"] += "\nNo se incluyeron papers como se pide en el prompt."
        hs = calidad.reglas(lec)
        self.assertTrue(any(h["tipo"] == "fuga_prompt" and h["gravedad"] == "alta" for h in hs))
        lec_ciber = _leccion_limpia()
        lec_ciber["contenido"] += "\nUn ataque intenta sobreescribir las instrucciones del sistema en el prompt del agente."
        hs_c = calidad.reglas(lec_ciber)
        self.assertFalse(any(h["tipo"] == "fuga_prompt" for h in hs_c))

    def test_esquema_roto(self):
        lec1 = _leccion_limpia()
        ej1 = json.loads(lec1["ejercicios"])
        ej1["quiz"][0]["opciones"] = ["A", "B", "C"]
        lec1["ejercicios"] = json.dumps(ej1)
        self.assertTrue(any(h["tipo"] == "esquema_roto" for h in calidad.reglas(lec1)))

        lec2 = _leccion_limpia()
        ej2 = json.loads(lec2["ejercicios"])
        ej2["quiz"][0]["correcta"] = 5
        lec2["ejercicios"] = json.dumps(ej2)
        self.assertTrue(any(h["tipo"] == "esquema_roto" for h in calidad.reglas(lec2)))

        lec3 = _leccion_limpia()
        lec3["ejercicios"] = "{no json"
        self.assertTrue(any(h["tipo"] == "esquema_roto" for h in calidad.reglas(lec3)))

    def test_leccion_limpia(self):
        self.assertEqual(calidad.reglas(_leccion_limpia()), [])

    def test_guardar_reemplaza(self):
        calidad.guardar(U1, "t1", [
            {"tipo": "sin_fuentes", "gravedad": "media", "detalle": "d1", "pregunta": None},
            {"tipo": "fuga_prompt", "gravedad": "alta", "detalle": "d2", "pregunta": None},
        ], "qa-reglas")
        calidad.guardar(U1, "t1", [
            {"tipo": "sin_fuentes", "gravedad": "media", "detalle": "d3", "pregunta": None},
        ], "qa-reglas")
        hs = calidad.hallazgos(U1, "t1")
        self.assertEqual(len(hs), 1)
        self.assertEqual(hs[0]["detalle"], "d3")

    def test_aislamiento(self):
        calidad.guardar(U1, "t1", [{"tipo": "sin_fuentes", "gravedad": "media", "detalle": "d1", "pregunta": None}], "qa-reglas")
        self.assertEqual(calidad.hallazgos(U2, "t1"), [])

    def test_cuenta_bien(self):
        self.assertEqual(calidad.recalcular("La división da 90.472.516 / 1.037 = 87.244 habitantes."), [])

    def test_cuenta_mal(self):
        hs = calidad.recalcular("Entonces 12 × 7 = 94 unidades.")
        self.assertEqual(len(hs), 1)
        self.assertEqual(hs[0]["tipo"], "cuenta_mal")
        self.assertIn("84", hs[0]["detalle"])

    def test_decimales(self):
        self.assertEqual(calidad.recalcular("Sumamos 3,5 + 1,25 = 4,75 en total."), [])
        self.assertEqual(calidad.recalcular("Retorno $45\\,000 / 300 = 150$, cadena $0{,}10 \\times 3500 + 100 = 350 + 100$."), [])
        self.assertEqual(calidad.recalcular("Burn neto $22.000 - 10.000 = 12.000$ USD."), [])
        self.assertEqual(calidad.recalcular("Efectivo $0.009 \\times 0.10 = 0.0009$ y $10,000 \\times 0.03 = 300$ y $450 / 500 = 90\\%$."), [])
        self.assertEqual(calidad.recalcular("Factor $28.571 \\times 16.8 = 480$, $450/500 = 90\\,\\%$, $300.000/1.500.000 = 20\\ \\%$, $0.0009 \\times 100 = 0.09\\%$, $0x40 = 64$, $12 \\times 200 = 2,400$ y $3\u202f600 / 30 = 120$."), [])

    def test_sin_cuentas(self):
        self.assertEqual(calidad.recalcular("Texto normal sin operaciones matemáticas."), [])

    def test_revisar_reglas_guarda(self):
        lec = _leccion_limpia()
        ej = json.loads(lec["ejercicios"])
        ej["quiz"][0]["opciones"][1] = "Esta respuesta es muchísimo más larga y completa que todas las demás opciones."
        base.ejecutar(
            "INSERT INTO leccion(usuario,tema,contenido,ejercicios,fuentes,modelo,creado,version,completa) "
            "VALUES(?,?,?,?,?,?,1,3,1)",
            (U1, "sistemas.programacion.0", lec["contenido"], json.dumps(ej), lec["fuentes"], "gemma")
        )
        n = calidad.revisar_reglas(U1, "sistemas.programacion.0")
        self.assertEqual(n, 1)
        self.assertEqual(len(calidad.hallazgos(U1, "sistemas.programacion.0")), 1)

    def test_config_defaults(self):
        self.assertIs(config.DEFECTO["qa_reglas"], True)
        self.assertEqual(config.DEFECTO["qa_local"], 0)
        self.assertEqual(config.DEFECTO["qa_externo"], 0)
        self.assertEqual(config.DEFECTO["qa_externo_cmd"], "claude")

    def test_ciego_adivina(self):
        ctx = mock.MagicMock()
        ctx.chat.return_value = {"respuesta": 1}
        qs = [{
            "tipo": "opcion",
            "pregunta": "¿Cuál es la correcta?",
            "opciones": ["Op A", "Opción B mucho más larga y detallada", "Op C", "Op D"],
            "correcta": 1,
        }]
        hs = calidad.examinador_ciego(ctx, "Tema", qs)
        self.assertEqual(len(hs), 1)
        self.assertEqual(hs[0]["tipo"], "adivinable")
        self.assertEqual(hs[0]["pregunta"], 0)

    def test_ciego_no_adivina(self):
        ctx = mock.MagicMock()
        ctx.chat.return_value = {"respuesta": 0}
        qs = [{
            "tipo": "opcion",
            "pregunta": "¿Cuál es la correcta?",
            "opciones": ["Op A", "Opción B mucho más larga y detallada", "Op C", "Op D"],
            "correcta": 1,
        }]
        self.assertEqual(calidad.examinador_ciego(ctx, "Tema", qs), [])

    def test_qa_local_apagado(self):
        prev = config.C.get("qa_local")
        config.C["qa_local"] = 0
        try:
            ia.cola.vaciar(lambda t: t.usuario == U1)
            with mock.patch("servidor.lec.generar_leccion", return_value={"tema": "sistemas.programacion.0"}):
                with mock.patch.dict(config.C, {"verificar_lecciones": False}):
                    ctx = mock.MagicMock()
                    servidor._leccion_y_rapida(ctx, "sistemas.programacion.0", U1, {}, False)
            qas = [t for t in ia.cola.trabajos.values() if t.tipo == "qa" and t.usuario == U1]
            self.assertEqual(qas, [])
        finally:
            config.C["qa_local"] = prev

    def test_externo_ok(self):
        lec = _leccion_limpia()
        base.ejecutar(
            "INSERT INTO leccion(usuario,tema,contenido,ejercicios,fuentes,modelo,creado,version,completa) "
            "VALUES(?,?,?,?,?,?,1,3,1)",
            (U1, "sistemas.programacion.0", lec["contenido"], lec["ejercicios"], lec["fuentes"], "gemma")
        )
        salida = json.dumps({"hallazgos": [{"tipo": "error_hecho", "gravedad": "alta", "detalle": "Dato X", "pregunta": None}]})
        fake_res = mock.MagicMock(returncode=0, stdout=salida, stderr="")
        with mock.patch.object(calidad.subprocess, "run", return_value=fake_res):
            n = calidad.revisar_externo(U1, "sistemas.programacion.0", cmd="claude")
        self.assertEqual(n, 1)
        hs = calidad.hallazgos(U1, "sistemas.programacion.0")
        self.assertEqual(hs[0]["autor"], "qa-claude")

    def test_externo_sin_binario(self):
        lec = _leccion_limpia()
        base.ejecutar(
            "INSERT INTO leccion(usuario,tema,contenido,ejercicios,fuentes,modelo,creado,version,completa) "
            "VALUES(?,?,?,?,?,?,1,3,1)",
            (U1, "sistemas.programacion.0", lec["contenido"], lec["ejercicios"], lec["fuentes"], "gemma")
        )
        with mock.patch.object(calidad.subprocess, "run", side_effect=FileNotFoundError("no binary")):
            n = calidad.revisar_externo(U1, "sistemas.programacion.0", cmd="claude")
        self.assertEqual(n, 0)
        hs = calidad.hallazgos(U1, "sistemas.programacion.0")
        self.assertEqual(hs[0]["tipo"], "qa_no_disponible")

    def test_externo_basura(self):
        lec = _leccion_limpia()
        base.ejecutar(
            "INSERT INTO leccion(usuario,tema,contenido,ejercicios,fuentes,modelo,creado,version,completa) "
            "VALUES(?,?,?,?,?,?,1,3,1)",
            (U1, "sistemas.programacion.0", lec["contenido"], lec["ejercicios"], lec["fuentes"], "gemma")
        )
        fake_res = mock.MagicMock(returncode=0, stdout="no es json", stderr="")
        with mock.patch.object(calidad.subprocess, "run", return_value=fake_res):
            n = calidad.revisar_externo(U1, "sistemas.programacion.0", cmd="claude")
        self.assertEqual(n, 0)
        hs = calidad.hallazgos(U1, "sistemas.programacion.0")
        self.assertEqual(hs[0]["tipo"], "qa_no_disponible")

    def test_externo_apagado(self):
        with mock.patch.dict(config.C, {"qa_externo": 0}):
            with mock.patch.object(calidad.subprocess, "run") as mock_run:
                calidad.encolar_externo(U1, "sistemas.programacion.0")
            mock_run.assert_not_called()

    def test_toda_via_de_generar_una_leccion_pasa_por_las_reglas(self):
        """Abrirla, rehacerla, actualizarla, «reescribir a fondo» y el módulo a máxima profundidad: antes solo la del plan."""
        tid, trabajos = "sistemas.programacion.0", []

        def falsa(ctx, tema, usuario, *a, **k):
            base.ejecutar("INSERT OR REPLACE INTO leccion(usuario,tema,contenido,ejercicios,fuentes,modelo,creado,version,completa) "
                          "VALUES(?,?,'## Parte 1','{}','[]','gemma',1,1,1)", (usuario, tema))
            return {"tema": tema}
        vias = {
            "abrir": lambda: servidor.r_leccion(U1, {}, {"tema": tid}, None),
            "forzar": lambda: servidor.r_leccion(U1, {}, {"tema": tid, "forzar": True}, None),
            "comparar": lambda: servidor.r_leccion(U1, {}, {"tema": tid, "comparar": True}, None),
            "profundizar": lambda: servidor.profundizar_lecciones(U1),
            "modulo": lambda: servidor.r_modulo_preparar(U1, {}, {"ref": "sistemas.programacion", "maxima": True}, None),
        }
        falsa(None, tid, U1)
        servidor.cur.cargar()
        with mock.patch.object(servidor.lec, "generar_leccion", falsa), mock.patch.object(servidor.lec, "actualizar_leccion", falsa), \
                mock.patch.object(servidor.ia, "nuevo", lambda tipo, fn, *a: (trabajos.append((tipo, fn, a)), mock.MagicMock())[1]):
            for via, pedir in vias.items():
                for activa, espera in ((True, True), (False, False)):
                    trabajos.clear()
                    base.ejecutar("DELETE FROM calidad_hallazgo")
                    with mock.patch.dict(config.C, {"qa_reglas": activa}):
                        pedir()
                        fn = next(f for t, f, a in trabajos if t == "leccion" and a[-1] == tid)
                        self.assertEqual(fn(None)["tema"], tid)
                    hay = any(h["tipo"] == "sin_fuentes" for h in calidad.hallazgos(U1, tid))
                    self.assertEqual(hay, espera, (via, activa))


if __name__ == "__main__":
    unittest.main(verbosity=2)

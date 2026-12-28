"""Pruebas unitarias de regresión para fallos en actividades, cola de IA, lecciones y respaldo en nube."""
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

_DIR = tempfile.mkdtemp(prefix="academia-act-")
os.environ["ACADEMIA_DATOS"] = _DIR

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "app"))

import base  # noqa: E402
base.iniciar()
import config  # noqa: E402
import ia  # noqa: E402
import lecciones as lec  # noqa: E402
import nube  # noqa: E402
import salud  # noqa: E402
import secretos  # noqa: E402
import servidor  # noqa: E402

U = "act@prueba.local"


class _FakeResp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class ActividadesYColaTest(unittest.TestCase):
    def setUp(self):
        for t in ("leccion", "avance", "actividad", "tarjeta"):
            base.ejecutar(f"DELETE FROM {t} WHERE usuario=?", (U,))
        base.ejecutar("INSERT OR REPLACE INTO perfil(usuario,datos,creado,actualizado) VALUES(?,?,1,1)",
                      (U, json.dumps({"nombre": "Prueba", "pesos": {"sistemas": 3}})))

    def test_hermes_stream_con_error_no_se_disfraza_de_json_invalido(self):
        sse = (
            b'data: {"choices":[{"delta":{"content":""},"finish_reason":"error"}],'
            b'"failed":true,"error":"HTTP 500: upstream command exited prematurely"}\n\n'
            b'data: [DONE]\n\n'
        )
        t = ia.Trabajo("leccion", lambda ctx: None, 0, U, "sistemas.web.0")
        ctx = ia.Contexto(t)
        llamadas = {"chat": 0}

        def fake_open(req, timeout=0):
            url = req.full_url if hasattr(req, "full_url") else str(req)
            if "/chat/completions" in url:
                llamadas["chat"] += 1
                return _FakeResp(sse)
            if "/running" in url:
                return _FakeResp(b'{"running":[]}')
            return _FakeResp(b"")

        with mock.patch.dict(config.C, {"motor": "hermes", "hermes_url": "http://127.0.0.1:8643/p/academia",
                                        "nube_activa": False}):
            with mock.patch.object(ia.urllib.request, "urlopen", side_effect=fake_open):
                with self.assertRaises(RuntimeError) as ex:
                    ctx.chat([{"role": "user", "content": "hola"}], esquema={"type": "object"})
        self.assertIn("500", str(ex.exception))
        # No debe reintentar como si fuera JSON malformado cuando el servidor devolvió error
        self.assertEqual(llamadas["chat"], 1)

    def test_stream_vacio_sin_error_explicito_lanza_error_claro(self):
        sse = b'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n'
        t = ia.Trabajo("tutor", lambda ctx: None, 0, U, "general")
        ctx = ia.Contexto(t)
        with mock.patch.dict(config.C, {"motor": "local", "ia_url": "http://127.0.0.1:11434",
                                        "nube_activa": False}):
            with mock.patch.object(ia.urllib.request, "urlopen", return_value=_FakeResp(sse)):
                with self.assertRaises(RuntimeError):
                    ctx.chat([{"role": "user", "content": "hola"}])

    def test_maxima_completa_sin_ejercicios_genera_ejercicios(self):
        tid = "sistemas.programacion.0"
        base.ejecutar(
            "INSERT INTO leccion(usuario,tema,contenido,ejercicios,fuentes,modelo,creado,version,completa,plan) "
            "VALUES(?,?,?,NULL,'[]','gemma',1,3,1,NULL)",
            (U, tid, "## 🎯 Objetivos\n1. Aprender.\n\n## Parte 1 · Intro\nContenido completo.")
        )
        ej_fake = {
            "quiz": [{"tipo": "opcion", "pregunta": "¿Qué es X?", "opciones": ["A", "B", "C", "D"],
                      "correcta": 0, "explicacion": "Porque A."}] * 5,
            "tarjetas": [{"frente": f"F{i}", "reverso": f"R{i}"} for i in range(5)],
        }
        ctx = mock.MagicMock()
        ctx.chat.return_value = ej_fake
        res = lec.generar_leccion(ctx, tid, U, {"nombre": "Prueba"}, forzar=False, maxima=True)
        self.assertTrue(res.get("ya"))
        fila = base.fila("SELECT ejercicios FROM leccion WHERE usuario=? AND tema=?", (U, tid))
        self.assertIsNotNone(fila["ejercicios"])
        self.assertEqual(len(json.loads(fila["ejercicios"])["quiz"]), 5)

    def test_visto_no_falla_con_ejercicios_null_string(self):
        tid = "sistemas.programacion.0"
        base.ejecutar(
            "INSERT INTO leccion(usuario,tema,contenido,ejercicios,fuentes,modelo,creado,version,completa,plan) "
            "VALUES(?,?,?,'null','[]','gemma',1,3,1,NULL)",
            (U, tid, "## 🎯 Objetivos\n1. Aprender.")
        )
        r = servidor.r_visto(U, {}, {"tema": tid}, None)
        self.assertTrue(r["ok"])
        self.assertEqual(r["tarjetas"], 0)

    def test_nube_configurada_considera_proveedor_de_reserva(self):
        prev_cfg = dict(config.C)
        prev_claves = dict(secretos.obtener("claves_ia") or {})
        try:
            config.C.update({"nube_proveedor": "google", "nube_modelo": "gemini-3.8-flash",
                             "nube_proveedor2": "ollama", "nube_modelo2": "gpt-oss:120b"})
            secretos.guardar("claves_ia", "", "google")
            secretos.guardar("claves_ia", "sk-reserva-prueba", "ollama")
            self.assertTrue(nube.configurada())
        finally:
            config.C.clear()
            config.C.update(prev_cfg)
            for k in ("google", "ollama"):
                secretos.guardar("claves_ia", prev_claves.get(k, ""), k)

    def test_salud_reporta_modelo_faltante_o_error_ia(self):
        problemas = salud.evaluar({
            "ahora": 1000.0,
            "inicio_servicio": 100.0,
            "cola": {"en_cola": 5, "corriendo": 0, "fallidos_24h": 0},
            "ia": {"alcanzable": True, "modelo": "gemma", "modelo_disponible": False,
                   "ultimo_error": {"cuando": 990.0, "mensaje": "upstream command exited prematurely"}},
        })
        ids = {p["id"] for p in problemas}
        self.assertTrue("ia_error" in ids or "ia_caida" in ids)

    def test_verificacion_recortar_equilibrado_incluye_profundidad(self):
        import verificacion as vf
        partes = [f"## Parte {i}\n" + ("Texto base. " * 200) + "\n### Matices\nDato crítico fin " + str(i) for i in range(1, 7)]
        partes.append("## Horizonte\nFrontera final verificable.")
        res = vf._recortar_equilibrado("\n\n".join(partes), max_chars=9000)
        self.assertLessEqual(len(res), 9000)
        self.assertIn("Horizonte", res)
        self.assertIn("Dato crítico fin 6", res)

    def test_opciones_sesgadas_alineado_a_15_por_ciento(self):
        q = {"tipo": "opcion", "pregunta": "P",
             "opciones": ["X" * 40, "X" * 52, "X" * 40, "X" * 40], "correcta": 1}
        self.assertTrue(lec.opciones_sesgadas(q))


if __name__ == "__main__":
    unittest.main(verbosity=2)

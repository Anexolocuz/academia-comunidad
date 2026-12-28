#!/usr/bin/env python3
"""La cola de la IA no pierde tareas ni se bloquea: conflictos largos, reintentos, recorridos mientras cambia, consultas
lentas al servidor de IA, y una escritura fallida que no deja la base bloqueada. Sin IA, sin red, con datos temporales.
Uso: python3 pruebas/unidad_cola.py"""
import os
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
_TMP = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ.update(ACADEMIA_DATOS=_TMP.name, ACADEMIA_LLAMA="http://127.0.0.1:9", ACADEMIA_SEARX="", ACADEMIA_AIGATE="")
sys.path.insert(0, str(RAIZ / "app"))

import base  # noqa: E402
base.iniciar()
import config  # noqa: E402
config.C.update(trabajos_paralelos=0, trabajos_nube=0)      # los hilos de la cola duermen: aquí se maneja a mano
import ia  # noqa: E402
import salud  # noqa: E402

salud.iniciar_tabla()


def nada(ctx):
    return {"ok": True}


def chocar(ctx):
    raise ia.Conflicto(["otro-modelo"])


class ColaIA(unittest.TestCase):
    def setUp(self):
        self.cola = ia.cola
        self.cola._h.clear()
        self.cola.trabajos.clear()
        self.originales = ia.otros_modelos, ia.pc_ocupado, dict(ia.ganchos)
        ia.otros_modelos, ia.pc_ocupado = lambda **k: [], lambda: False
        ia.ganchos.update(poner=salud.anotar, fin=salud.cerrar)
        base.ejecutar("DELETE FROM cola_diario")

    def tearDown(self):
        ia.otros_modelos, ia.pc_ocupado = self.originales[:2]
        ia.ganchos.update(self.originales[2])
        self.cola._h.clear()
        self.cola.trabajos.clear()

    def _en_conflicto(self):
        t = ia.nuevo("tutor", chocar, 0, "ana", "x")
        self.cola._sacar(self.cola._h[0])
        self.cola._correr(t)
        self.assertEqual(t.estado, "conflicto")
        return t

    def test_un_conflicto_de_mas_de_una_hora_no_se_borra(self):
        t = self._en_conflicto()
        if t.terminado:
            t.terminado -= 7200                                 # pasaron dos horas esperando a la otra app
        self.cola._limpiar()
        self.assertIn(t.id, self.cola.trabajos)
        self.cola._reintentar_conflictos()
        self.assertEqual(t.estado, "cola")
        self.cola._limpiar()
        self.assertIn(t.id, self.cola.trabajos)                 # sigue visible (y cuenta para no duplicarla)
        self.assertEqual([x[2] for x in self.cola._h], [t])

    def test_lo_terminado_si_se_olvida(self):
        t = ia.nuevo("tutor", nada, 0, "ana", "x")
        self.cola._sacar(self.cola._h[0])
        self.cola._correr(t)
        self.assertEqual(t.estado, "listo")
        t.terminado -= 7200
        self.cola._limpiar()
        self.assertNotIn(t.id, self.cola.trabajos)

    def test_reintentar_vuelve_a_anotarse_en_el_diario(self):
        def falla(ctx):
            raise ValueError("a propósito")
        t = ia.nuevo("tutor", falla, 0, "ana", "x")
        self.cola._sacar(self.cola._h[0])
        self.cola._correr(t)
        diario = lambda: [r["id"] for r in base.filas("SELECT id FROM cola_diario")]  # noqa: E731
        self.assertEqual(diario(), [])
        self.assertTrue(self.cola.reintentar(t))
        self.assertEqual(diario(), [t.id])                      # si el servicio se reinicia ahora, se avisa que se perdió

    def test_se_puede_recorrer_mientras_entra_otra(self):
        ia.nuevo("tutor", nada, 0, "ana", "x")
        ia.nuevo("tutor", nada, 0, "ana", "y")
        for n, _t in enumerate(self.cola.trabajos.values()):
            ia.nuevo("tutor", nada, 0, "beto", f"n{n}")         # antes: RuntimeError (un 500 al azar en la web)
        for _k, _t in self.cola.trabajos.items():
            ia.nuevo("tutor", nada, 0, "beto", "otra")

    def test_la_consulta_lenta_al_servidor_de_ia_no_bloquea_la_cola(self):
        t = self._en_conflicto()
        dentro, seguir = threading.Event(), threading.Event()

        def lenta(**k):
            dentro.set()
            seguir.wait(10)
            return []
        ia.otros_modelos = lenta
        config.C["trabajos_paralelos"] = 1                      # despierta un hilo real de la cola
        try:
            self.assertTrue(dentro.wait(15), "la cola no revisó los conflictos")
            libre = self.cola._cv.acquire(timeout=1)            # otro hilo (este) quiere mirar la cola
            if libre:
                self.cola._cv.release()
            self.assertTrue(libre, "la cola queda bloqueada mientras responde la red")
            self.assertTrue(self.cola.vaciar(lambda x: x is t)[0])   # la persona la quita mientras tanto
        finally:
            config.C["trabajos_paralelos"] = 0
            seguir.set()
        time.sleep(0.5)
        self.assertEqual(self.cola._h, [])                      # y no resucita

    def test_decidir_dos_veces_no_la_encola_dos_veces(self):
        t = self._en_conflicto()
        barrera = threading.Barrier(8)

        def pulsar():
            barrera.wait()
            self.cola.decidir(t.id, "interrumpir")
        hs = [threading.Thread(target=pulsar) for _ in range(8)]
        [h.start() for h in hs]
        [h.join() for h in hs]
        self.assertEqual(len(self.cola._h), 1)

    def test_subir_algo_que_ya_corre_no_lo_repite(self):
        t = ia.nuevo("leccion", nada, 1, "ana", "x")
        self.cola._sacar(self.cola._h[0])                       # un hilo la acaba de tomar
        self.cola.subir(t)
        self.assertEqual(self.cola._h, [])


class BaseDeDatos(unittest.TestCase):
    def test_una_escritura_fallida_no_deja_la_base_bloqueada(self):
        base.ejecutar("CREATE TABLE IF NOT EXISTS prueba_unica (a INTEGER PRIMARY KEY)")
        base.ejecutar("INSERT OR IGNORE INTO prueba_unica VALUES(1)")
        with self.assertRaises(sqlite3.IntegrityError):
            base.ejecutar("INSERT INTO prueba_unica VALUES(1)")
        self.assertFalse(base.db().in_transaction)
        otra = sqlite3.connect(base.RUTA_DB, timeout=0.5)
        try:
            otra.execute("INSERT INTO prueba_unica VALUES(2)")   # antes: «database is locked» hasta 30 s
            otra.commit()
        finally:
            otra.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)

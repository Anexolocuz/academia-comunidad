"""IA local (llama-swap) + buscador (SearXNG) con una sola cola de trabajos.

llama-swap atiende un modelo a la vez (--parallel 1) y al cargar uno descarga
el anterior. Por eso todo lo que la Academia le pide a la IA pasa por esta cola:

* prioridad 0 = algo que el usuario está esperando en pantalla;
* prioridad 1 = trabajo de fondo (adelantar lecciones, analizar noticias).

Respeto a las otras apps: si otro modelo está cargado (un agente como Hermes,
Open WebUI...) el trabajo de fondo espera, y uno interactivo pregunta antes de
interrumpir (o usa el modelo ligero). Si el monitor de GPU (aigate_url: JSON con «busy» o «game») dice que estás jugando, el
fondo también espera.
"""
import collections
import heapq
import itertools
import json
import re
import os
import threading
import time
import traceback
import urllib.parse
import urllib.request
import uuid

import config
import nube
import secretos

# La configuración se lee en cada uso: cambiarla en Ajustes aplica sin reiniciar.
def _c(clave):
    return config.C.get(clave) or ""


def LLAMA():
    return _c("ia_url").rstrip("/").removesuffix("/v1")


def COMPATIBLES():
    """Modelos que pueden estar cargados sin conflicto: el nuestro, el ligero y los
    que el servidor deja convivir (config «modelos_compatibles», p. ej. el de Hermes)."""
    return ({_c("modelo"), _c("modelo_ligero")} | set(_c("modelos_compatibles") or [])) - {""}


class _Modelo:  # compatibilidad: ia.MODELO se usa como texto en otros módulos
    def __str__(self):
        return _c("modelo")

    def __format__(self, f):
        return format(str(self), f)


MODELO = _Modelo()


class Conflicto(Exception):
    def __init__(self, otros):
        super().__init__("otro modelo en uso")
        self.otros = otros


def _get_json(url, timeout=5):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return json.loads(r.read())


ultimo_error = None
ultimo_ok = 0.0


def modelo_disponible(modelo=None):
    """True si el modelo configurado aparece en `/v1/models` del servidor local, False si no, None si no responde."""
    m = modelo or _c("modelo")
    if not m or not LLAMA():
        return None
    try:
        datos = _get_json(f"{LLAMA()}/v1/models", 3)
        ids = {x.get("id") for x in (datos.get("data") or []) if isinstance(x, dict)}
        return m in ids if ids else False
    except Exception:
        return None


def modelos_cargados():
    try:
        return [m.get("model") for m in _get_json(f"{LLAMA()}/running").get("running", [])]
    except Exception:
        return []


def pc_ocupado():
    """True si aigate detecta un juego o la GPU muy usada."""
    if not _c("aigate_url"):
        return False
    try:
        st = _get_json(_c("aigate_url"), 3)
        return bool(st.get("busy") or st.get("game"))
    except Exception:
        return False


def modelos_pedidos():
    """Modelos con peticiones en curso o ESPERANDO turno en llama-swap (evento «inflight» de /api/events).
    Sirve para ceder el paso: si Hermes pide su modelo mientras la Academia trabaja, llama-swap espera a que la
    Academia suelte el suyo; sin esto, con 2 tareas mandando peticiones sin parar, Hermes no entraba nunca."""
    try:
        with urllib.request.urlopen(f"{LLAMA()}/api/events", timeout=3) as r:
            for _ in range(300):
                linea = r.readline()
                if not linea:
                    break
                if b'"inflight"' in linea and b"snapshot" in linea:
                    d = json.loads(json.loads(linea[5:])["data"])
                    return {x.get("model") for x in d.get("requests") or []} - {None}
    except Exception:
        pass
    return set()


_libre_desde = {}   # modelo de otra app → desde cuándo lo vemos sin procesar nada


def _modelo_quieto(m, segundos=20):
    """El modelo de otra app lleva `segundos` sin procesar ninguna petición (slots de llama-server vía llama-swap)."""
    try:
        slots = _get_json(f"{LLAMA()}/upstream/{urllib.parse.quote(m)}/slots", 3)
    except Exception:
        return False
    if any(x.get("is_processing") for x in slots):
        _libre_desde.pop(m, None)
        return False
    _libre_desde.setdefault(m, time.time())
    return time.time() - _libre_desde[m] >= segundos


def _memoria_sin_documento():
    """El proxy de Supermemory no está a mitad de un documento (cortarlo dañaría la extracción de recuerdos)."""
    url = _c("supermemory_estado_url")
    if not url:
        return True
    try:
        return not _get_json(url, 3).get("en_curso")
    except Exception:
        return True   # proxy apagado: no hay documento en curso


def otros_modelos(esperando=False, usuario_espera=False):
    """Modelos de otras apps cargados (y, con esperando=True, también los que están pidiendo turno).
    Con usuario_espera (una tarea que la persona pidió y está esperando): los modelos de `modelos_cedibles` no
    cuentan si llevan 20 s sin procesar nada y Supermemory no está a mitad de un documento. Así lo pedido pasa
    antes que la memoria y que una conversación en pausa, sin cortar nunca una respuesta a medias."""
    cargados = modelos_cargados()
    otros = [m for m in cargados if m not in COMPATIBLES()]
    if esperando:
        otros += [m for m in modelos_pedidos() if m not in COMPATIBLES() and m not in otros]
    cedibles = set(_c("modelos_cedibles") or [])
    # solo se cede si el otro modelo ya está cargado (preguntarle a uno descargado lo haría cargar) y nadie lo pide
    if usuario_espera and otros and cedibles and all(m in cedibles and m in cargados for m in otros) \
            and _memoria_sin_documento() and all(_modelo_quieto(m) for m in set(otros)):
        return []
    return otros


def usuario_esperando():
    """¿Hay una tarea pedida por una persona (prioridad 0) en cola, esperando o corriendo? (lo consulta el proxy de
    Supermemory para no empezar documentos nuevos mientras tanto)."""
    return any(t.prioridad == 0 and t.estado in ("cola", "conflicto", "corriendo") for t in cola.trabajos.values())


EVITAR = ("youtube.com", "youtu.be", "tiktok.com", "facebook.com", "instagram.com", "pinterest.", "x.com/",
          "twitter.com", "reddit.com", "quora.com", "brainly.", "scribd.com", "slideshare.net", "linkedin.com")
CONFIABLES = (".edu", ".gov", ".ac.", "wikipedia.org", "wikibooks.org", "openstax.org", "libretexts.org", "khanacademy.org",
              "britannica.com", "nature.com", "science.org", "ieee.org", "mit.edu", "stanford.edu", "nih.gov",
              "nasa.gov", "who.int", "un.org", "imf.org", "worldbank.org", "banrep.gov.co", "investopedia.com",
              "mathworks.com", "arxiv.org", "acm.org", "doaj.org", "hal.science", "scielo.", "redalyc.org",
              "dialnet.unirioja.es", "europepmc.org", "gutenberg.org", "developer.android.com", "kernel.org",
              "unam.mx", "unal.edu.co", ".edu.co", "docs.", "developer.mozilla")


def _confianza(url):
    return 2 if any(c in url for c in CONFIABLES) else 1


_busq = {"lock": threading.Lock(), "ultima": 0.0, "pausa_hasta": 0.0, "cache": {},
         "intervalo": 1.2, "motores_caidos": set()}
INTERVALO_BUSQUEDA = 1.2      # segundos entre consultas a SearXNG (los motores suspenden si se les pide de golpe)
INTERVALO_MAXIMO = 6.0        # tope del frenado automático
CACHE_BUSQUEDA = 6 * 3600     # la misma consulta no se repite en 6 h


def buscar_web(consulta, n=6, idioma="es"):
    """Resultados de SearXNG local: [{titulo, url, texto}], sin redes sociales y con las fuentes académicas/oficiales
    primero. Las consultas van EN FILA, una cada INTERVALO_BUSQUEDA s, con caché de 6 h; si los motores avisan que
    nos suspendieron por exceso de peticiones, se deja de consultar 5 min (2026-10-27: una ráfaga de la búsqueda
    agresiva hizo que Brave, Google y Wikipedia suspendieran el buscador que también usan Hermes y Open WebUI)."""
    if not _c("searx_url"):
        return []
    clave = (consulta.strip().lower(), idioma)
    c = _busq["cache"].get(clave)
    if c and time.time() - c[0] < CACHE_BUSQUEDA:
        return c[1][:n]
    q = urllib.parse.urlencode({"q": consulta, "format": "json", "language": idioma})
    with _busq["lock"]:
        if time.time() < _busq["pausa_hasta"]:
            return []
        espera = _busq["intervalo"] - (time.time() - _busq["ultima"])
        if espera > 0:
            time.sleep(espera)
        try:
            datos = _get_json(f"{_c('searx_url').rstrip('/')}/search?{q}", 20)
        except Exception:
            datos = None
        _busq["ultima"] = time.time()
    if datos is None:
        return []
    caidos = [e for e in datos.get("unresponsive_engines") or []
              if "too many" in str(e).lower() or "suspend" in str(e).lower()]
    nombres_caidos = {str(e[0] if isinstance(e, (list, tuple)) and e else e).strip().lower() for e in caidos}
    with _busq["lock"]:
        nuevos = nombres_caidos - _busq["motores_caidos"]
        if nuevos or (caidos and not datos.get("results")):
            _busq["intervalo"] = min(INTERVALO_MAXIMO, max(_busq["intervalo"], INTERVALO_BUSQUEDA) * 2)
        elif not caidos:
            _busq["intervalo"] = max(INTERVALO_BUSQUEDA, _busq["intervalo"] * 0.9)
        _busq["motores_caidos"] = nombres_caidos
    if caidos and not datos.get("results"):
        with _busq["lock"]:
            _busq["pausa_hasta"] = time.time() + 300
        print(f"búsqueda web en pausa 5 min: {caidos}", flush=True)
        return []
    vistos, out = set(), []
    for r in datos.get("results", []):
        u = r.get("url")
        if not u or u in vistos or any(e in u for e in EVITAR):
            continue
        vistos.add(u)
        out.append({"titulo": (r.get("title") or "")[:200], "url": u,
                    "texto": (r.get("content") or "")[:500]})
    out.sort(key=lambda r: -_confianza(r["url"]))  # orden estable: dentro de cada grupo manda SearXNG
    if out:
        _busq["cache"][clave] = (time.time(), out)
        if len(_busq["cache"]) > 3000:
            for k in sorted(_busq["cache"], key=lambda k: _busq["cache"][k][0])[:1000]:
                _busq["cache"].pop(k, None)
    return out[:n]


# ------------------------------------------------------------------ trabajos
class Trabajo:
    def __init__(self, tipo, fn, prioridad=0, usuario=None, etiqueta=""):
        self.id = uuid.uuid4().hex[:12]
        self.tipo, self.fn, self.prioridad = tipo, fn, prioridad
        self.usuario, self.etiqueta = usuario, etiqueta
        self.estado = "cola"      # cola | corriendo | conflicto | listo | error
        self.texto = ""           # salida parcial (se ve mientras escribe)
        self.fase = ""            # "buscando fuentes", "escribiendo"...
        self.resultado = None
        self.error = None
        self.permiso = None       # None | "interrumpir" | "ligero"
        self.otros = []
        self.creado = time.time()
        self.no_antes = 0
        self.inicio = None        # cuándo empezó a correr (para detectar tareas colgadas)
        self.terminado = None

    def publico(self):
        return {"id": self.id, "tipo": self.tipo, "estado": self.estado, "texto": self.texto,
                "fase": self.fase, "resultado": self.resultado, "error": self.error,
                "otros": self.otros, "etiqueta": self.etiqueta,
                "pos": cola.posicion(self) if self.estado == "cola" else 0}


MAX_PARALELOS = 8


def _entero(clave, defecto, minimo, maximo):
    try:
        v = config.C.get(clave)
        return defecto if v is None or v == "" else max(minimo, min(maximo, int(v)))
    except (TypeError, ValueError):
        return defecto


def colas_separadas():
    """Dos colas en este equipo (2026-12-24): una prefiere las tareas rápidas y la otra las largas."""
    return bool(config.C.get("colas_separadas"))


def tamano_colas():
    """(rápida, larga): cuántas tareas a la vez hace cada cola. La suma nunca pasa de MAX_PARALELOS."""
    r = _entero("cola_rapida", 1, 0, MAX_PARALELOS)
    return r, min(_entero("cola_larga", 1, 0, MAX_PARALELOS), MAX_PARALELOS - r)


def clase_hilo(n):
    """Los primeros hilos locales son de la cola rápida; los siguientes, de la larga."""
    return "rapida" if n < tamano_colas()[0] else "larga"


def clase(t, dur):
    """«rapida» o «larga» según lo que suele tardar ese tipo de tarea (mediana real, `duraciones()`)."""
    return "rapida" if dur.get(t.tipo, 300) <= _entero("cola_rapida_min", 10, 1, 240) * 60 else "larga"


def _ayudan():
    """¿Una cola sin tareas propias toma de la otra? Si una tiene 0 hilos, siempre: si no, sus tareas nunca se harían."""
    return config.C.get("colas_ayudan") is not False or 0 in tamano_colas()


def paralelos():
    """Cuántas tareas manda la Academia a la vez al servidor de IA (`trabajos_paralelos`, 0 = carril local en pausa).
    Con >0 debe coincidir con los «slots» del servidor (llama-server --parallel N); si no, solo se encolan allá."""
    if colas_separadas():
        return min(MAX_PARALELOS, sum(tamano_colas()))
    try:
        v = config.C.get("trabajos_paralelos")
        return 1 if v is None or v == "" else max(0, min(MAX_PARALELOS, int(v)))
    except (TypeError, ValueError):
        return 1


MAX_NUBE = 10


def fondo_a_la_vez():
    """Cuántas tareas de fondo (prioridad > 0) se hacen a la vez en el equipo (`fondo_a_la_vez`, 1 por defecto;
    0 = sin límite, como antes del 2026-11-18). Con 2 slots y 2 lecciones a la vez cada una iba a media velocidad y
    lo que pedía la persona esperaba detrás; con 1, las lecciones salen una por una y el otro slot queda libre."""
    if colas_separadas():      # cada cola ya dice cuántas hace a la vez
        return 0
    try:
        v = config.C.get("fondo_a_la_vez")
        return 1 if v is None else max(0, int(v))
    except (TypeError, ValueError):
        return 1


def en_nube():
    """Cuántas tareas a la vez puede llevar la API de IA en la nube (`trabajos_nube`; 0 = sin carril propio: las tareas
    elegibles usan la nube dentro de los carriles locales, como antes). Es un carril APARTE de `paralelos()`: la nube no
    gasta tarjeta gráfica, así que trabajan a la vez las dos cosas."""
    try:
        return max(0, min(MAX_NUBE, int(config.C.get("trabajos_nube") or 0)))
    except (TypeError, ValueError):
        return 0


# Ganchos opcionales que enchufa el servidor (diario de la cola, salud.py): se llaman al encolar y al terminar.
ganchos = {"poner": None, "fin": None}


def _gancho(nombre, t):
    f = ganchos.get(nombre)
    if f:
        try:
            f(t)
        except Exception:
            traceback.print_exc()


class _Trabajos(dict):
    """Las tareas por id. Las recorre medio servidor mientras otros hilos agregan y quitan: `values()` e `items()` dan una
    copia, porque recorrer el diccionario vivo lanzaba «dictionary changed size during iteration» (un 500 al azar)."""

    def values(self):
        return list(super().values())

    def items(self):
        return list(super().items())


class Cola:
    def __init__(self):
        self._h, self._cv = [], threading.Condition()
        self._n = itertools.count()
        self._frente = itertools.count(-1, -1)   # números que van ANTES de todos los demás (botón «Primero»)
        self.trabajos = _Trabajos()
        self.actuales = []    # las que corren ahora (hasta `paralelos()` a la vez)
        for i in range(MAX_PARALELOS):   # los hilos de más duermen; así el número se cambia sin reiniciar
            threading.Thread(target=self._bucle, args=(i,), daemon=True, name=f"ia-cola-{i}").start()
        for i in range(MAX_NUBE):        # carril de la nube: hilos propios, también dormidos hasta que se pidan
            threading.Thread(target=self._bucle, args=(i, "nube"), daemon=True, name=f"ia-nube-{i}").start()

    @property
    def actual(self):
        return self.actuales[0] if self.actuales else None

    def poner(self, t):
        with self._cv:
            self.trabajos[t.id] = t
            heapq.heappush(self._h, (t.prioridad, next(self._n), t))
            self._cv.notify()
        _gancho("poner", t)
        return t

    def posicion(self, t):
        with self._cv:
            orden = sorted(self._h)
            for i, (_, _, x) in enumerate(orden):
                if x is t:
                    return i + 1 + len(self.actuales)
        return 0

    def lista(self):
        """Lo que hace y hará la IA, en orden: el actual, la cola (como la va a tomar) y los que esperan
        a que otra app suelte la IA (conflicto)."""
        with self._cv:
            ahora = time.time()
            orden = sorted(self._h, key=lambda x: (x[2].no_antes > ahora, x[0], x[1]))
            out = list(self.actuales)
            out += [x[2] for x in orden]
            out += [t for t in self.trabajos.values() if t.estado == "conflicto" and t not in out]
            return out

    def hay_interactivo(self):
        with self._cv:
            return any(p == 0 for p, _, _ in self._h) or any(t.prioridad == 0 for t in self.actuales)

    def pendientes_fondo(self, tipo=None):
        with self._cv:
            return sum(1 for p, _, t in self._h if p == 1 and (tipo is None or t.tipo == tipo))

    def decidir(self, tid, permiso):
        with self._cv:                  # bajo candado: dos pulsaciones (o la vuelta automática) no la encolan dos veces
            t = self.trabajos.get(tid)
            if t and t.estado == "conflicto":
                t.permiso, t.estado = permiso, "cola"
                heapq.heappush(self._h, (t.prioridad, next(self._n), t))
                self._cv.notify()
        return t

    def reintentar(self, t):
        """Vuelve a poner en la cola un trabajo que falló (botón 🔄 de la Academia). Corre la misma función desde cero."""
        with self._cv:
            if t.estado != "error":
                return False
            t.estado, t.error, t.texto, t.fase, t.resultado = "cola", None, "", "", None
            t.terminado, t.no_antes, t.permiso, t.otros = None, 0, None, []
            t.reintentos = getattr(t, "reintentos", 0) + 1
            t.pedidos = 0
            heapq.heappush(self._h, (t.prioridad, next(self._n), t))
            self._cv.notify()
        _gancho("poner", t)             # al fallar salió del diario: si no vuelve, un reinicio la perdería sin aviso
        return True

    def mover(self, tid, accion):
        """Reordena un trabajo que ESPERA en la cola (no uno que ya corre). `accion`: primero | ultimo | subir | bajar
        (dentro de su grupo: «te espera» o «de fondo») o urgente (pasa a «te espera» al frente, como si lo esperaras tú).
        Lo reordenado vuelve a ser elegible de inmediato. Devuelve True si cambió algo."""
        with self._cv:
            entrada = next((x for x in self._h if x[2].id == tid), None)
            if entrada is None:
                return False
            prioridad, _, t = entrada
            grupo = sorted((x for x in self._h if x[0] == prioridad), key=lambda x: x[1])
            lugar = next(i for i, x in enumerate(grupo) if x[2] is t)
            if accion == "urgente":
                if prioridad == 0:
                    return False
                nuevas = [(0, next(self._frente), t)]
            elif accion == "primero":
                if lugar == 0:
                    return False
                nuevas = [(prioridad, next(self._frente), t)]
            elif accion == "ultimo":
                if lugar == len(grupo) - 1:
                    return False
                nuevas = [(prioridad, next(self._n), t)]
            elif accion in ("subir", "bajar"):
                vecino = lugar - 1 if accion == "subir" else lugar + 1
                if not 0 <= vecino < len(grupo):
                    return False
                otro = grupo[vecino]
                nuevas = [(prioridad, otro[1], t), (prioridad, entrada[1], otro[2])]
                self._h.remove(otro)
            else:
                return False
            self._h.remove(entrada)
            for nueva in nuevas:
                nueva[2].no_antes = 0
                self._h.append(nueva)
            if accion == "urgente":
                t.prioridad = 0
            heapq.heapify(self._h)
            self._cv.notify()
        return True

    def reordenar(self, ids):
        """Reordena los trabajos que ESPERAN según `ids` (el orden deseado), sin cruzar los grupos «te espera» y «de fondo»:
        dentro de cada grupo, los trabajos de la lista se reparten los mismos puestos que ya ocupaban (los que no están
        en la lista, p. ej. los de otra persona, no se mueven). Devuelve True si cambió algo."""
        with self._cv:
            pos = {tid: i for i, tid in enumerate(ids)}
            por_grupo = {}
            for x in self._h:
                if x[2].id in pos:
                    por_grupo.setdefault(x[0], []).append(x)
            cambio, nuevas = False, []
            for prioridad, entradas in por_grupo.items():
                puestos = sorted(x[1] for x in entradas)
                deseado = sorted(entradas, key=lambda x: pos[x[2].id])
                for puesto, x in zip(puestos, deseado):
                    cambio |= puesto != x[1]
                    nuevas.append((prioridad, puesto, x[2]))
                    x[2].no_antes = 0
                for x in entradas:
                    self._h.remove(x)
            if not cambio and not nuevas:
                return False
            self._h.extend(nuevas)
            heapq.heapify(self._h)
            self._cv.notify()
        return cambio

    def vaciar(self, quitar, fallidos=False):
        """Quita de la cola los trabajos que ESPERAN (en la cola o en conflicto) para los que `quitar(t)` es verdadero.
        Nunca toca los que corren ahora (no se pueden cortar sin perder lo hecho). Con `fallidos`, también olvida los
        que fallaron. Devuelve (quitados, fallidos olvidados)."""
        with self._cv:
            ajenos = [x for x in self._h if not quitar(x[2])]
            ids = {x[2].id for x in self._h if quitar(x[2])}
            ids |= {t.id for t in self.trabajos.values() if t.estado == "conflicto" and quitar(t)}
            self._h = ajenos
            heapq.heapify(self._h)
            quitados = [self.trabajos.pop(tid) for tid in ids if tid in self.trabajos]
            malos = [k for k, t in self.trabajos.items() if fallidos and t.estado == "error" and quitar(t)]
            for k in malos:
                del self.trabajos[k]
        for t in quitados:      # también sale del diario de la cola (si no, al reiniciar contaba como «no reconstruible»)
            _gancho("fin", t)
        return len(ids), len(malos)

    def subir(self, t):
        """Pasa un trabajo de fondo a interactivo (el usuario lo está esperando)."""
        with self._cv:
            t.prioridad, t.no_antes = 0, 0
            resto = [x for x in self._h if x[2] is not t]
            if len(resto) == len(self._h):
                return                  # un hilo ya la tomó: volver a ponerla la haría dos veces
            self._h = resto
            heapq.heapify(self._h)
            heapq.heappush(self._h, (0, next(self._n), t))
            self._cv.notify()

    def _elegir(self, listos, carril, n=0, dur=None):
        """Qué tarea toma un hilo. Sin carril de nube (`trabajos_nube` = 0) se conserva el comportamiento de siempre.
        Con él: el carril de la nube toma solo lo que la API puede hacer (y solo si responde); el local toma primero
        lo que SOLO puede hacer en el equipo y, de lo elegible para la nube, únicamente cuando el carril de la nube
        está lleno o la API no está disponible (así lo que falte pasa a lo local).
        En el equipo, como mucho `fondo_a_la_vez()` tareas de fondo a la vez: los demás slots quedan para lo que una
        persona espera en pantalla (prioridad 0). Así cada lección termina antes y la Academia sigue respondiendo.
        Con `colas_separadas`, el hilo `n` es de la cola rápida o de la larga: toma primero lo que alguien espera, luego
        lo de su clase (en el orden de la cola) y, si no hay y `colas_ayudan`, lo de la otra."""
        clave = None
        if carril != "nube" and colas_separadas():
            mia, dur = clase_hilo(n), dur or DUR_DEFECTO
            if not _ayudan():
                listos = [x for x in listos if x[0] == 0 or clase(x[2], dur) == mia]

            def clave(x):
                return (x[0] != 0, clase(x[2], dur) != mia, x[:2])
        if carril != "nube" and fondo_a_la_vez():
            fondo = sum(1 for t in self.actuales
                        if getattr(t, "prioridad", 1) > 0 and getattr(t, "carril", "") != "nube")
            if fondo >= fondo_a_la_vez():
                listos = [x for x in listos if x[0] == 0]
        if not en_nube():
            return min(listos, key=clave) if listos else None
        nube_llena = sum(1 for t in self.actuales if getattr(t, "carril", "") == "nube") >= en_nube()
        sana = nube.sana()
        memo = {}

        def elegible(x):
            k = (x[2].tipo, x[2].usuario, x[2].etiqueta.split(":")[0] if x[2].etiqueta else "")
            if k not in memo:
                memo[k] = sana and nube.aplicable(x[2].tipo, x[2].usuario, x[2].etiqueta)[0] is not None
            return memo[k]
        orden = sorted(listos, key=clave)
        if carril == "nube":
            return next((x for x in orden if elegible(x)), None)
        solo_local = next((x for x in orden if not elegible(x)), None)
        if solo_local:
            return solo_local
        return orden[0] if orden and (nube_llena or not sana) else None

    def _bucle(self, n=0, carril="local"):
        ultimo_chequeo = 0
        while True:
            if n >= (en_nube() if carril == "nube" else paralelos()):   # hilo de sobra con la configuración actual
                time.sleep(5)
                continue
            if time.time() - ultimo_chequeo > 20:
                ultimo_chequeo = time.time()
                self._reintentar_conflictos()       # consulta la red: sin el candado tomado
            dur = duraciones() if carril != "nube" and colas_separadas() else None   # consulta la base: sin el candado
            with self._cv:
                ahora = time.time()
                listos = [x for x in self._h if x[2].no_antes <= ahora]
                if not listos:
                    self._cv.wait(5)
                    continue
                item = self._elegir(listos, carril, n, dur)
                if item is None:
                    self._cv.wait(5)
                    continue
                t = self._sacar(item)
                t.carril = carril if en_nube() else ""
                t.hilo = n if carril != "nube" else None
                self.actuales.append(t)
            try:
                self._correr(t)
            finally:
                with self._cv:
                    self.actuales.remove(t)
                    self._limpiar()

    def _sacar(self, item):
        """Quita de la cola la tarea elegida y recuerda su puesto: si tiene que esperar a la GPU vuelve a ESE puesto, no
        al final (antes las lecciones rotaban 1 2 3 → 2 3 1 → 3 1 2 cada vez que Hermes usaba la tarjeta)."""
        self._h.remove(item)
        heapq.heapify(self._h)
        item[2]._seq = item[1]
        return item[2]

    def _puesto(self, t):
        return t._seq if getattr(t, "_seq", None) is not None else next(self._n)

    def _reintentar_conflictos(self):
        # Una tarea en «conflicto» = esperando en la cola a que otra app suelte la IA; vuelve sola en cuanto quede libre
        with self._cv:
            esperando = [t for t in self.trabajos.values() if t.estado == "conflicto"]
        if not esperando:
            return
        libre = not otros_modelos()
        cede = libre or (any(t.prioridad == 0 for t in esperando) and not otros_modelos(usuario_espera=True))
        with self._cv:
            for t in esperando:
                if t.estado != "conflicto" or t.id not in self.trabajos:
                    continue            # mientras se consultaba, otro hilo la devolvió o la persona la quitó
                if libre or (cede and t.prioridad == 0):
                    t.estado = "cola"
                    heapq.heappush(self._h, (t.prioridad, self._puesto(t), t))

    def _correr(self, t):
        # Una tarea que irá a la API (nube.py) no usa la tarjeta gráfica: no espera a que Hermes u otro modelo se descargue
        # ni a que se termine un juego. Si la API falla a media tarea, Contexto._modelo pausa entonces (no pierde lo hecho).
        por_nube = (t.prioridad > 0 and getattr(t, "carril", "") != "local"
                    and nube.aplicable(t.tipo, t.usuario, t.etiqueta)[0] is not None)
        ocupado = t.prioridad > 0 and not por_nube and pc_ocupado()
        if t.prioridad > 0 and not por_nube and (ocupado or otros_modelos(esperando=True)):
            # fondo: con el PC ocupado (juego…) reintentar en 10 min; si solo es otra app de IA (Hermes), en 1 min,
            # para que la Academia retome apenas Hermes suelte la tarjeta
            t.no_antes = time.time() + (600 if ocupado else 60)
            with self._cv:
                heapq.heappush(self._h, (t.prioridad, self._puesto(t), t))
            return
        t.estado = "corriendo"
        t.inicio = time.time()
        try:
            t.resultado = t.fn(Contexto(t))
            t.estado = "listo"
        except Conflicto as c:
            t.estado, t.otros = "conflicto", c.otros
        except Exception as e:
            traceback.print_exc()
            t.estado, t.error = "error", f"{type(e).__name__}: {e}"
        if t.estado in ("listo", "error"):      # en «conflicto» sigue pendiente: con hora de fin, _limpiar la borraba
            t.terminado = time.time()
            _gancho("fin", t)
        if t.estado in ("listo", "error") and t.usuario:
            guardar_resultado(t)

    def _limpiar(self):
        # los terminados bien se olvidan a la hora; los fallidos se guardan 24 h para poder reintentarlos
        ahora = time.time()
        for k in [k for k, t in self.trabajos.items()
                  if t.estado in ("listo", "error") and t.terminado and t.terminado < ahora - (86400 if t.estado == "error" else 3600)]:
            del self.trabajos[k]


# Duración típica por tipo de tarea cuando aún no hay historial (segundos). La lección a fondo es lo más largo.
DUR_DEFECTO = {"leccion": 45 * 60, "noticias": 20 * 60, "sintesis": 8 * 60, "ruta": 8 * 60, "mercado": 8 * 60,
               "frontera": 15 * 60, "pronostico": 3 * 60, "relaciones": 3 * 60, "prueba": 4 * 60, "tutor": 60,
               "corregir": 60, "verificar": 6 * 60, "chequeo": 5 * 60, "rapida": 6 * 60, "a_fondo": 6 * 60}
_dur_cache = {"t": 0, "v": {}}


def duraciones():
    """Mediana de lo que tardaron de verdad las tareas de cada tipo en los últimos 7 días (`trabajo_hecho.inicio`);
    los tipos sin historial usan DUR_DEFECTO. Se recalcula cada 5 minutos."""
    if time.time() - _dur_cache["t"] < 300:
        return _dur_cache["v"]
    from base import filas
    v, por_tipo = dict(DUR_DEFECTO), {}
    try:
        for r in filas("""SELECT tipo, terminado - inicio d FROM trabajo_hecho WHERE estado='listo' AND inicio IS NOT NULL
                          AND terminado - inicio > 3 AND terminado > ?""", (time.time() - 7 * 86400,)):
            por_tipo.setdefault(r["tipo"], []).append(r["d"])
    except Exception:
        traceback.print_exc()
    for tipo, ds in por_tipo.items():
        if len(ds) >= 2:
            ds.sort()
            v[tipo] = ds[len(ds) // 2]
    _dur_cache.update(t=time.time(), v=v)
    return v


_RE_PARTE = re.compile(r"parte (\d+)\s*/\s*(\d+)", re.I)


def _restante(t, d, ahora):
    """Lo que le falta a una tarea que ya corre. En una lección, por la parte en que va y SU ritmo real."""
    trans = max(0.0, ahora - (t.inicio or ahora))
    m = _RE_PARTE.search(t.fase or "")
    if m and int(m.group(2)) > 0:
        frac = min(0.95, (int(m.group(1)) - 0.5) / int(m.group(2)))
        if trans > 60:
            return max(30.0, trans * (1 - frac) / frac)
        return max(30.0, d * (1 - frac))
    return max(d - trans, 0.1 * d, 30.0)


def _estimar_colas(lista, dur, ahora, n):
    """Como `estimar`, con las dos colas: cada hilo que se libera toma lo que elegiría `Cola._elegir`."""
    libre, out, sin_hilo = {}, {}, []
    for t in (t for t in lista if t.estado == "corriendo"):
        fin = _restante(t, dur.get(t.tipo, 300), ahora)
        out[t.id] = (0, round(fin))
        h = getattr(t, "hilo", None)
        if h is not None and h < n and h not in libre:
            libre[h] = fin
        else:
            sin_hilo.append(fin)
    for fin in sin_hilo:
        h = next((i for i in range(n) if i not in libre), None)
        if h is not None:
            libre[h] = fin
    pendientes = {(p, c): collections.deque() for p in (True, False) for c in ("rapida", "larga")}
    for t in lista:
        if t.estado in ("cola", "conflicto"):
            pendientes[t.prioridad == 0, clase(t, dur)].append(t)
    hilos, ayudan = [(libre.get(i, 0.0), i) for i in range(n)], _ayudan()
    heapq.heapify(hilos)
    while hilos:
        cuando, i = heapq.heappop(hilos)
        mia = clase_hilo(i)
        otra = "larga" if mia == "rapida" else "rapida"
        orden = [(True, mia), (True, otra), (False, mia)] + ([(False, otra)] if ayudan else [])
        t = next((pendientes[k].popleft() for k in orden if pendientes[k]), None)
        if t is None:
            continue                    # ese hilo ya no tiene nada más que hacer
        empieza = max(cuando, (t.no_antes or 0) - ahora)
        fin = empieza + dur.get(t.tipo, 300)
        out[t.id] = (round(empieza), round(fin))
        heapq.heappush(hilos, (fin, i))
    return out


def estimar(lista, dur=None, ahora=None):
    """{id: (empieza_en, termina_en)} en segundos desde ahora, simulando los carriles del equipo: `paralelos()` slots,
    de los que como mucho `fondo_a_la_vez()` hacen trabajo de fondo; lo que una persona espera usa los demás (o todos
    si el fondo no tiene límite). Con `paralelos()` en 0 devuelve `{}` (cola local en pausa)."""
    dur, ahora = dur or duraciones(), ahora or time.time()
    n = paralelos()
    if n <= 0:
        return {}
    if colas_separadas():
        return _estimar_colas(lista, dur, ahora, n)
    cap = min(n, fondo_a_la_vez() or n)
    carriles = [0.0] * n
    fondo = list(range(cap))
    frente = list(range(cap, n)) or list(range(n))
    out = {}

    def poner(t, inicio_min, d):
        grupo = fondo if t.prioridad > 0 else frente
        k = min(grupo, key=lambda i: carriles[i])
        empieza = max(carriles[k], inicio_min)
        carriles[k] = empieza + d
        out[t.id] = (round(empieza), round(empieza + d))
    for t in lista:
        if t.estado == "corriendo":
            poner(t, 0.0, _restante(t, dur.get(t.tipo, 300), ahora))
    for t in lista:
        if t.estado in ("cola", "conflicto"):
            poner(t, max(0.0, (t.no_antes or 0) - ahora), dur.get(t.tipo, 300))
    return out


def guardar_resultado(t):
    """El resultado de cada tarea queda en la base 7 días: si cierras la ventana, cambias de equipo o el servidor se
    reinicia, `GET /api/trabajo?id=` lo sigue devolviendo (no hay que volver a esperar)."""
    from base import ejecutar
    try:
        dato = json.dumps(t.resultado, ensure_ascii=False, default=str)
        if len(dato) > 3_000_000:
            dato = "null"
        ejecutar("""INSERT OR REPLACE INTO trabajo_hecho(id,usuario,tipo,etiqueta,estado,resultado,error,terminado,inicio)
                    VALUES(?,?,?,?,?,?,?,?,?)""", (t.id, t.usuario, t.tipo, t.etiqueta, t.estado, dato, t.error, t.terminado,
                                                  t.inicio))
        ejecutar("DELETE FROM trabajo_hecho WHERE terminado<?", (time.time() - 7 * 86400,))
    except Exception:
        traceback.print_exc()


def resultado_guardado(tid, usuario):
    from base import fila
    r = fila("SELECT * FROM trabajo_hecho WHERE id=? AND usuario=?", (tid, usuario))
    if not r:
        return None
    return {"id": r["id"], "tipo": r["tipo"], "estado": r["estado"], "etiqueta": r["etiqueta"], "texto": "", "fase": "",
            "resultado": json.loads(r["resultado"] or "null"), "error": r["error"], "otros": [], "pos": 0,
            "guardado": True}


class Contexto:
    """Lo que recibe la función de un trabajo para hablar con la IA."""

    def __init__(self, trabajo):
        self.t = trabajo

    def fase(self, texto):
        self.t.fase = texto

    def _modelo(self):
        if self.t.permiso == "ligero" and _c("modelo_ligero"):
            return _c("modelo_ligero")
        cede = self.t.permiso != "interrumpir" or not config.C.get("permitir_interrumpir", True)
        pide = self.t.prioridad == 0
        otros = otros_modelos(esperando=True, usuario_espera=pide)
        if otros and cede:
            if not getattr(self.t, "pedidos", 0):
                raise Conflicto(otros)          # aún no empezó: vuelve a la cola sin perder nada
            # A mitad de una tarea: se pausa AQUÍ (no se pierde lo avanzado) hasta que la otra app termine y su
            # modelo se descargue (ttl de llama-swap). Así Hermes entra apenas lo pides.
            fase = self.t.fase
            while otros:
                self.t.fase = f"⏸ Pausada: {', '.join(otros)} usa la IA; sigue sola al terminar"
                time.sleep(20)
                otros = otros_modelos(esperando=True, usuario_espera=pide)
            self.t.fase = fase
        self.t.pedidos = getattr(self.t, "pedidos", 0) + 1
        return _c("modelo")

    def chat(self, mensajes, max_tokens=1800, temperatura=0.6, esquema=None, mostrar=True, semilla=None, sanear=None):
        """Llama al modelo con streaming. Si `esquema` (JSON Schema) se da,
        la salida queda forzada a ese formato y se devuelve ya parseada; si el
        modelo se enreda (JSON cortado), se reintenta una vez con más margen."""
        limpiar = sanear or (lambda x: x)
        try:
            return _validada(limpiar(self._chat(mensajes, max_tokens, temperatura, esquema, mostrar, semilla)), esquema)
        except ValueError as e:
            if not esquema:
                raise
            self.fase((self.t.fase or "") + " (reintento)")
            extra = [{"role": "user", "content": "Responde de nuevo SOLO con el JSON, compacto en una sola línea, "
                                                 "con textos breves, usando EXACTAMENTE los nombres de campo del esquema."
                                                 + (f" Error anterior: {e}" if str(e) else "")}]
            return _validada(limpiar(self._chat(mensajes + extra, int(max_tokens * 1.5), min(1.0, temperatura + 0.2),
                                                esquema, mostrar, semilla + 1 if semilla else None)), esquema)

    def _chat(self, mensajes, max_tokens, temperatura, esquema, mostrar, semilla=None):
        # API de IA opcional (nube.py): solo si la persona la activó para este tipo de tarea y hay tope; si no
        # aplica o falla, sigue la IA local sin perder nada (y sin esperar a que el PC se desocupe).
        if getattr(self.t, "carril", "") == "local":      # el carril local trabaja con la IA del equipo, a propósito
            ok, res = False, "carril local"
        else:
            ok, res = nube.intentar(self, mensajes, max_tokens, temperatura, esquema, mostrar, semilla)
        if ok:
            return res
        mensajes = nube.sin_marcas(mensajes)
        cuerpo = {"model": self._modelo(), "messages": mensajes, "stream": True,
                  "max_tokens": max_tokens, "temperature": temperatura,
                  "chat_template_kwargs": {"enable_thinking": False}}
        if semilla is not None:
            cuerpo["seed"] = semilla
        if esquema:
            cuerpo["response_format"] = {"type": "json_schema",
                                         "json_schema": {"name": "salida", "schema": esquema}}
        url, cabeceras = f"{LLAMA()}/v1/chat/completions", {"Content-Type": "application/json"}
        if _c("motor") == "hermes":
            # Motor Hermes (opcional): la API de un perfil de Hermes no entiende response_format ni chat_template_kwargs,
            # así que el esquema viaja en el propio mensaje; el perfil ya trabaja sin pensamiento. La cola, los permisos
            # y la cortesía con otras apps (arriba, _modelo) siguen siendo los de la Academia.
            url = f"{_c('hermes_url').rstrip('/')}/v1/chat/completions"
            cabeceras["Authorization"] = f"Bearer {secretos.obtener('hermes')}"
            cuerpo.pop("chat_template_kwargs", None)
            cuerpo.pop("seed", None)
            cuerpo["model"] = "academia"
            if esquema:
                cuerpo.pop("response_format", None)
                cuerpo["messages"] = list(mensajes) + [{"role": "user", "content": (
                    "Responde SOLO con un objeto JSON válido (sin texto antes ni después, sin bloque de código) que "
                    "cumpla este esquema JSON:\n" + json.dumps(esquema, ensure_ascii=False))}]
        req = urllib.request.Request(url, data=json.dumps(cuerpo).encode(), headers=cabeceras)
        salida, error_stream = [], None
        if mostrar:
            self.t.texto = ""
        try:
            with urllib.request.urlopen(req, timeout=1800) as r:
                for linea in r:
                    linea = linea.strip()
                    if not linea.startswith(b"data:"):
                        continue
                    dato = linea[5:].strip()
                    if dato == b"[DONE]":
                        break
                    try:
                        chunk = json.loads(dato)
                    except ValueError:
                        continue
                    if isinstance(chunk, dict) and (chunk.get("error") or chunk.get("failed")):
                        err = chunk.get("error")
                        error_stream = err.get("message") if isinstance(err, dict) else str(err or "error en la respuesta")
                    try:
                        choice = (chunk.get("choices") or [{}])[0]
                        if choice.get("finish_reason") == "error" and not error_stream:
                            error_stream = "el modelo terminó con error"
                        trozo = (choice.get("delta") or {}).get("content") or ""
                    except (AttributeError, IndexError, TypeError):
                        trozo = ""
                    if trozo:
                        salida.append(trozo)
                        if mostrar:
                            self.t.texto += trozo
                        if len(salida) % 40 == 0 and en_bucle("".join(salida[-200:])):
                            raise ValueError("el modelo entró en un bucle de repetición")
        except Exception as e:
            _registrar_error_ia(e)
            raise
        if error_stream:
            err = RuntimeError(f"error del servidor de IA: {str(error_stream)[:240]}")
            _registrar_error_ia(err)
            raise err
        texto = "".join(salida).strip()
        if not texto:
            err = RuntimeError("el servidor de IA devolvió una respuesta vacía")
            _registrar_error_ia(err)
            raise err
        _registrar_ok_ia()
        if esquema:
            return parsear_json(texto)
        return texto


def _registrar_error_ia(e):
    global ultimo_error
    ultimo_error = {"cuando": time.time(), "mensaje": f"{type(e).__name__}: {e}"[:260]}


def _registrar_ok_ia():
    global ultimo_error, ultimo_ok
    ultimo_ok = time.time()
    ultimo_error = None


def en_bucle(texto):
    """True si el final del texto es un mismo trozo repetido (p. ej. '\\text{ }' 50 veces)."""
    cola_ = texto[-320:]
    if len(cola_) < 320:
        return False
    for largo in range(1, 41):
        patron = cola_[-largo:]
        if patron.strip() and cola_.count(patron) * largo >= 290:
            return True
    return False


# Comandos LaTeX que el modelo escribe con UNA barra dentro de cadenas JSON: \t \f \b \r \n se
# interpretarían como tabulación, salto, etc. («\times» → TAB + «imes»). Se duplica la barra antes de parsear.
LATEX = set("""text textbf textit mathrm mathbf mathcal times cdot div pm mp frac dfrac tfrac sqrt sum prod int oint lim
infty partial nabla Delta delta theta Theta alpha beta gamma Gamma epsilon varepsilon zeta eta lambda Lambda mu nu
xi pi Pi rho sigma Sigma tau phi Phi varphi chi psi Psi omega Omega approx neq ne leq le geq ge equiv sim propto
rightarrow leftarrow Rightarrow Leftarrow leftrightarrow to mapsto in notin subset subseteq cup cap forall exists
vec hat bar dot ddot overline underline left right big Big quad qquad circ angle perp parallel degree log ln exp sin
cos tan sec csc cot arcsin arccos arctan sinh cosh tanh max min arg det dim ker over binom choose cdots ldots dots
boxed operatorname begin end matrix pmatrix bmatrix cases align frac mathbb ell hbar Re Im wedge vee neg land lor
oplus otimes star dagger prime emptyset varnothing triangle square""".split())
_RE_LATEX = re.compile(r'(?<!\\)\\([A-Za-z]+)')


def proteger_latex(texto):
    return _RE_LATEX.sub(lambda m: "\\\\" + m.group(1) if m.group(1) in LATEX else m.group(0), texto)


_TIPOS = {"object": dict, "array": list, "string": str, "boolean": bool, "number": (int, float), "integer": int}


def errores_esquema(dato, esquema, ruta="$"):
    """Comprueba lo que usan los esquemas de la Academia (type, required, properties, items, enum, minItems,
    minimum, maximum). Hace falta porque no todos los carriles imponen el esquema: algunos solo lo
    reciben como texto y el modelo puede escribir mal una clave («opplicaciones»). Devuelve la lista de errores."""
    err, t = [], esquema.get("type")
    tipo = _TIPOS.get(t) if isinstance(t, str) else None
    if tipo and (not isinstance(dato, tipo) or (t in ("integer", "number") and isinstance(dato, bool))):
        return [f"{ruta}: se esperaba {t}"]
    if "enum" in esquema and dato not in esquema["enum"]:
        err.append(f"{ruta}: valor fuera de la lista permitida")
    if isinstance(dato, (int, float)) and not isinstance(dato, bool):
        if "minimum" in esquema and dato < esquema["minimum"] or "maximum" in esquema and dato > esquema["maximum"]:
            err.append(f"{ruta}: {dato} fuera de rango")
    if isinstance(dato, dict):
        err += [f"{ruta}.{k}: falta" for k in esquema.get("required", []) if k not in dato]
        for k, sub in (esquema.get("properties") or {}).items():
            if k in dato:
                err += errores_esquema(dato[k], sub, f"{ruta}.{k}")
    if isinstance(dato, list):
        if len(dato) < esquema.get("minItems", 0):      # de más no se rechaza: no rompe nada y evita reintentos
            err.append(f"{ruta}: {len(dato)} elementos (mínimo {esquema['minItems']})")
        if isinstance(esquema.get("items"), dict):
            for i, x in enumerate(dato):
                err += errores_esquema(x, esquema["items"], f"{ruta}[{i}]")
    return err


def _validada(dato, esquema):
    if esquema:
        err = errores_esquema(dato, esquema)
        if err:
            raise ValueError("la salida de la IA no cumple el formato: " + "; ".join(err[:5]))
    return dato


_RE_ESCAPE = re.compile(r'\\(["\\/bfnrt]|u[0-9a-fA-F]{4})|\\')


def _escapes_validos(texto):
    """Duplica toda barra que no inicie un escape JSON válido (\\_, \\{, \\%, \\hbar, \\uparrow…): LaTeX fuera de la
    lista de `proteger_latex` hacía fallar lecciones enteras con «Invalid \\escape» (2026-11-12)."""
    return _RE_ESCAPE.sub(lambda m: m.group(0) if m.group(1) else "\\\\", texto)


def parsear_json(texto):
    texto = proteger_latex(texto)
    for intento in (texto, _escapes_validos(texto)):
        try:
            return json.loads(intento)
        except ValueError:
            a, b = intento.find("{"), intento.rfind("}")
            if a >= 0 and b > a:
                try:
                    return json.loads(intento[a:b + 1])
                except ValueError:
                    pass
    raise ValueError("la IA no devolvió un JSON válido")


cola = Cola()


def nuevo(tipo, fn, prioridad=0, usuario=None, etiqueta=""):
    return cola.poner(Trabajo(tipo, fn, prioridad, usuario, etiqueta))

"""Todo lo que la IA escribe o corrige: lecciones, ejercicios, tarjetas,
corrección de respuestas abiertas, técnica Feynman, prueba de nivel,
apuntes a mano (visión), tutor y planes de objetivos.

Cada función recibe `ctx` (ia.Contexto) y corre dentro de la cola de la IA.
"""
import base64
import json
import re
import time

import curriculo as cur
import ia
from indice import REGLA_OPCIONES
from base import ejecutar, fila, filas, kv_get, kv_set

NIVEL_TXT = cur.NIVELES


def texto_perfil(perfil):
    p = perfil or {}
    partes = [f"Estudiante: {p.get('nombre') or 'el usuario'}."]
    if p.get("situacion"):
        partes.append(f"Situación: {p['situacion']}")
    if p.get("metas"):
        partes.append(f"Metas: {p['metas']}")
    if p.get("estilo"):
        partes.append(f"Prefiere: {p['estilo']}")
    ids = cur.idiomas_de(p)
    nat = cur.nombre_idioma(ids[0])
    extra = [cur.nombre_idioma(c) for c in ids[1:]]
    partes.append(f"Idioma nativo: {nat}." + (f" También sabe leer/estudiar en: {', '.join(extra)}." if extra else ""))
    if p.get("adaptacion"):
        partes.append(f"Lo que muestran sus datos de aprendizaje: {p['adaptacion']}. Adáptate a esto "
                      "(conecta con lo que olvidó si viene al caso, usa el método que le funciona).")
    # Marcas: la API opcional (nube.py) cambia este bloque por una versión sin nombre; la IA local las quita.
    return "[[PERFIL]]" + " ".join(partes) + "[[/PERFIL]]"


SISTEMA_BASE = (
    "Eres el tutor personal de una academia privada que corre en el PC del estudiante. "
    "Tu objetivo: que cada estudiante alcance SUS metas (las de su perfil, si las da) con bases sólidas "
    "en lo que estudia. "
    "Enseñas con rigor y claridad, en español, usando las técnicas con mejor evidencia: "
    "intuición antes que fórmula, ejemplos resueltos, práctica de recuperación, conexiones entre áreas "
    "y aplicaciones reales (en su vida, su trabajo y sus metas). Escribe fórmulas en LaTeX con $...$ o $$...$$. "
    "Si no estás seguro de un dato, dilo; nunca inventes cifras, fechas, citas ni fuentes.")


def _fuentes_para(t, area, idiomas=None):
    """Fuentes de partida de una lección: búsqueda agresiva (verificacion.py) adaptada a los idiomas de la persona,
    con Wikipedia, .edu y .gov, ordenada por fiabilidad y con máximo 2 por dominio."""
    if area.get("grupo") == "Idiomas":
        return []
    import verificacion as vf
    q = f'{t["t"]} {t["d"]}'.strip()
    return vf.buscar_fuentes([q, f'{t["t"]} {area["nombre"]}'], n=6, academicas=False, leer=False, idiomas=idiomas)


def contexto_tema(tid, usuario):
    t = cur.tema(tid, usuario)
    if not t:
        raise ValueError(f"tema desconocido: {tid}")
    area = cur.areas(usuario)[t["area"]]
    m = cur.modulo(t["modulo"], usuario)
    return t, area, m


# --------------------------------------------------------------- lección
VERSION_LECCION = 2   # 1 = lección corta de una pasada; 2 = a fondo, escrita por partes con papers
VERSION_MAXIMA = 3    # 3 = máxima profundidad (botón «🔬 Máxima profundidad» de la lección o del módulo)
# Cuánto se extiende cada tipo de lección a fondo
PROFUNDIDAD = {
    VERSION_LECCION: {"partes": (4, 6), "palabras": "800-1200", "tokens": 3000, "web": 3, "papers": 2,
                      "papers_tema": 4, "cierre": "1000-1600", "ejercicios": "5 ejercicios graduados: 2 básicos, 2 intermedios y 1 reto"},
    VERSION_MAXIMA: {"partes": (6, 8), "palabras": "1300-1900", "tokens": 4600, "web": 4, "papers": 3,
                     "papers_tema": 6, "cierre": "1600-2400", "ejercicios": "8 ejercicios graduados: 3 básicos, 3 intermedios y 2 retos"},
}


def _guardar_anterior(previa):
    if previa and previa["completa"] != 0:
        ejecutar("""INSERT INTO leccion_anterior(tema,contenido,ejercicios,fuentes,version,creado,reemplazada,usuario)
                    VALUES(?,?,?,?,?,?,?,?)""", (previa["tema"], previa["contenido"], previa["ejercicios"],
                                                previa["fuentes"], previa["version"] or 1, previa["creado"], time.time(),
                                                previa["usuario"]))


def generar_leccion(ctx, tid, usuario, perfil, forzar=False, maxima=False):
    previa = fila("SELECT * FROM leccion WHERE usuario=? AND tema=?", (usuario, tid))
    t, area, m = contexto_tema(tid, usuario)
    if previa and previa["completa"] == 0 and (previa["version"] or 1) >= VERSION_MAXIMA:
        maxima = True   # a medias a máxima profundidad: se retoma en esa versión (si no, empezaría de cero)
    if not forzar and previa and previa["completa"] != 0 and (
        not maxima or (previa["version"] or 1) >= VERSION_MAXIMA
    ):
        if previa["ejercicios"] is None:  # quedó a medias (p. ej. se reinició el PC): solo faltan ejercicios
            ctx.fase("Creando ejercicios y tarjetas")
            ej = generar_ejercicios(ctx, t, area, previa["contenido"])
            ejecutar("UPDATE leccion SET ejercicios=? WHERE usuario=? AND tema=?",
                     (json.dumps(ej, ensure_ascii=False), usuario, tid))
        return {"tema": tid, "ya": True}
    _guardar_anterior(previa)
    if area.get("idioma"):
        return _leccion_idioma(ctx, t, area, m, perfil, usuario)
    return _leccion_a_fondo(ctx, t, area, m, perfil, usuario, VERSION_MAXIMA if maxima else VERSION_LECCION)


def _leccion_idioma(ctx, t, area, m, perfil, usuario):
    tid = t["id"]
    vecinos = [x["t"] for x in m["temas_obj"]]
    ids = cur.idiomas_de(perfil)
    nat = cur.nombre_idioma(ids[0])
    audiencia = "para hispanohablante" if ids[0] == "es" else f"para hablante nativo de {nat}"
    puente = [cur.nombre_idioma(c) for c in ids[1:]]
    nota_puente = f" (también domina {', '.join(puente)})" if puente else ""
    guia = (
        f"Lección de {area['nombre']} ({area.get('examen', '')}) {audiencia}{nota_puente}, completa y profunda. Estructura en markdown:\n"
        "## 🎯 Qué vas a poder decir/entender\n## 🗣 Pronunciación y escritura (sonidos difíciles para su idioma nativo, "
        "trazos/romanización, tonos o acento si aplica)\n"
        "## 📘 Gramática explicada a fondo: la regla, POR QUÉ funciona así, tablas (conjugaciones, partículas, casos…), "
        "excepciones, y al menos 8 ejemplos (escritura original, romanización, traducción)\n"
        "## 🧩 Vocabulario clave (tabla: palabra | pronunciación | significado | ejemplo), 15-25 palabras, agrupadas por tema\n"
        "## 💬 Diálogo realista (10-14 líneas) con romanización y traducción, y notas sobre las expresiones que usa\n"
        "## 📖 Lectura (8-12 frases) con su traducción debajo\n## 🔍 Matices: registro formal/informal, cuándo NO usar esto\n"
        "## ⚠️ Errores típicos de hablantes de su idioma nativo\n"
        "## 🏋️ Practica tú (8 ejercicios: traducir, completar, transformar y uno de redactar; soluciones dentro de "
        "<details><summary>Solución</summary>...</details>)\n## 🌏 Nota cultural")
    prompt = (f"Área: {area['nombre']} · Módulo: {m['t']} (nivel {m['nivel']}: {NIVEL_TXT[m['nivel']]})\n"
              f"Tema: **{t['t']}** — {t['d']}\nTemas del módulo, en orden: {', '.join(vecinos)}\n"
              f"{texto_perfil(perfil)}\n\n{guia}\n\nExtensión: 1800-2600 palabras. Ve directo al contenido, sin saludo.")
    ctx.fase("Escribiendo la lección")
    mensajes = [{"role": "system", "content": SISTEMA_BASE}, {"role": "user", "content": prompt}]
    contenido = ctx.chat(mensajes, max_tokens=6000, temperatura=0.5)
    ejecutar("""INSERT INTO leccion(usuario,tema,contenido,ejercicios,fuentes,modelo,creado,version,completa,plan)
                VALUES(?,?,?,NULL,'[]',?,?,?,1,NULL)
                ON CONFLICT(usuario,tema) DO UPDATE SET contenido=excluded.contenido, ejercicios=NULL, fuentes='[]',
                modelo=excluded.modelo, creado=excluded.creado, version=excluded.version, completa=1, plan=NULL""",
             (usuario, tid, contenido, str(ia.MODELO), time.time(), VERSION_LECCION))
    ctx.fase("Creando ejercicios y tarjetas")
    ejercicios = generar_ejercicios(ctx, t, area, contenido, mensajes)
    ejecutar("UPDATE leccion SET ejercicios=? WHERE usuario=? AND tema=?",
             (json.dumps(ejercicios, ensure_ascii=False), usuario, tid))
    return {"tema": tid}


ESQUEMA_PLAN = {"type": "object", "properties": {
    "pregunta_guia": {"type": "string"},
    "prerrequisitos": {"type": "array", "maxItems": 5, "items": {"type": "string"}},
    "objetivos": {"type": "array", "minItems": 4, "maxItems": 7, "items": {"type": "string"}},
    "consulta_cientifica": {"type": "string"},
    "partes": {"type": "array", "minItems": 4, "maxItems": 6, "items": {"type": "object", "properties": {
        "titulo": {"type": "string"},
        "ideas": {"type": "array", "minItems": 3, "maxItems": 7, "items": {"type": "string"}},
        "busqueda": {"type": "string"},
        "busqueda_en": {"type": "string"}},
        "required": ["titulo", "ideas", "busqueda", "busqueda_en"]}}},
    "required": ["pregunta_guia", "prerrequisitos", "objetivos", "consulta_cientifica", "partes"]}


def _fuentes_web(texto, vistas, n, consultas_en=(), idiomas=None):
    import verificacion as vf
    out = []
    for f in vf.buscar_fuentes([texto], consultas_en=consultas_en, n=n + 3, academicas=False, leer=False,
                               idiomas=idiomas):
        if f["url"] not in vistas:
            vistas.add(f["url"])
            out.append(f)
    return out[:n]


def _papers(consulta, vistas, n):
    import ciencia
    out = []
    for p in ciencia.buscar(consulta, n + 2):
        k = p["doi"] or p["url"]
        if k and k not in vistas:
            vistas.add(k)
            out.append(p)
    return out[:n]


def _expandir_citas(texto):
    """Expande citas científicas agrupadas [P1, P2] → [P1] [P2] (sin tocar intervalos matemáticos tipo [1, 2] ni x[1, 2])."""
    def rep(m):
        tokens = re.findall(r"P\d{1,3}", m.group(1))
        return " ".join(f"[{t}]" for t in tokens) if tokens else m.group(0)
    return re.sub(r"(?<![\w\)\]])\[(P\d{1,3}(?:\s*[,;]\s*P\d{1,3})+)\]", rep, str(texto or ""))


def limpiar_citas(texto, n_web, n_papers):
    """Quita las citas [n] o [Pn] que apuntan a una fuente que no existe (la IA a veces cita de más): una cita
    falsa da apariencia de respaldo que no tiene. No toca índices de código o matemáticas (`x[3]`, `a[1]`)."""
    texto = _expandir_citas(texto)

    def web(m):
        v = int(m.group(1))
        return m.group(0) if 1 <= v <= n_web else ""

    def pap(m):
        v = int(m.group(1))
        return m.group(0) if 1 <= v <= n_papers else ""
    texto = re.sub(r"(?<![\w\)\]])\[(\d{1,3})\]", web, texto)
    return re.sub(r"(?<![\w\)\]])\[P(\d{1,3})\]", pap, texto)


def _bloque(fuentes, papers, w0, p0):
    partes = []
    if fuentes:
        partes.append("Fuentes web (cítalas como [n]):\n" + "\n".join(
            f"[{w0 + i}] {f['titulo']} — {f['url']}\n{f['texto']}" for i, f in enumerate(fuentes)))
    if papers:
        import ciencia
        partes.append("Documentos científicos reales de OpenAlex (cítalos como [Pn] SOLO si de verdad tratan esto; "
                      "usa lo que dice su resumen, sin inventar resultados):\n" + ciencia.bloque_prompt(papers, p0))
    return "\n\n".join(partes)


def _hidratar_papers(papers, consulta, n):
    """Al retomar sin ninguna parte escrita, `fuentes` no guarda `resumen`: lo recupera del caché de OpenAlex."""
    if not papers or not consulta or all(p.get("resumen") for p in papers):
        return papers
    import ciencia
    por_clave = {}
    for q in ciencia.buscar(consulta, n + 2):
        for k in (q.get("doi"), q.get("url"), q.get("titulo")):
            if k:
                por_clave[k.lower()] = q
    out = []
    for p in papers:
        hit = next((por_clave[k.lower()] for k in (p.get("url"), p.get("titulo")) if k and k.lower() in por_clave), None)
        out.append({**p, "resumen": hit.get("resumen", ""), "tipo": hit.get("tipo", "")} if hit else p)
    return out


def _retomar_partes(usuario, tid, version):
    """Si quedó una lección a medias de esta misma versión (se reinició el servicio o el PC), devuelve lo necesario para
    seguir desde la siguiente parte: (plan, textos [cabecera, parte 1, …], fuentes web, papers). Antes de 2026-11-18
    cada reinicio volvía a planear y escribir todo, y se perdían las partes ya hechas. Si algo no cuadra, None (de cero)."""
    r = fila("""SELECT contenido, fuentes, plan, version FROM leccion
                WHERE usuario=? AND tema=? AND completa=0 AND plan IS NOT NULL""", (usuario, tid))
    if not r or (r["version"] or 1) != version:
        return None
    try:
        plan, lista = json.loads(r["plan"]), json.loads(r["fuentes"] or "[]")
    except ValueError:
        return None
    partes = plan.get("partes") or []
    trozos = re.split(r"\n\n(?=## Parte \d+ · )", r["contenido"] or "")
    hechas = trozos[1:]
    if not partes or not trozos[0].startswith("## 🎯 Objetivos") or len(hechas) > len(partes) \
            or any(not h.startswith(f"## Parte {i + 1} · ") for i, h in enumerate(hechas)):
        return None
    web = [{"titulo": x.get("titulo", ""), "url": x.get("url", "")} for x in lista if x.get("tipo") != "paper"]
    papers = [{k: x.get(k) for k in ("titulo", "url", "autores", "anio", "revista", "citas", "abierto")}
              for x in lista if x.get("tipo") == "paper"]
    return plan, [trozos[0]] + hechas, web, papers


def _leccion_a_fondo(ctx, t, area, m, perfil, usuario, version=VERSION_LECCION):
    """Lección profunda en 3 pasos dentro de UNA conversación (llama.cpp reusa la caché):
    1) plan: el tema dividido en 4-6 partes con sus ideas concretas;
    2) cada parte escrita aparte, con fuentes web y papers propios (~800-1200 palabras);
    3) cierre: integración, caso integrador, investigación, horizonte y práctica.
    Se guarda tras cada parte (completa=0) para poder leer mientras escribe."""
    P = PROFUNDIDAD[version]
    tid = t["id"]
    vecinos = [x["t"] for x in m["temas_obj"]]
    idiomas_usr = cur.idiomas_de(perfil)
    vistas_w, vistas_p = set(), set()
    retomada = _retomar_partes(usuario, tid, version)
    if retomada:
        ctx.fase("Retomando la lección donde iba")
        fuentes = []
    else:
        ctx.fase("Buscando fuentes y documentos científicos")
        import aportadas
        fuentes = [f for f in aportadas.fuentes_de(usuario, tid) + _fuentes_para(t, area, idiomas=idiomas_usr)
                   if not (f["url"] in vistas_w or vistas_w.add(f["url"]))]    # las que aportó la persona, primero
    nivel_txt = NIVEL_TXT[m["nivel"]]
    prompt_plan = (
        f"Área: {area['nombre']} · Módulo: {m['t']} (nivel {m['nivel']}: {nivel_txt})\n"
        f"Tema: **{t['t']}** — {t['d']}\nTemas del módulo, en orden: {', '.join(vecinos)}\n{texto_perfil(perfil)}\n\n"
        "Vas a escribir una lección A FONDO sobre este tema, por partes, como un buen capítulo de libro universitario: "
        "que cubra TODAS las partes del tema y permita entender cosas complejas, no solo rascar la superficie. "
        "Primero planéala. Devuelve JSON:\n"
        f"- partes: {P['partes'][0]}-{P['partes'][1]} partes que juntas cubran el tema COMPLETO, de los fundamentos rigurosos a lo avanzado (matices, "
        "casos límite, métodos, origen de la idea si aporta). Cada parte con 'ideas' concretas a desarrollar (afirmaciones, "
        "fórmulas, mecanismos, distinciones; no títulos vagos), 'busqueda' = consulta web corta en español y "
        "'busqueda_en' = consulta académica en inglés (3-7 términos técnicos) para buscar artículos científicos.\n"
        "- objetivos: lo que el estudiante podrá hacer al final (verbos medibles: calcular, demostrar, diseñar, comparar…).\n"
        "- pregunta_guia: la gran pregunta que la lección responde.\n- prerrequisitos: lo que conviene saber antes.\n"
        "- consulta_cientifica: consulta académica en inglés para el tema completo.\n"
        f"Ajusta la profundidad al nivel {m['nivel']} ({nivel_txt}): en Fundamentos, rigor y claridad sin dar nada por "
        "sabido; en niveles altos, formalismo, derivaciones y estado del arte. JSON compacto."
        + ("\n\n" + _bloque(fuentes, [], 1, 1) if fuentes else ""))
    mensajes = [{"role": "system", "content": SISTEMA_BASE}, {"role": "user", "content": prompt_plan}]
    if retomada:
        plan, textos, todas_f, todos_p = retomada
        partes = plan["partes"]
        mensajes.append({"role": "assistant", "content": json.dumps(plan, ensure_ascii=False)})
        for i, texto_i in enumerate(textos[1:]):     # la conversación tal como iba, para que siga sin repetirse
            mensajes += [{"role": "user", "content": f"Escribe ahora la PARTE {i + 1} de {len(partes)}: «{partes[i]['titulo']}»."},
                         {"role": "assistant", "content": texto_i}]
        vistas_w.update(f["url"] for f in todas_f)
        vistas_p.update(p["url"] for p in todos_p)
        # sin partes aún: la 1.ª lleva los papers del tema (hidratando resumen desde caché si falta)
        papers = _hidratar_papers(list(todos_p), plan.get("consulta_cientifica"), P["papers_tema"]) if len(textos) == 1 else []
    else:
        ctx.fase("Planeando la lección a fondo")
        esquema = json.loads(json.dumps(ESQUEMA_PLAN))
        esquema["properties"]["partes"]["minItems"], esquema["properties"]["partes"]["maxItems"] = P["partes"]
        plan = ctx.chat(mensajes, max_tokens=4200 if version >= VERSION_MAXIMA else 3200, temperatura=0.4, esquema=esquema)
        mensajes.append({"role": "assistant", "content": json.dumps(plan, ensure_ascii=False)})
        papers = _papers(plan.get("consulta_cientifica"), vistas_p, P["papers_tema"])
        partes = plan["partes"]
        cabecera = ("## 🎯 Objetivos\n" + "\n".join(f"{i + 1}. {o}" for i, o in enumerate(plan["objetivos"]))
                    + "\n\n## 🗺️ Mapa de la lección\n"
                    + f"> **Pregunta guía:** {plan['pregunta_guia']}\n\n"
                    + (f"**Conviene saber antes:** {'; '.join(plan['prerrequisitos'])}\n\n" if plan["prerrequisitos"] else "")
                    + "\n".join(f"{i + 1}. **{p['titulo']}** — {'; '.join(p['ideas'][:4])}" for i, p in enumerate(partes)))
        textos = [cabecera]
        todas_f, todos_p = list(fuentes), list(papers)

    def guardar(completa):
        texto = "\n\n".join(textos)
        if completa:   # solo al cerrar: mientras escribe, las fuentes de las partes siguientes aún no existen
            texto = limpiar_citas(texto, len(todas_f), len(todos_p))
        # papers: al final solo quedan los que la IA de verdad citó ([Pn]); los demás no venían al caso
        lista = ([{"titulo": f["titulo"], "url": f["url"]} for f in todas_f]
                 + [{"titulo": p["titulo"], "url": p["url"], "tipo": "paper", "autores": p["autores"], "anio": p["anio"],
                     "revista": p["revista"], "citas": p["citas"], "abierto": p["abierto"], "n": f"P{i + 1}"}
                    for i, p in enumerate(todos_p) if not completa or re.search(rf"\[P{i + 1}\]", texto)])
        ejecutar("""INSERT INTO leccion(usuario,tema,contenido,ejercicios,fuentes,modelo,creado,version,completa,plan)
                    VALUES(?,?,?,NULL,?,?,?,?,?,?)
                    ON CONFLICT(usuario,tema) DO UPDATE SET contenido=excluded.contenido, ejercicios=NULL,
                    fuentes=excluded.fuentes, modelo=excluded.modelo, creado=excluded.creado,
                    version=excluded.version, completa=excluded.completa, plan=excluded.plan""",
                 (usuario, tid, texto, json.dumps(lista, ensure_ascii=False), str(ia.MODELO), time.time(),
                  version, completa, json.dumps(plan, ensure_ascii=False)))

    guardar(0)
    for i, p in enumerate(partes):
        if i < len(textos) - 1:     # ya escrita antes del reinicio
            continue
        ctx.fase(f"Buscando fuentes de la parte {i + 1}/{len(partes)}")
        cen = [p["busqueda_en"]] if ("en" in idiomas_usr and p.get("busqueda_en")) else ()
        nf = _fuentes_web(f"{p['busqueda']}", vistas_w, P["web"], consultas_en=cen, idiomas=idiomas_usr)
        np_ = _papers(p["busqueda_en"], vistas_p, P["papers"])
        w0, p0 = len(todas_f) + 1, len(todos_p) + 1
        todas_f += nf
        todos_p += np_
        extra = _bloque(nf, np_, w0, p0)
        if i == 0 and papers:
            extra = _bloque([], papers, 1, 1) + ("\n\n" + extra if extra else "")
        prompt = (
            f"Escribe ahora la PARTE {i + 1} de {len(partes)}: «{p['titulo']}».\nIdeas que debe desarrollar a fondo: "
            + "; ".join(p["ideas"]) + "\n\nFormato markdown, exactamente así:\n"
            f"## Parte {i + 1} · {p['titulo']}\n### 🧠 Intuición (analogía o imagen mental)\n"
            "### 📘 Desarrollo (definiciones precisas; fórmulas en LaTeX; deriva o justifica paso a paso de dónde sale "
            "cada resultado y POR QUÉ funciona; distingue conceptos parecidos; usa tablas si comparan cosas)\n"
            "### ✍️ Ejemplos resueltos (al menos 2 con datos concretos, el segundo más difícil; muestra cada paso y "
            "comprueba el resultado)\n### ⚠️ Matices, casos límite y errores típicos\n"
            + ("### 🔍 Más a fondo (la demostración o derivación COMPLETA del resultado central; de dónde viene la idea: "
               "quién la desarrolló, qué problema resolvía y cómo evolucionó; y un ejemplo avanzado o aplicación real "
               "de alto nivel, con datos)\n" if version >= VERSION_MAXIMA else "") +
            "### ✅ Comprueba (2 preguntas rápidas; respuesta dentro de <details><summary>Respuesta</summary>...</details>)\n\n"
            f"Extensión: {P['palabras']} palabras. Construye sobre las partes anteriores sin repetirlas. Cita [n] o [Pn] donde "
            "uses una fuente. Sin saludo ni resumen final."
            + (f"\n\n{extra}" if extra else ""))
        mensajes.append({"role": "user", "content": prompt})
        ctx.fase(f"Escribiendo parte {i + 1}/{len(partes)}: {p['titulo'][:50]}")
        texto = ctx.chat(mensajes, max_tokens=P["tokens"], temperatura=0.5)
        mensajes.append({"role": "assistant", "content": texto})
        textos.append(texto)
        guardar(0)
    lista_p = "\n".join(f"[P{i + 1}] {p['autores']} ({p['anio']}). {p['titulo']}. {p['revista']}. {p['url']}"
                        for i, p in enumerate(todos_p))
    lista_w = "\n".join(f"[{i + 1}] {f['titulo']} — {f['url']}" for i, f in enumerate(todas_f))
    prompt_cierre = (
        "Ahora cierra la lección. Formato markdown, exactamente estos títulos:\n"
        "## 🧩 Cómo encaja todo (relaciona las partes entre sí en una tabla o esquema y responde la pregunta guía)\n"
        "## ⚙️ Caso integrador (un problema realista, ligado a las metas y la vida del estudiante, que necesite VARIAS "
        "partes; resuelto paso a paso con datos concretos)\n"
        "## 🔬 Lo que dice la investigación (de los documentos científicos [Pn] que de verdad tratan el tema: qué "
        "estudiaron, qué encontraron según su resumen y qué aporta a la lección; si ninguno aplica, dilo en una frase)\n"
        "## 🔗 Conexiones con otras áreas\n## 🚀 Horizonte (preguntas abiertas y cómo se usa hoy en la frontera; solo lo "
        "respaldado por fuentes o bien establecido)\n"
        f"## 🏋️ Practica tú ({P['ejercicios']}. Cada uno en su párrafo como "
        "«**Ejercicio n (nivel):** enunciado con todos los datos», seguido de "
        "<details><summary>Solución</summary>solución completa paso a paso</details>)\n"
        "## 📚 Fuentes y lecturas (lista las fuentes que citaste con su enlace; los documentos científicos con autores, "
        "año, título y enlace DOI; y como máximo 2 libros o cursos clásicos que estés seguro de que existen)\n\n"
        f"Extensión: {P['cierre']} palabras.\n\nFuentes web disponibles:\n" + (lista_w or "(ninguna)")
        + "\n\nDocumentos científicos disponibles:\n" + (lista_p or "(ninguno)"))
    mensajes.append({"role": "user", "content": prompt_cierre})
    ctx.fase("Escribiendo el cierre: caso integrador, investigación y práctica")
    cierre = ctx.chat(mensajes, max_tokens=6500 if version >= VERSION_MAXIMA else 4500, temperatura=0.5)
    textos.append(cierre)
    guardar(1)
    ctx.fase("Creando ejercicios y tarjetas")
    ejercicios = generar_ejercicios(ctx, t, area, "\n\n".join(textos), mensajes)
    ejecutar("UPDATE leccion SET ejercicios=? WHERE usuario=? AND tema=?",
             (json.dumps(ejercicios, ensure_ascii=False), usuario, tid))
    return {"tema": tid}


# --------------------------------------------------------------- actualizar comparando (sin rehacer todo)
ESQUEMA_COMPARACION = {"type": "object", "properties": {
    "resumen": {"type": "string"},
    "cambios": {"type": "array", "maxItems": 3, "items": {"type": "object", "properties": {
        "parte": {"type": "integer", "minimum": 1}, "que": {"type": "string"},
        "fuentes": {"type": "array", "maxItems": 4, "items": {"type": "integer", "minimum": 1}}},
        "required": ["parte", "que", "fuentes"]}}},
    "required": ["resumen", "cambios"]}
_RE_PARTE = re.compile(r"^## Parte (\d+) · ")


def _secciones(contenido):
    """La lección partida por sus títulos de nivel 2 («## …»), sin perder nada: unir la lista devuelve el texto."""
    trozos = re.split(r"(?m)(?=^## )", contenido or "")
    return [x for x in trozos if x]


def _claves_fuente(f):
    """Claves para reconocer una fuente ya usada aunque venga escrita distinto (DOI suelto o como enlace, www, /)."""
    out = set()
    for v in (f.get("doi"), f.get("url")):
        v = re.sub(r"^https?://(dx\.)?(www\.)?", "", str(v or "").strip().lower()).rstrip("/")
        v = re.sub(r"^doi\.org/", "", v)
        if v:
            out.add(v)
    return out


def comparacion_leccion(usuario, tid):
    return kv_get(f"comparacion_leccion:{usuario}:{tid}")


def actualizar_leccion(ctx, tid, usuario, perfil):
    """🔄 Actualizar comparando: busca fuentes y documentos nuevos, los compara con lo que la lección ya tiene y
    reescribe SOLO las partes que lo nuevo cambia de verdad (máx. 3). Si no hay nada nuevo, no toca la lección.
    - Las fuentes nuevas se agregan al final con números nuevos: las citas existentes siguen valiendo.
    - La versión anterior se guarda (se puede volver a ella) y los ejercicios se conservan.
    - El autor (`modelo`) no cambia: lo actualizado queda anotado aparte (`comparacion_leccion:`), para que se sepa
      qué partes escribió la IA local en una lección importada y verificada a mano.
    Para rehacerla entera está ⚡ «Reescribir a fondo» (generar_leccion con forzar)."""
    previa = fila("SELECT * FROM leccion WHERE usuario=? AND tema=?", (usuario, tid))
    t, area, m = contexto_tema(tid, usuario)
    if not previa or previa["completa"] == 0 or area.get("grupo") == "Idiomas" or area.get("idioma"):
        # sin lección terminada (o de idiomas, sin fuentes que comparar): no hay con qué comparar
        return generar_leccion(ctx, tid, usuario, perfil, forzar=False, maxima=False)
    ahora = time.time()
    fuentes = json.loads(previa["fuentes"] or "[]")
    secciones = _secciones(previa["contenido"])
    partes = {int(_RE_PARTE.match(s).group(1)): i for i, s in enumerate(secciones) if _RE_PARTE.match(s)}
    registro = {"fecha": ahora, "modelo": str(ia.MODELO), "nuevas_web": 0, "nuevos_papers": 0, "partes": [],
                "resumen": "", "sin_cambios": True}

    # 1) lo que se encontró hoy (búsquedas en serie, pocas: nada de ráfagas al buscador)
    ctx.fase("Buscando fuentes nuevas para comparar con la lección")
    vistas = set().union(*[_claves_fuente(f) for f in fuentes]) if fuentes else set()
    try:
        plan = json.loads(previa["plan"]) if previa["plan"] else None
    except ValueError:
        plan = None
    consultas = [p.get("busqueda") for p in (plan or {}).get("partes", []) if p.get("busqueda")][:2] \
        or [f"{t['t']} {t['d']}".strip()]
    nuevas = []
    for q in consultas:
        for f in _fuentes_web(q, set(), 3):
            if not (_claves_fuente(f) & vistas):
                vistas |= _claves_fuente(f)
                nuevas.append(f)
    nuevos_p = []
    for p in _papers((plan or {}).get("consulta_cientifica") or t["t"], set(), 3):
        if not (_claves_fuente(p) & vistas):
            vistas |= _claves_fuente(p)
            nuevos_p.append(p)
    nuevas, nuevos_p = nuevas[:4], nuevos_p[:3]
    if not partes or not (nuevas or nuevos_p):
        registro["resumen"] = ("No apareció ninguna fuente nueva frente a las que ya tiene: la lección sigue al día."
                               if partes else "La lección no está dividida por partes: usa «Reescribir a fondo».")
        kv_set(f"comparacion_leccion:{usuario}:{tid}", registro)
        return {"tema": tid, "sin_cambios": True, "comparacion": registro}

    # 2) comparación: qué partes cambia lo nuevo. El modelo local no necesita la lección entera: recibe el mapa (o el
    #    plan, con las ideas de cada parte) y un extracto de cada parte.
    ctx.fase(f"Comparando {len(nuevas) + len(nuevos_p)} fuentes nuevas con lo que ya dice la lección")
    nuevas_todas = nuevas + nuevos_p
    mapa = next((x for x in secciones if x.startswith("## 🗺️")), "")
    ideas = "\n".join(f"Parte {k + 1} · {p.get('titulo', '')}: {'; '.join(p.get('ideas', []))}"
                      for k, p in enumerate((plan or {}).get("partes", [])))
    resumen_partes = "\n\n".join(f"PARTE {n}: {secciones[i][:700]}" for n, i in sorted(partes.items()))
    lista_nuevas = "\n".join(
        f"({k + 1}) {f['titulo']} — {f['url']}\n{str(f.get('texto') or f.get('resumen') or '')[:900]}"
        for k, f in enumerate(nuevas_todas))
    esquema = json.loads(json.dumps(ESQUEMA_COMPARACION))
    esquema["properties"]["cambios"]["items"]["properties"]["parte"]["maximum"] = max(partes)
    esquema["properties"]["cambios"]["items"]["properties"]["fuentes"]["items"]["maximum"] = len(nuevas_todas)
    comp = ctx.chat([{"role": "system", "content": SISTEMA_BASE}, {"role": "user", "content": (
        f"Tema: **{t['t']}** ({area['nombre']} · {m['t']}).\nCompara lo que YA dice la lección con las FUENTES NUEVAS "
        "encontradas hoy. Marca un cambio SOLO si una fuente nueva corrige algo, trae un dato o resultado más reciente "
        "o cubre una idea importante que la parte no tiene (mira el mapa: lo que ya aparece en él está cubierto). Si lo "
        "nuevo repite lo que ya está, no marques nada: «cambios» vacío está bien y es lo normal en una lección al día. "
        "Máximo 3 partes. En «fuentes», los números (n) de las fuentes nuevas que justifican el cambio. Todo en "
        "español. JSON compacto.\n\n"
        + (f"MAPA DE LA LECCIÓN:\n{mapa[:3000]}\n\n" if mapa else "")
        + (f"IDEAS DE CADA PARTE:\n{ideas[:3000]}\n\n" if ideas else "")
        + f"LECCIÓN ACTUAL (extracto de cada parte):\n{resumen_partes[:8000]}\n\nFUENTES NUEVAS:\n{lista_nuevas[:7000]}")}],
        max_tokens=1500, temperatura=0.2, esquema=esquema)
    cambios = []
    for c in comp.get("cambios", []):
        usadas_c = sorted({k for k in c.get("fuentes", []) if 1 <= k <= len(nuevas_todas)})
        if c.get("parte") in partes and usadas_c and c["parte"] not in [x["parte"] for x in cambios]:
            cambios.append({"parte": c["parte"], "que": c.get("que", ""), "fuentes": usadas_c})
    registro["resumen"] = comp.get("resumen", "")
    if not cambios:
        registro["descartadas"] = len(nuevas_todas)
        kv_set(f"comparacion_leccion:{usuario}:{tid}", registro)
        return {"tema": tid, "sin_cambios": True, "comparacion": registro}

    # 3) estilo de citas según el autor: las de la IA local citan web [n] (por orden de las web) y papers [Pn]; las
    #    importadas (Claude, Gemini) usan un solo [n] por orden de toda la lista, salvo que ya usen [Pn].
    verificada = str(previa["modelo"] or "").lower().startswith(("claude-", "gemini-"))
    estilo_p = not verificada or bool(re.search(r"\[P\d+\]", previa["contenido"]))
    cont = {"web": sum(1 for f in fuentes if f.get("tipo") != "paper"),
            "pap": max([int(str(f["n"])[1:]) for f in fuentes if str(f.get("n") or "").startswith("P")
                        and str(f["n"])[1:].isdigit()] + [sum(1 for f in fuentes if f.get("tipo") == "paper")]),
            "total": len(fuentes)}
    numero, orden = {}, []          # número asignado a cada fuente nueva (solo al aceptarse una parte que la cita)

    def asignar(k):
        if estilo_p and k > len(nuevas):
            cont["pap"] += 1
            return f"P{cont['pap']}", "pap"
        if estilo_p:
            cont["web"] += 1
            return str(cont["web"]), "web"
        cont["total"] += 1
        return str(cont["total"]), "total"

    # 4) reescribir solo las partes marcadas, conservando su formato y TODAS sus citas
    for c in cambios:
        i = partes[c["parte"]]
        actual = secciones[i]
        titulo = actual.split("\n", 1)[0]
        provis = {}
        for k in c["fuentes"]:
            if k not in numero:
                provis[k] = asignar(k)
        nums = {k: (numero[k] if k in numero else provis[k][0]) for k in c["fuentes"]}
        bloque = "\n".join(f"[{nums[k]}] {nuevas_todas[k - 1]['titulo']} — {nuevas_todas[k - 1]['url']}\n"
                           f"{str(nuevas_todas[k - 1].get('texto') or nuevas_todas[k - 1].get('resumen') or '')[:1500]}"
                           for k in c["fuentes"])
        ctx.fase(f"Actualizando la parte {c['parte']}: {c['que'][:60]}")
        texto = ctx.chat([{"role": "system", "content": SISTEMA_BASE}, {"role": "user", "content": (
            f"Actualiza esta parte de una lección sobre «{t['t']}» con lo que aportan las fuentes nuevas.\n"
            f"Qué cambiar: {c['que']}\n\nReglas: conserva el título, la estructura (### Intuición, Desarrollo, Ejemplos, "
            "Matices, Comprueba…), las fórmulas y TODAS las citas existentes tal cual; integra lo nuevo donde corresponde "
            "(corrige, agrega el dato o la idea) y cítalo con los números de abajo. No acortes la parte ni repitas lo "
            "que ya dice. Devuelve SOLO la parte completa en markdown, empezando por su título.\n\n"
            f"PARTE ACTUAL:\n{actual}\n\nFUENTES NUEVAS (cítalas así):\n{bloque}")}],
            max_tokens=5000, temperatura=0.4)
        texto = str(texto or "").strip()
        if not _RE_PARTE.match(texto):       # el modelo cambió o quitó el título: se repone el original
            texto = titulo + "\n" + re.sub(r"^#+ [^\n]*\n", "", texto, count=1)
        cab, _, cuerpo = texto.partition("\n")
        texto = cab + "\n" + re.sub(r"(?m)^## ", "### ", cuerpo)    # otro «## » partiría mal la lección después
        if estilo_p:
            texto = limpiar_citas(texto, cont["web"], cont["pap"])
        else:
            texto = re.sub(r"(?<![\w\)\]])\[(\d{1,3})\]",
                           lambda mm: mm.group(0) if int(mm.group(1)) <= cont["total"] else "", texto)
        citas_antes = set(re.findall(r"(?<![\w\)\]])\[P?\d{1,3}\]", actual))
        ok = len(texto) >= 0.6 * len(actual.strip()) and citas_antes <= set(re.findall(r"\[P?\d{1,3}\]", texto))
        if not ok:                            # recortada o perdió citas: la parte queda como estaba
            for k in sorted(provis, reverse=True):   # se devuelven los números que había tomado (eran los últimos)
                cont[provis[k][1]] -= 1
            continue
        for k, (n, _) in provis.items():
            numero[k] = n
            orden.append(k)
        secciones[i] = texto + ("\n\n" if actual.endswith("\n\n") else "\n" if actual.endswith("\n") else "")
        registro["partes"].append({"parte": c["parte"], "que": c["que"], "fuentes": [nums[k] for k in c["fuentes"]]})
    if not registro["partes"]:
        registro["resumen"] += " (las reescrituras no pasaron el control de calidad: la lección quedó igual)"
        kv_set(f"comparacion_leccion:{usuario}:{tid}", registro)
        return {"tema": tid, "sin_cambios": True, "comparacion": registro}

    # 5) guardar: versión anterior, fuentes nuevas al final (marcadas «agregada»: no se comprobaron a mano) y lista 📚
    _guardar_anterior(previa)
    marca = {"fecha": ahora, "modelo": str(ia.MODELO)}
    agregar = []
    for k in sorted(orden, key=lambda k: (numero[k].startswith("P"), int(numero[k].lstrip("P")))):
        f = nuevas_todas[k - 1]
        if k > len(nuevas):
            agregar.append({"titulo": f["titulo"], "url": f["url"], "tipo": "paper", "autores": f.get("autores"),
                            "anio": f.get("anio"), "revista": f.get("revista"), "citas": f.get("citas"),
                            "abierto": f.get("abierto"), "agregada": marca,
                            **({"n": numero[k]} if estilo_p else {})})
        else:
            agregar.append({"titulo": f["titulo"], "url": f["url"], "agregada": marca})
    if estilo_p:   # la numeración web es por el orden de las web: las nuevas van tras las web y antes de los papers
        fuentes_nuevas = ([f for f in fuentes if f.get("tipo") != "paper"] + [f for f in agregar if f.get("tipo") != "paper"]
                          + [f for f in fuentes if f.get("tipo") == "paper"] + [f for f in agregar if f.get("tipo") == "paper"])
    else:
        fuentes_nuevas = fuentes + agregar
    contenido = "".join(secciones)
    lineas_f = "\n".join(f"- [{numero[k]}] {nuevas_todas[k - 1]['titulo']} — {nuevas_todas[k - 1]['url']}"
                         for k in sorted(orden, key=lambda k: (numero[k].startswith("P"), int(numero[k].lstrip("P")))))
    if "## 📚" in contenido:
        contenido = contenido.rstrip() + "\n\n**Agregadas al actualizar (" + time.strftime("%Y-%m-%d") + "):**\n" + lineas_f + "\n"
    else:
        contenido = contenido.rstrip() + "\n\n## 📚 Fuentes y lecturas\n" + lineas_f + "\n"
    ejecutar("UPDATE leccion SET contenido=?, fuentes=?, creado=? WHERE usuario=? AND tema=?",
             (contenido, json.dumps(fuentes_nuevas, ensure_ascii=False), ahora, usuario, tid))
    ejecutar("DELETE FROM verificacion WHERE usuario=? AND clave=?", (usuario, "tema:" + tid))   # era del texto anterior
    registro.update({"sin_cambios": False, "nuevas_web": sum(1 for f in agregar if f.get("tipo") != "paper"),
                     "nuevos_papers": sum(1 for f in agregar if f.get("tipo") == "paper")})
    kv_set(f"comparacion_leccion:{usuario}:{tid}", registro)
    return {"tema": tid, "sin_cambios": False, "comparacion": registro}


def actualizada_por_ia_local(usuario, tid):
    """¿La última «🔄 Actualizar» reescribió partes con un modelo que no se verifica a mano? (para re-verificarla)."""
    c = comparacion_leccion(usuario, tid)
    return bool(c and not c.get("sin_cambios") and c.get("partes")
                and not str(c.get("modelo") or "").lower().startswith(("claude-", "gemini-")))


ESQUEMA_EJERCICIOS = {
    "type": "object",
    "properties": {
        "quiz": {"type": "array", "minItems": 5, "maxItems": 10, "items": {
            "type": "object",
            "properties": {
                "tipo": {"type": "string", "enum": ["opcion", "abierta"]},
                "pregunta": {"type": "string"},
                "opciones": {"type": "array", "items": {"type": "string"}, "maxItems": 4},
                # opción: índice 0-3; abierta: la respuesta modelo en texto (así lo pide el prompt de abajo)
                "correcta": {"type": ["integer", "string"], "minimum": 0, "maximum": 3},
                "explicacion": {"type": "string"}},
            "required": ["tipo", "pregunta", "opciones", "correcta", "explicacion"]}},
        "tarjetas": {"type": "array", "minItems": 5, "maxItems": 18, "items": {
            "type": "object",
            "properties": {"frente": {"type": "string"}, "reverso": {"type": "string"}},
            "required": ["frente", "reverso"]}}},
    "required": ["quiz", "tarjetas"]}


def _pregunta_valida(x):
    """Valida una pregunta del quiz (incluyendo 4 opciones no vacías ni duplicadas para `opcion`)."""
    if not isinstance(x, dict) or x.get("tipo") not in ("opcion", "abierta"):
        return False
    if not str(x.get("pregunta") or "").strip() or not str(x.get("explicacion") or "").strip():
        return False
    if x["tipo"] == "abierta":
        return "correcta" in x and isinstance(x.get("opciones"), list)
    ops = [str(o).strip() for o in (x.get("opciones") or []) if str(o).strip()]
    c = x.get("correcta")
    if len(ops) != 4 or len({o.lower() for o in ops}) != 4:
        return False
    if not isinstance(c, int) or isinstance(c, bool) or not (0 <= c < 4):
        return False
    x["opciones"] = ops
    return True


def _sanear_ejercicios(dato):
    """Si la última tarjeta o pregunta quedó truncada/incompleta pero hay al menos 5 completas (minItems),
    descarta las incompletas en vez de tirar toda la lección."""
    if not isinstance(dato, dict):
        return dato
    out = dict(dato)
    if isinstance(out.get("tarjetas"), list):
        ok = [x for x in out["tarjetas"]
              if isinstance(x, dict) and str(x.get("frente") or "").strip() and str(x.get("reverso") or "").strip()]
        if len(ok) >= 5:
            out["tarjetas"] = ok[:18]
    if isinstance(out.get("quiz"), list):
        ok_q = [x for x in out["quiz"] if _pregunta_valida(x)]
        if len(ok_q) >= 5:
            out["quiz"] = ok_q[:10]
    return out


def _compactar_leccion(contenido, limite=22000):
    """Extrae objetivos + muestra equilibrada de cada sección ## para evitar desbordar la caché KV al hacer JSON."""
    partes = re.split(r"(?m)(?=^## )", str(contenido or ""))
    partes = [p.strip() for p in partes if p.strip()]
    if not partes or len(contenido or "") <= limite:
        return (contenido or "")[:limite]
    por_parte = max(900, limite // len(partes))
    return "\n\n".join(p[:por_parte] for p in partes)[:limite]


def opciones_sesgadas(q):
    """True si la opción correcta es >15 % más larga que el mayor distractor (y >45 chars)."""
    if q.get("tipo", "opcion") != "opcion":
        return False
    ops = q.get("opciones") or []
    c = q.get("correcta")
    if len(ops) != 4 or not isinstance(c, int) or isinstance(c, bool) or not (0 <= c < 4):
        return False
    lens = [len(str(o)) for o in ops]
    otros = max(lens[:c] + lens[c + 1:])
    return lens[c] > otros * 1.15 and lens[c] > 45


def equilibrar_opciones(ctx, preguntas):
    """Reequilibra en una llamada breve los distractores de preguntas con sesgo de longitud (sin cambiar `correcta`)."""
    indices = [i for i, q in enumerate(preguntas or []) if opciones_sesgadas(q)]
    if not indices or not ctx:
        return preguntas
    lote = indices[:8]
    esquema = {"type": "object", "properties": {"ajustes": {
        "type": "array", "minItems": 1, "maxItems": len(lote),
        "items": {"type": "object", "properties": {
            "i": {"type": "integer", "minimum": 0, "maximum": len(preguntas) - 1},
            "opciones": {"type": "array", "minItems": 4, "maxItems": 4, "items": {"type": "string"}}},
            "required": ["i", "opciones"]}}},
        "required": ["ajustes"]}
    detalle = "\n\n".join(
        f"[{i}] Pregunta: {preguntas[i]['pregunta']}\nCorrecta (índice {preguntas[i]['correcta']}): "
        f"{preguntas[i]['opciones'][preguntas[i]['correcta']]}\nOpciones actuales: {json.dumps(preguntas[i]['opciones'], ensure_ascii=False)}"
        for i in lote)
    try:
        r = ctx.chat([{"role": "system", "content": SISTEMA_BASE},
                      {"role": "user", "content": (
                          "En estas preguntas de opción múltiple, la respuesta correcta es mucho más larga y detallada que los distractores "
                          "y delata la respuesta. Reescribe SOLO los 3 distractores para que tengan longitud, detalle técnico y estilo "
                          "plausibles parecidos a la correcta, SIN cambiar el texto ni el índice de la opción correcta ni volver verdadero "
                          f"ningún distractor.\n\n{detalle}\nJSON compacto.")}],
                     max_tokens=260 * len(lote) + 150, temperatura=0.3, esquema=esquema, mostrar=False)
        for aj in r.get("ajustes", []):
            idx = aj["i"]
            if idx not in lote:
                continue
            ops_n = aj["opciones"]
            c = preguntas[idx]["correcta"]
            # Verifica que la correcta siga en su índice o al menos intacta en contenido
            orig_c = str(preguntas[idx]["opciones"][c]).strip()
            if len(ops_n) == 4 and all(str(x).strip() for x in ops_n) and str(ops_n[c]).strip() == orig_c:
                preguntas[idx]["opciones"] = ops_n
    except Exception as e:
        print(f"equilibrar_opciones: no se pudo reequilibrar ({e})")
    return preguntas


def verificar_claves(ctx, titulo, preguntas, minimo=1):
    """Segunda lectura independiente a temperatura 0: descarta preguntas cuya clave correcta resulte ambigua."""
    if not ctx or not preguntas:
        return list(preguntas or [])
    confirmadas = []
    esquema_r = {"type": "object", "properties": {"respuesta": {"type": "integer", "minimum": 0, "maximum": 3}},
                 "required": ["respuesta"]}
    for q in preguntas:
        if q.get("tipo", "opcion") != "opcion" or len(q.get("opciones") or []) != 4:
            confirmadas.append(q)
            continue
        ops = "\n".join(f"{i}. {o}" for i, o in enumerate(q["opciones"]))
        try:
            a = ctx.chat([{"role": "system", "content": "Respondes preguntas de opción múltiple con rigor. Devuelve solo el índice (0-3) de la ÚNICA opción correcta."},
                          {"role": "user", "content": f"Tema: {titulo}\n\n{q['pregunta']}\n\n{ops}"}],
                         max_tokens=120, temperatura=0.0, esquema=esquema_r, mostrar=False)
            if a.get("respuesta") == q["correcta"]:
                confirmadas.append(q)
        except Exception:
            confirmadas.append(q)
    return confirmadas if len(confirmadas) >= minimo else list(preguntas)


def generar_ejercicios(ctx, t, area, contenido, previos=None):
    idioma = area.get("idioma")
    extra = (f"Las tarjetas de idioma: frente = palabra o frase en {area['nombre']} (escritura original), "
             "reverso = pronunciación/romanización + significado + ejemplo corto." if idioma else
             "Las tarjetas: pregunta concreta en el frente (no 'define X' genérico; mejor '¿por qué...?', "
             "'¿qué pasa si...?', fórmulas, unidades, casos), respuesta corta y precisa al reverso.")
    prompt = (
        f"Con base en TODA esta lección sobre «{t['t']}» (todas sus partes, no solo la última), crea:\n"
        "1) quiz: 8 preguntas que repartan las partes de la lección: 5 de tipo 'opcion' (4 opciones plausibles, "
        "'correcta' = índice 0-3, distractores basados en errores comunes; " + REGLA_OPCIONES + ") y 3 de tipo 'abierta' (opciones = [], "
        "correcta = 0) que exijan aplicar, derivar o explicar el porqué, no memorizar. 'explicacion' = por qué es "
        "correcta (para las abiertas: la respuesta modelo).\n"
        f"2) tarjetas: 10 a 16 tarjetas para repetición espaciada que cubran cada parte. {extra}\n"
        "Fórmulas en LaTeX corto entre $...$, sin \\text. Responde solo JSON compacto.")
    compacto = [{"role": "system", "content": SISTEMA_BASE},
                {"role": "user", "content": prompt + "\n\nLECCIÓN:\n" + _compactar_leccion(contenido)}]
    largo_prev = sum(len(str(m.get("content") or "")) for m in (previos or []))
    usar_prev = bool(previos) and largo_prev <= 20000
    mensajes = (previos + [{"role": "assistant", "content": contenido}, {"role": "user", "content": prompt}]) if usar_prev else compacto
    try:
        res = ctx.chat(mensajes, max_tokens=4500, temperatura=0.4, esquema=ESQUEMA_EJERCICIOS, sanear=_sanear_ejercicios)
    except ValueError:
        if not usar_prev:
            raise
        res = ctx.chat(compacto, max_tokens=4500, temperatura=0.4, esquema=ESQUEMA_EJERCICIOS, sanear=_sanear_ejercicios)
    if res.get("quiz"):
        equilibrar_opciones(ctx, res["quiz"])
    return res


# ------------------------------------------------------- corregir respuestas
ESQUEMA_NOTA = {"type": "object", "properties": {
    "puntaje": {"type": "integer", "minimum": 0, "maximum": 100},
    "bien": {"type": "string"}, "mal": {"type": "string"}, "falto": {"type": "string"},
    "siguiente": {"type": "string"}},
    "required": ["puntaje", "bien", "mal", "falto", "siguiente"]}


def corregir(ctx, tid, usuario, pregunta, modelo_resp, respuesta, modo="abierta"):
    t, area, _ = contexto_tema(tid, usuario)
    if modo == "feynman":
        instr = ("Técnica Feynman: el estudiante explicó el tema con sus palabras como si enseñara a alguien de 12 años, "
                 "siguiendo esta guía: qué es en una frase, por qué funciona, un ejemplo propio, una analogía, dónde se usa "
                 "y un error común. Evalúa: exactitud, claridad, si cubre los objetivos de la lección (abajo), si usa "
                 "analogías propias, si explica el porqué y no solo el qué, y los huecos de comprensión. Sé exigente pero "
                 "motivador; en 'falto' di qué objetivos no cubrió.")
    else:
        instr = "Corrige la respuesta abierta del estudiante comparándola con la respuesta modelo. Acepta formas equivalentes."
    prompt = (f"Tema: {t['t']} ({area['nombre']}).\n{instr}\n\nPregunta: {pregunta}\n"
              f"Respuesta modelo / referencia: {modelo_resp or '(usa tu conocimiento)'}\n"
              f"Respuesta del estudiante: {respuesta}\n\n"
              "Devuelve JSON: puntaje 0-100, bien (qué hizo bien), mal (errores concretos), "
              "falto (qué faltó), siguiente (un consejo accionable). Frases cortas.")
    return ctx.chat([{"role": "system", "content": SISTEMA_BASE}, {"role": "user", "content": prompt}],
                    max_tokens=700, temperatura=0.2, esquema=ESQUEMA_NOTA)


# ------------------------------------------------------------ prueba de nivel
ejecutar("""CREATE TABLE IF NOT EXISTS prueba_nivel (
  id INTEGER PRIMARY KEY AUTOINCREMENT, usuario TEXT, ref TEXT, datos TEXT, respuestas TEXT DEFAULT '{}',
  estado TEXT DEFAULT 'lista', resultado TEXT, creada REAL, terminada REAL)""")   # lista | terminada
APROBAR_PRUEBA = 0.95   # % mínimo para dar por superado el módulo completo
PREGUNTAS_POR_TEMA = 2  # un tema cuenta como sabido solo si acierta todas sus preguntas


def esquema_prueba(n_temas):
    n = n_temas * PREGUNTAS_POR_TEMA
    return {"type": "object", "properties": {"preguntas": {
        "type": "array", "minItems": n, "maxItems": n, "items": {"type": "object", "properties": {
            "tema": {"type": "integer", "minimum": 0, "maximum": n_temas - 1},
            "pregunta": {"type": "string"},
            "opciones": {"type": "array", "minItems": 4, "maxItems": 4, "items": {"type": "string"}},
            "correcta": {"type": "integer", "minimum": 0, "maximum": 3},
            "explicacion": {"type": "string"}},
            "required": ["tema", "pregunta", "opciones", "correcta", "explicacion"]}}},
        "required": ["preguntas"]}


ENFOQUES = ["casos de ingeniería", "situaciones de la vida diaria", "negocios y finanzas", "detección de errores en un razonamiento",
            "comparar dos conceptos parecidos", "predecir qué pasa si cambia un dato", "interpretar un resultado o gráfica descrita",
            "contraejemplos y casos límite", "cálculo con números nuevos", "elegir el método correcto para un problema"]


def prueba_nivel(ctx, ref, usuario):
    """Cada intento trae preguntas NUEVAS: se guardan las ya hechas en este módulo y se le prohíben a la IA,
    con otro enfoque y otra semilla. Si ya pasaste temas del módulo, solo pregunta los que faltan."""
    import random
    m = cur.modulo(ref, usuario)
    area = cur.areas(usuario)[m["area"]]
    avs = cur.avances(usuario)
    todos = m["temas_obj"]
    temas = [t for t in todos if cur.dominio_tema(avs.get(t["id"])) < cur.UMBRAL_DOMINIO] or todos
    clave = f"prueba_hechas:{usuario}:{ref}"
    hechas = kv_get(clave) or []
    enfoques = random.sample(ENFOQUES, 3)
    lista = "\n".join(f"{i}. {t['t']} — {t['d']}" for i, t in enumerate(temas))
    prompt = (f"Prueba de nivel para saltarse el módulo «{m['t']}» de {area['nombre']} si ya se domina.\n"
              f"Temas a evaluar (índice. tema):\n{lista}\n\n"
              f"Crea EXACTAMENTE {PREGUNTAS_POR_TEMA} preguntas de opción múltiple POR CADA TEMA "
              f"({len(temas) * PREGUNTAS_POR_TEMA} en total), en el orden de los temas ('tema' = su índice): una de "
              "comprensión del concepto y otra de aplicación o cálculo. Dificultad media-alta: deben distinguir a quien "
              "realmente domina el tema de quien solo lo vio una vez. 4 opciones plausibles con errores típicos como "
              f"distractores; explicación de 1-2 frases. {REGLA_OPCIONES} Para variar, usa sobre todo estos enfoques: {', '.join(enfoques)}. "
              "Cambia el orden de la opción correcta. Fórmulas en LaTeX corto entre $...$. JSON compacto."
              + ("\n\nEstas preguntas YA se usaron en intentos anteriores: NO las repitas ni hagas variantes con los mismos "
                 "datos; pregunta otros aspectos del tema, con otros números y situaciones:\n- "
                 + "\n- ".join(h[:160] for h in hechas[-40:]) if hechas else ""))
    r = ctx.chat([{"role": "system", "content": SISTEMA_BASE}, {"role": "user", "content": prompt}],
                 max_tokens=700 * len(temas) + 600, temperatura=0.85, esquema=esquema_prueba(len(temas)),
                 semilla=random.randint(1, 2 ** 31))
    equilibrar_opciones(ctx, r.get("preguntas") or [])
    for p in r["preguntas"]:                       # índice local → índice real del tema en el módulo
        p["tema"] = temas[min(p["tema"], len(temas) - 1)]["i"]
    kv_set(clave, (hechas + [p["pregunta"] for p in r["preguntas"]])[-80:])
    kv_set(f"prueba_temas:{usuario}:{ref}", [t["i"] for t in temas])
    r["temas"] = [{"i": t["i"], "t": t["t"]} for t in temas]
    r["ya_sabidos"] = [t["t"] for t in todos if t not in temas]
    r["intento"] = len(hechas) // max(1, len(temas) * PREGUNTAS_POR_TEMA) + 1
    r["aprobar"] = APROBAR_PRUEBA
    # guardada en la base: se puede cerrar la ventana, cambiar de equipo y retomarla donde iba
    r["id"] = ejecutar("INSERT INTO prueba_nivel(usuario,ref,datos,creada) VALUES(?,?,?,?)",
                       (usuario, ref, json.dumps(r, ensure_ascii=False), time.time())).lastrowid
    return r


# -------------------------------------------------------------------- tutor
def tutor(ctx, usuario, perfil, hilo, mensaje, tid=None, web=False):
    historia = filas("SELECT rol, texto FROM chat WHERE usuario=? AND hilo=? ORDER BY id DESC LIMIT 16",
                     (usuario, hilo))[::-1]
    sistema = SISTEMA_BASE + "\n" + texto_perfil(perfil)
    if tid:
        t, area, m = contexto_tema(tid, usuario)
        sistema += f"\nTema actual: {t['t']} ({area['nombre']} › {m['t']})."
        lec = fila("SELECT contenido FROM leccion WHERE usuario=? AND tema=?", (usuario, tid))
        if lec:
            sistema += "\nLección que el estudiante está leyendo:\n" + lec["contenido"][:20000]
    sistema += ("\nModo tutor socrático: si el estudiante pregunta algo que puede deducir, guíalo con una pregunta "
                "antes de dar la respuesta completa (salvo que pida la respuesta directa). Respuestas concisas.")
    if web:
        ctx.fase("Buscando en la web")
        res = ia.buscar_web(mensaje, n=5)
        if res:
            sistema += "\nResultados web de hoy (cita como [n] con enlace si los usas):\n" + "\n".join(
                f"[{i + 1}] {r['titulo']} — {r['url']}\n{r['texto']}" for i, r in enumerate(res))
    msgs = [{"role": "system", "content": sistema}]
    msgs += [{"role": "user" if h["rol"] == "usuario" else "assistant", "content": h["texto"]} for h in historia]
    msgs.append({"role": "user", "content": mensaje})
    ejecutar("INSERT INTO chat(usuario,hilo,rol,texto,fecha) VALUES(?,?,?,?,?)",
             (usuario, hilo, "usuario", mensaje, time.time()))
    ctx.fase("Pensando")
    r = ctx.chat(msgs, max_tokens=1500, temperatura=0.6)
    ejecutar("INSERT INTO chat(usuario,hilo,rol,texto,fecha) VALUES(?,?,?,?,?)",
             (usuario, hilo, "tutor", r, time.time()))
    return {"texto": r}


# ------------------------------------------------------ cuaderno (visión)
ESQUEMA_APUNTE = {"type": "object", "properties": {
    "transcripcion": {"type": "string"},
    "titulo": {"type": "string"},
    "puntaje": {"type": "integer", "minimum": 0, "maximum": 100},
    "correcto": {"type": "array", "items": {"type": "string"}, "maxItems": 6},
    "errores": {"type": "array", "items": {"type": "string"}, "maxItems": 8},
    "mejoras": {"type": "array", "items": {"type": "string"}, "maxItems": 5},
    "tarjetas": {"type": "array", "maxItems": 6, "items": {"type": "object", "properties": {
        "frente": {"type": "string"}, "reverso": {"type": "string"}}, "required": ["frente", "reverso"]}}},
    "required": ["transcripcion", "titulo", "puntaje", "correcto", "errores", "mejoras", "tarjetas"]}


def evaluar_apunte(ctx, ruta_png, tid, usuario, contexto=""):
    datos = base64.b64encode(open(ruta_png, "rb").read()).decode()
    tema_txt = ""
    if tid:
        t, area, m = contexto_tema(tid, usuario)
        tema_txt = f"Los apuntes son del tema «{t['t']}» ({area['nombre']} › {m['t']})."
    prompt = (
        "Estos son apuntes escritos a mano (con lápiz en tablet/celular) por el estudiante. "
        f"{tema_txt} {contexto}\n"
        "1) Transcríbelos fielmente a markdown (fórmulas en LaTeX; si hay dibujos o diagramas, descríbelos entre "
        "corchetes). Si una parte es ilegible escribe [ilegible].\n"
        "2) Evalúalos como profesor exigente: qué está correcto, errores conceptuales o de cálculo (específicos, citando "
        "lo escrito), y cómo mejorar los apuntes (organización, lo que falta).\n"
        "3) Propón hasta 6 tarjetas de repaso con lo más importante.\n"
        "puntaje 0-100 = calidad y exactitud. titulo = título corto para estos apuntes. Responde JSON compacto.")
    ctx.fase("Leyendo tu letra")
    return ctx.chat([{"role": "system", "content": SISTEMA_BASE}, {"role": "user", "content": [
        {"type": "text", "text": prompt},
        {"type": "image_url", "image_url": {"url": "data:image/png;base64," + datos}}]}],
        max_tokens=2500, temperatura=0.2, esquema=ESQUEMA_APUNTE)


# ------------------------------------------------------------- objetivos
def planear_objetivo(ctx, usuario, perfil, titulo, descripcion):
    catalogo = cur.catalogo_modulos(usuario)
    refs = [r for r, _ in catalogo]
    texto_cat = "\n".join(f"{r} = {d}" for r, d in catalogo)
    esquema = {"type": "object", "properties": {
        "resumen": {"type": "string"},
        "modulos": {"type": "array", "minItems": 1, "maxItems": 14, "items": {"type": "object", "properties": {
            "ref": {"type": "string", "enum": refs}, "por_que": {"type": "string"}},
            "required": ["ref", "por_que"]}},
        "nuevos": {"type": "array", "maxItems": 8, "items": {"type": "object", "properties": {
            "t": {"type": "string"},
            "nivel": {"type": "integer", "minimum": 1, "maximum": 5},
            "por_que": {"type": "string"},
            "temas": {"type": "array", "minItems": 3, "maxItems": 7, "items": {"type": "string"}}},
            "required": ["t", "nivel", "por_que", "temas"]}}},
        "required": ["resumen", "modulos", "nuevos"]}
    prompt = (
        f"El estudiante quiere lograr este objetivo de aprendizaje:\n«{titulo}»\n{descripcion}\n\n{texto_perfil(perfil)}\n\n"
        "Diseña la ruta completa, de lo más básico a lo más avanzado y la frontera (horizonte):\n"
        "- 'modulos': módulos del catálogo que son NECESARIOS directamente para el objetivo (no hace falta listar sus "
        "prerrequisitos básicos: el sistema los agrega solo). Cada uno con 'por_que' de una frase.\n"
        "- 'nuevos': módulos específicos del objetivo que el catálogo NO cubre (habilidades concretas, herramientas, "
        "proyecto práctico final, y al menos uno de nivel 5 'horizonte' con el estado del arte). Todo en español. Cada uno con 3-7 temas "
        "con el formato 'Título|descripción corta'.\n"
        "- 'resumen': 2-3 frases sobre el camino y el proyecto final que demostrará el logro.\n"
        "Responde solo JSON compacto.\n\nCATÁLOGO (ref = descripción):\n" + texto_cat)
    ctx.fase("Diseñando la ruta")
    plan = ctx.chat([{"role": "system", "content": SISTEMA_BASE}, {"role": "user", "content": prompt}],
                    max_tokens=3000, temperatura=0.3, esquema=esquema)
    cur_id = ejecutar("INSERT INTO objetivo(usuario,titulo,descripcion,plan,creado) VALUES(?,?,?,?,?)",
                      (usuario, titulo, descripcion, "{}", time.time())).lastrowid
    area_id = f"obj{cur_id}"
    directos = [m["ref"] for m in plan["modulos"]]
    mods, extra, razones = [], [], {m["ref"]: m["por_que"] for m in plan["modulos"]}
    for i, n in enumerate(sorted(plan.get("nuevos", []), key=lambda x: x["nivel"])):
        mid = f"m{i}"
        menores = [d for d in directos if (cur.modulo(d, usuario) or {}).get("nivel", 9) <= n["nivel"]]
        pre = [f"{area_id}.{mods[-1]['id']}"] if mods else []
        pre += menores[:3] if not mods else []
        mods.append({"id": mid, "t": n["t"], "nivel": n["nivel"], "pre": pre, "temas": n["temas"]})
        extra.append(f"{area_id}.{mid}")
        razones[f"{area_id}.{mid}"] = n["por_que"]
    if mods:
        area = {"id": area_id, "nombre": f"🎯 {titulo}", "icono": "🎯", "grupo": "Mis objetivos",
                "color": "#f39c12", "descripcion": plan["resumen"], "objetivo": cur_id, "usuario": usuario,
                "recursos": [], "modulos": mods}
        ejecutar("INSERT OR REPLACE INTO area_extra(id,usuario,datos,creado) VALUES(?,?,?,?)",
                 (area_id, usuario, json.dumps(area, ensure_ascii=False), time.time()))
    ejecutar("UPDATE objetivo SET plan=? WHERE id=?", (json.dumps(
        {"resumen": plan["resumen"], "modulos": directos, "extra": extra, "razones": razones},
        ensure_ascii=False), cur_id))
    return {"objetivo": cur_id}


# ------------------------------------------------- práctica (entregas)
def seccion_practica(contenido):
    """La sección de ejercicios de la lección (enunciados + soluciones)."""
    import re
    m = (re.search(r"^##[^\n]*(?:🏋|Pr[aá]ctica t[uú])[^\n]*\n(.*?)(?=^## |\Z)", contenido or "", re.S | re.M)
         or re.search(r"^##[^\n]*Pr[aá]ctica[^\n]*\n(.*?)(?=^## |\Z)", contenido or "", re.S | re.M))
    return m.group(1).strip() if m else ""


def ejercicios_de(contenido):
    """Lista de ejercicios de la práctica: [{n, titulo, enunciado}], para que
    el estudiante elija a cuál entrega. Reconoce «**Ejercicio 1 (…):**»,
    «**Nivel 2 …:**» y listas numeradas."""
    import re
    sec = re.sub(r"<details>.*?</details>", "", seccion_practica(contenido), flags=re.S)
    out = []
    for par in re.split(r"\n\s*\n", sec):
        par = par.strip()
        m = re.match(r"^\*\*(.+?)\*\*:?\s*(.*)", par, re.S)
        if m and not re.match(r"(?i)soluci", m.group(1)):
            out.append({"titulo": m.group(1).strip(" :"), "enunciado": m.group(2).strip()})
            continue
        for item in re.findall(r"^\s*\d{1,2}[.)]\s+(.+)$", par, re.M):
            out.append({"titulo": "", "enunciado": item.strip()})
    for i, e in enumerate(out):
        m = re.match(r"^\*\*\(?(.+?)\)?:?\*\*:?\s*(.*)", e["enunciado"], re.S)
        if m and e["titulo"] in ("",) + tuple(f"Ejercicio {k}" for k in range(1, 30)):
            e["titulo"] = (e["titulo"] + " · " if e["titulo"] else "") + m.group(1).strip(" :()")
            e["enunciado"] = m.group(2)
        e["n"] = i + 1
        e["titulo"] = e["titulo"] or f"Ejercicio {i + 1}"
        e["enunciado"] = re.sub(r"\s+", " ", e["enunciado"])[:220]
    return out


ESQUEMA_ENTREGA = {"type": "object", "properties": {
    "transcripcion": {"type": "string"},
    "puntaje": {"type": "integer", "minimum": 0, "maximum": 100},
    "veredicto": {"type": "string", "enum": ["correcto", "parcialmente correcto", "incorrecto", "incompleto"]},
    "bien": {"type": "array", "maxItems": 5, "items": {"type": "string"}},
    "errores": {"type": "array", "maxItems": 6, "items": {"type": "string"}},
    "correccion": {"type": "string"},
    "siguiente": {"type": "string"}},
    "required": ["transcripcion", "puntaje", "veredicto", "bien", "errores", "correccion", "siguiente"]}


def corregir_entrega(ctx, e, usuario):
    t, area, _ = contexto_tema(e["tema"], usuario)
    if e.get("tarea"):
        tarea = fila("SELECT * FROM tarea WHERE id=?", (e["tarea"],))
        practica = texto_tarea(json.loads(tarea["ejercicios"])) if tarea else ""
    else:
        lec = fila("SELECT contenido FROM leccion WHERE usuario=? AND tema=?", (usuario, e["tema"]))
        practica = seccion_practica(lec["contenido"] if lec else "")
    practica = practica or "(sin enunciado guardado: evalúa la solución con tu conocimiento)"
    cual = f"el ejercicio {e['ejercicio']}" if str(e["ejercicio"]).isdigit() else f"este trabajo («{e['ejercicio']}»)"
    instr = (
        f"Tema: «{t['t']}» ({area['nombre']}). El estudiante entrega su solución a {cual} de la práctica de la lección "
        f"(versión {e['version']}).\n\nEJERCICIOS Y SOLUCIONES DE LA LECCIÓN:\n{practica[:9000]}\n\n"
        "Corrige como profesor exigente y justo: revisa planteamiento, procedimiento, cálculos, unidades y resultado. "
        "Acepta métodos distintos si son válidos. transcripcion = lo que entregó, en markdown (fórmulas en $...$ cortas; "
        "si es imagen, transcríbela; si algo es ilegible, [ilegible]). correccion = la solución correcta explicada paso a paso, "
        "breve. errores = concretos, citando lo que escribió. puntaje en escala de 0 a 100 (100 = perfecto; "
        "correcto ≈ 85-100, parcialmente correcto ≈ 50-84, incompleto ≈ 20-60, incorrecto ≈ 0-40). JSON compacto.")
    contenido = [{"type": "text", "text": instr}]
    if e["tipo"] in ("imagen", "cuaderno") and e["imagen"]:
        datos = base64.b64encode(open(e["imagen"], "rb").read()).decode()
        mime = "image/png" if e["imagen"].endswith(".png") else "image/jpeg"
        contenido.append({"type": "image_url", "image_url": {"url": f"data:{mime};base64,{datos}"}})
        ctx.fase("Leyendo tu solución")
    if e.get("texto"):
        contenido.append({"type": "text", "text": "SOLUCIÓN DEL ESTUDIANTE (texto):\n" + e["texto"]})
    ctx.fase("Corrigiendo")
    ev = ctx.chat([{"role": "system", "content": SISTEMA_BASE}, {"role": "user", "content": contenido}],
                  max_tokens=2200, temperatura=0.2, esquema=ESQUEMA_ENTREGA)
    return normalizar_puntaje(ev)


def normalizar_puntaje(ev):
    """El modelo a veces puntúa de 0 a 10: se reescala y se alinea con el veredicto."""
    p, v = ev.get("puntaje", 0), ev.get("veredicto")
    if p <= 10 and v != "incorrecto":
        p *= 10
    rangos = {"correcto": (80, 100), "parcialmente correcto": (40, 84), "incompleto": (10, 70), "incorrecto": (0, 45)}
    lo, hi = rangos.get(v, (0, 100))
    ev["puntaje"] = int(min(max(p, lo), hi))
    return ev


# ------------------------------------------- nueva área completa con IA
GRUPOS = ["Ingenierías", "Ciencias básicas", "Humanidades", "Ciencias sociales", "Negocios", "Idiomas", "Artes", "Salud", "Otros"]


def crear_area(ctx, usuario, perfil, nombre, descripcion):
    """Una carrera o área completa (no un objetivo puntual): 8-14 módulos de
    Fundamentos a Horizonte, enlazados con los prerrequisitos del currículo."""
    import re
    catalogo = cur.catalogo_modulos(usuario)
    refs = [r for r, _ in catalogo]
    esquema = {"type": "object", "properties": {
        "nombre": {"type": "string"}, "icono": {"type": "string"},
        "grupo": {"type": "string", "enum": GRUPOS}, "descripcion": {"type": "string"},
        "modulos": {"type": "array", "minItems": 8, "maxItems": 14, "items": {"type": "object", "properties": {
            "id": {"type": "string", "pattern": "^[a-z][a-z0-9_]{1,24}$"},
            "t": {"type": "string"},
            "nivel": {"type": "integer", "minimum": 1, "maximum": 5},
            "pre_propios": {"type": "array", "maxItems": 3, "items": {"type": "string"}},
            "pre_externos": {"type": "array", "maxItems": 2, "items": {"type": "string", "enum": refs}},
            "temas": {"type": "array", "minItems": 4, "maxItems": 7, "items": {"type": "string"}}},
            "required": ["id", "t", "nivel", "pre_propios", "pre_externos", "temas"]}}},
        "required": ["nombre", "icono", "grupo", "descripcion", "modulos"]}
    prompt = (
        f"Diseña el currículo COMPLETO del área/carrera «{nombre}». {descripcion}\n{texto_perfil(perfil)}\n\n"
        "Como el plan de estudios de una carrera universitaria de primer nivel más su frontera: 8-14 módulos que vayan "
        "del nivel 1 (Fundamentos) al 5 (Horizonte: estado del arte), pasando por 2 Intermedio, 3 Avanzado y 4 Experto. "
        "Cada módulo: id corto en minúsculas (snake_case), título, nivel, 4-7 temas con el formato 'Título|descripción corta', "
        "pre_propios (ids de módulos ANTERIORES de esta misma área) y pre_externos (módulos del catálogo existente que "
        "sean prerrequisito real; no repitas lo que el catálogo ya cubre: apóyate en él). icono = un emoji. "
        "Elige 'grupo' según la disciplina real (Ciencias básicas para biología, neurociencia, física, química o matemáticas; "
        "Ingenierías para sistemas, electrónica o robótica; Ciencias sociales para derecho, economía o política; Artes solo para artes). "
        "Todo en español. JSON compacto.\n\nCATÁLOGO EXISTENTE (ref = descripción):\n"
        + "\n".join(f"{r} = {d}" for r, d in catalogo))
    ctx.fase("Diseñando el currículo del área")
    r = ctx.chat([{"role": "system", "content": SISTEMA_BASE}, {"role": "user", "content": prompt}],
                 max_tokens=4500, temperatura=0.3, esquema=esquema)
    base_id = re.sub(r"[^a-z0-9]+", "_", nombre.lower().translate(str.maketrans("áéíóúñü", "aeiounu"))).strip("_")[:24] or "area"
    area_id, k = f"p_{base_id}", 1
    # El id es único en toda la Academia: si ese nombre ya es de OTRA persona, la mía lleva número (antes la reemplazaba)
    while (otra := fila("SELECT usuario FROM area_extra WHERE id=?", (area_id,))) and otra["usuario"] != usuario:
        k += 1
        area_id = f"p_{base_id}_{k}"
    ids = set()
    mods = []
    for m in sorted(r["modulos"], key=lambda m: m["nivel"]):
        mid = m["id"] if m["id"] not in ids else f"{m['id']}_{len(ids)}"
        pre = [p for p in m["pre_propios"] if p in ids] + [p for p in m["pre_externos"] if p in refs]
        ids.add(mid)
        mods.append({"id": mid, "t": m["t"], "nivel": m["nivel"], "pre": pre, "temas": m["temas"]})
    ctx.fase("Buscando recursos confiables")
    recursos = [{"t": x["titulo"], "u": x["url"]} for x in ia.buscar_web(f"{nombre} curso gratis universidad", n=8)
                if ia._confianza(x["url"]) > 1][:5]
    area = {"id": area_id, "nombre": r["nombre"] or nombre, "icono": (r["icono"] or "📘")[:2], "grupo": r["grupo"],
            "color": "#00a8a8", "descripcion": r["descripcion"], "usuario": usuario, "recursos": recursos, "modulos": mods}
    if not ejecutar("""INSERT INTO area_extra(id,usuario,datos,creado) VALUES(?,?,?,?) ON CONFLICT(id) DO UPDATE
                       SET datos=excluded.datos, creado=excluded.creado WHERE area_extra.usuario=excluded.usuario""",
                    (area_id, usuario, json.dumps(area, ensure_ascii=False), time.time())).rowcount:
        raise RuntimeError("otra persona acaba de crear un área con ese nombre: vuelve a intentarlo")
    return {"area": area_id}


# ---------------------------------------------- tareas de práctica (Repasar)
DIFICULTADES = {"basica": "básica (aplicar la idea directamente)",
                "intermedia": "intermedia (combinar 2 ideas, varios pasos)",
                "reto": "reto (problema abierto de ingeniería/negocios, como en un examen difícil o un trabajo real)"}


def texto_tarea(ejs):
    return "\n\n".join(f"**Ejercicio {i + 1}: {e['titulo']}**\n{e['enunciado']}\n\nSolución de referencia:\n{e['solucion']}"
                       for i, e in enumerate(ejs))


ESQUEMA_TAREA = {"type": "object", "properties": {
    "titulo": {"type": "string"},
    "ejercicios": {"type": "array", "minItems": 1, "maxItems": 8, "items": {"type": "object", "properties": {
        "titulo": {"type": "string"}, "enunciado": {"type": "string"},
        "pista": {"type": "string"}, "solucion": {"type": "string"}},
        "required": ["titulo", "enunciado", "pista", "solucion"]}}},
    "required": ["titulo", "ejercicios"]}


ESQUEMA_QUIZ_TAREA = {"type": "object", "properties": {
    "titulo": {"type": "string"},
    "ejercicios": {"type": "array", "minItems": 1, "maxItems": 15, "items": {"type": "object", "properties": {
        "pregunta": {"type": "string"},
        "opciones": {"type": "array", "minItems": 4, "maxItems": 4, "items": {"type": "string"}},
        "correcta": {"type": "integer", "minimum": 0, "maximum": 3},
        "explicacion": {"type": "string"}},
        "required": ["pregunta", "opciones", "correcta", "explicacion"]}}},
    "required": ["titulo", "ejercicios"]}


def crear_quiz_tarea(ctx, usuario, perfil, tid, dificultad, cantidad, enfoque):
    import random
    t, area, m = contexto_tema(tid, usuario)
    lec = fila("SELECT contenido FROM leccion WHERE usuario=? AND tema=?", (usuario, tid))
    previas = filas("SELECT ejercicios FROM tarea WHERE usuario=? AND tema=? AND tipo='quiz' ORDER BY id DESC LIMIT 4",
                    (usuario, tid))
    ya = [e.get("pregunta", "")[:140] for p in previas for e in json.loads(p["ejercicios"])][:40]
    fallos = filas("""SELECT t.frente FROM repaso r JOIN tarjeta t ON t.id=r.tarjeta WHERE r.usuario=? AND t.tema=?
                      AND r.nota=1 ORDER BY r.fecha DESC LIMIT 5""", (usuario, tid))
    prompt = (
        f"Crea un QUIZ de práctica de {cantidad} preguntas de opción múltiple sobre «{t['t']}» ({t['d']}) — "
        f"{area['nombre']} › {m['t']}.\nDificultad: {DIFICULTADES.get(dificultad, dificultad)}.\n{texto_perfil(perfil)}\n"
        + (f"Enfoque pedido por el estudiante: {enfoque}\n" if enfoque else "")
        + (f"Tarjetas que ha olvidado de este tema (refuérzalas): {'; '.join(f['frente'][:100] for f in fallos)}\n" if fallos else "")
        + (f"NO repitas estas preguntas de quizzes anteriores:\n- " + "\n- ".join(ya) + "\n" if ya else "")
        + "Preguntas de comprensión y aplicación (no de memoria literal), 4 opciones plausibles con errores típicos como "
        "distractores, la correcta en posiciones variadas, explicación de 1-2 frases. " + REGLA_OPCIONES + " Fórmulas en LaTeX corto entre $...$. "
        "titulo = nombre corto del quiz. JSON compacto."
        + (f"\n\nLECCIÓN DE REFERENCIA (extracto):\n{lec['contenido'][:12000]}" if lec else ""))
    ctx.fase(f"Creando el quiz: {t['t']}")
    r = ctx.chat([{"role": "system", "content": SISTEMA_BASE}, {"role": "user", "content": prompt}],
                 max_tokens=350 * cantidad + 400, temperatura=0.8, esquema=ESQUEMA_QUIZ_TAREA,
                 semilla=random.randint(1, 2 ** 31))
    tid_db = ejecutar("""INSERT INTO tarea(usuario,tema,area,titulo,dificultad,enfoque,ejercicios,creado,tipo)
                         VALUES(?,?,?,?,?,?,?,?,'quiz')""", (usuario, tid, t["area"], r["titulo"], dificultad, enfoque,
                                                             json.dumps(r["ejercicios"], ensure_ascii=False), time.time())).lastrowid
    return {"tarea": tid_db}


def crear_tarea(ctx, usuario, perfil, tid, dificultad, cantidad, enfoque, tipo="desarrollo"):
    if tipo == "quiz":
        return crear_quiz_tarea(ctx, usuario, perfil, tid, dificultad, cantidad, enfoque)
    t, area, m = contexto_tema(tid, usuario)
    lec = fila("SELECT contenido FROM leccion WHERE usuario=? AND tema=?", (usuario, tid))
    previas = filas("""SELECT ejercicios FROM tarea WHERE usuario=? AND tema=? AND IFNULL(tipo,'desarrollo')='desarrollo'
                       ORDER BY id DESC LIMIT 3""", (usuario, tid))
    ya = [e["titulo"] for p in previas for e in json.loads(p["ejercicios"])]
    falladas = filas("""SELECT evaluacion FROM entrega WHERE usuario=? AND tema=? AND puntaje < 70
                        ORDER BY id DESC LIMIT 3""", (usuario, tid))
    errores = [x for f in falladas for x in (json.loads(f["evaluacion"] or "{}").get("errores") or [])][:6]
    idioma = area.get("idioma")
    prompt = (
        f"Crea una TAREA DE PRÁCTICA de {cantidad} ejercicio(s) sobre «{t['t']}» ({t['d']}) — {area['nombre']} › {m['t']}.\n"
        f"Dificultad: {DIFICULTADES.get(dificultad, dificultad)}.\n{texto_perfil(perfil)}\n"
        + (f"Enfoque pedido por el estudiante: {enfoque}\n" if enfoque else "")
        + (f"Errores que cometió antes en este tema (diseña ejercicios que los ataquen): {'; '.join(errores)}\n" if errores else "")
        + (f"No repitas estos ejercicios ya hechos: {'; '.join(ya)}\n" if ya else "")
        + ("Es un idioma: ejercicios de traducción, completar, ordenar frases o redactar, con la solución en el idioma.\n" if idioma else
           "Ejercicios con datos concretos y realistas (ingeniería, mecatrónica, sistemas o negocios), que se resuelvan "
           "a mano o en papel; nada de preguntas de memoria.\n")
        + "Cada ejercicio: titulo corto, enunciado completo (con todos los datos), pista (sin dar la respuesta) y "
        "solucion paso a paso con el resultado final. Fórmulas en LaTeX corto entre $...$. JSON compacto.\n"
        + (f"\nLECCIÓN DE REFERENCIA (extracto):\n{lec['contenido'][:12000]}" if lec else ""))
    ctx.fase(f"Creando la tarea: {t['t']}")
    r = ctx.chat([{"role": "system", "content": SISTEMA_BASE}, {"role": "user", "content": prompt}],
                 max_tokens=900 * cantidad + 500, temperatura=0.6, esquema=ESQUEMA_TAREA)
    tid_db = ejecutar("""INSERT INTO tarea(usuario,tema,area,titulo,dificultad,enfoque,ejercicios,creado)
                         VALUES(?,?,?,?,?,?,?,?)""", (usuario, tid, t["area"], r["titulo"], dificultad, enfoque,
                                                      json.dumps(r["ejercicios"], ensure_ascii=False), time.time())).lastrowid
    return {"tarea": tid_db}

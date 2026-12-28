"""Control de calidad (QA) configurable para lecciones y preguntas de la Academia.

Tres niveles independientes y configurables:
1. Reglas puras sin IA (`qa_reglas`, activa por defecto): pista de longitud, fuentes vacías,
   fugas de prompt, esquema de quiz roto y recálculo aritmético de igualdades simples.
2. QA local (`qa_local`, apagado por defecto): segunda lectura con `lecciones.verificar_claves`
   (marca en `auditoria_pregunta`) y examinador ciego (`examinador_ciego`).
3. QA externo (`qa_externo`, apagado por defecto): revisión cruzada con `claude -p` / `agy -p`.
"""
import argparse
import json
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
if str(RAIZ / "app") not in sys.path:
    sys.path.insert(0, str(RAIZ / "app"))

import auditoria as aud  # noqa: E402
import config  # noqa: E402
import ia  # noqa: E402
import indice as idx  # noqa: E402
from base import ejecutar, fila, filas  # noqa: E402

RE_FUGA = re.compile(
    r"(?:por falta de fuentes en el prompt|como se pide en el prompt|en el prompt recibido|"
    r"seg[uú]n las instrucciones del prompt|como modelo de lenguaje|</?think>|as an ai\b|"
    r"i cannot fulfill this request)",
    re.I,
)
RE_IGUALDAD = re.compile(
    r"(?<![A-Za-z0-9_\\.,{^])(\d+(?:[.,]\d+)*)\s*([+\-×x*\/÷]|\\times|\\cdot)\s*(\d+(?:[.,]\d+)*)\s*=\s*(\d+(?:[.,]\d+)*)(?![A-Za-z0-9_.,}])"
)
_EXT_SEMAPHORES = {}
_EXT_LOCK = threading.Lock()


def iniciar():
    ejecutar("""CREATE TABLE IF NOT EXISTS calidad_hallazgo (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        usuario TEXT NOT NULL,
        tema TEXT NOT NULL,
        tipo TEXT NOT NULL,
        gravedad TEXT NOT NULL,
        detalle TEXT NOT NULL,
        pregunta INTEGER,
        autor TEXT NOT NULL,
        fecha REAL NOT NULL)""")
    ejecutar("CREATE INDEX IF NOT EXISTS calidad_hallazgo_ut ON calidad_hallazgo(usuario, tema)")


def _detectar_sep_decimal(expr):
    """Infiere el separador decimal del contexto cuando hay 0.x o 1-2/4+ decimales inequívocos."""
    if re.search(r"\b0\.\d+|\d+\.\d{1,2}(?!\d)|\d+\.\d{4,}", expr):
        return "."
    if re.search(r"\b0,\d+|\d+,\d{1,2}(?!\d)|\d+,\d{4,}", expr):
        return ","
    return None


def _parse_num(s, sep_dec=None):
    """Convierte número en formato es-CO (punto miles, coma decimal) o en-US a (float, decimales)."""
    s = s.strip()
    if "." in s and "," in s:
        norm = s.replace(".", "").replace(",", ".") if s.rfind(",") > s.rfind(".") else s.replace(",", "")
    elif re.fullmatch(r"[1-9]\d{0,2}(?:\.\d{3})+", s) and sep_dec != ".":
        norm = s.replace(".", "")
    elif re.fullmatch(r"[1-9]\d{0,2}(?:,\d{3})+", s) and (sep_dec == "." or s.count(",") >= 2):
        norm = s.replace(",", "")
    elif "," in s:
        norm = s.replace(",", ".")
    else:
        norm = s
    dec = len(norm.split(".")[1]) if "." in norm else 0
    return float(norm), dec


def recalcular(texto):
    """Busca igualdades simples `a OP b = c` en el texto y reporta discrepancias numéricas reales."""
    hallazgos = []
    txt = re.sub(r"(?<=\d)\{,\}(?=\d)", ",", str(texto or ""))
    txt = re.sub(r"(?<=\d)(?:\\,|[\u202f\u00a0])(?=\d{3}\b)", "", txt)
    for m in RE_IGUALDAD.finditer(txt):
        # Ignorar si forma parte de una cadena de operaciones (ej. 1 + 2 + 3 = 6 o 0.1 * 3500 + 100 = 350 + 100)
        pre = txt[:m.start()].rstrip()
        if pre and (pre[-1] in "+-×x*/÷^=(" or pre.endswith(("\\times", "\\cdot"))):
            continue
        cola = txt[m.end():]
        post = cola.lstrip()
        if post and (post[0] in "+-×*/÷^" or post.startswith(("\\times", "\\cdot"))):
            continue
        op = m.group(2)
        if op == "x" and not re.search(r"\s+x\s+", m.group(0)):
            continue
        sep_dec = _detectar_sep_decimal(m.group(0))
        es_pct = bool(re.match(r"^(?:\s|\\[, ;])*(?:\\?%|por\s*ciento\b)", cola, re.I))
        seps_probar = [sep_dec] if sep_dec else [None, "."]
        ok_en_alguno = False
        r_ref = None
        for sp in seps_probar:
            try:
                a, _ = _parse_num(m.group(1), sp)
                b, _ = _parse_num(m.group(3), sp)
                c, dec = _parse_num(m.group(4), sp)
            except ValueError:
                continue
            if op == "+":
                r = a + b
            elif op == "-":
                r = a - b
            elif op in ("×", "x", "*", "\\times", "\\cdot"):
                r = a * b
            else:
                if b == 0:
                    r_ref = None
                    break
                r = a / b
            candidatos_r = [r, r * 100] if es_pct else [r]
            tol = max(0.01 * abs(c), 0.5 * (10 ** (-dec)))
            if r_ref is None:
                r_ref = r
            if any(abs(cand - c) <= tol for cand in candidatos_r):
                ok_en_alguno = True
                break
        if r_ref is not None and not ok_en_alguno:
            r_txt = str(int(r_ref)) if abs(r_ref - round(r_ref)) < 1e-9 else f"{r_ref:.4g}"
            hallazgos.append({
                "tipo": "cuenta_mal",
                "gravedad": "alta",
                "detalle": f"{m.group(1)} {op} {m.group(3)} = {m.group(4)} (da {r_txt})",
                "pregunta": None,
            })
    return hallazgos


def reglas(leccion):
    """Aplica las reglas automáticas sin IA sobre un dict de lección (`contenido`, `ejercicios`, `fuentes`)."""
    out = []
    contenido = str(leccion.get("contenido") or "")
    m_fuga = RE_FUGA.search(contenido)
    if m_fuga:
        out.append({
            "tipo": "fuga_prompt",
            "gravedad": "alta",
            "detalle": f"Posible texto interno filtrado: «{m_fuga.group(0)}»",
            "pregunta": None,
        })

    if not leccion.get("idioma"):
        try:
            fs = json.loads(leccion.get("fuentes") or "[]")
        except (TypeError, ValueError):
            fs = []
        if not isinstance(fs, list) or not fs:
            out.append({
                "tipo": "sin_fuentes",
                "gravedad": "media",
                "detalle": "La lección no tiene fuentes registradas.",
                "pregunta": None,
            })

    ej_raw = leccion.get("ejercicios")
    try:
        ej = json.loads(ej_raw) if isinstance(ej_raw, str) else ej_raw
    except (TypeError, ValueError):
        ej = None
        out.append({
            "tipo": "esquema_roto",
            "gravedad": "alta",
            "detalle": "El JSON de ejercicios no es legible.",
            "pregunta": None,
        })
    if ej is not None:
        if not isinstance(ej, dict) or not isinstance(ej.get("quiz"), list):
            out.append({
                "tipo": "esquema_roto",
                "gravedad": "alta",
                "detalle": "Falta la lista de preguntas del quiz en ejercicios.",
                "pregunta": None,
            })
        else:
            for i, q in enumerate(ej["quiz"]):
                if not isinstance(q, dict):
                    out.append({"tipo": "esquema_roto", "gravedad": "alta",
                                "detalle": f"Pregunta {i + 1} con formato inválido.", "pregunta": i})
                    continue
                if q.get("tipo", "opcion") == "opcion":
                    ops = q.get("opciones") or []
                    c = q.get("correcta")
                    norm_ops = [str(o).strip().lower() for o in ops if str(o).strip()]
                    if len(ops) != 4 or len(set(norm_ops)) != 4 or not isinstance(c, int) or isinstance(c, bool) or not (0 <= c < 4):
                        out.append({
                            "tipo": "esquema_roto",
                            "gravedad": "alta",
                            "detalle": f"Pregunta {i + 1} sin 4 opciones distintas o clave fuera de rango.",
                            "pregunta": i,
                        })
                    elif idx.pista(ops, c) > idx.PISTA_MAX:
                        out.append({
                            "tipo": "pista_larga",
                            "gravedad": "media",
                            "detalle": f"Pregunta {i + 1}: la opción correcta es demasiado larga (pista {idx.pista(ops, c)}).",
                            "pregunta": i,
                        })

    out.extend(recalcular(contenido))
    return out


def guardar(usuario, tema, lista, autor):
    """Reemplaza los hallazgos previos de `(usuario, tema, autor)` por `lista`."""
    iniciar()
    ejecutar("DELETE FROM calidad_hallazgo WHERE usuario=? AND tema=? AND autor=?", (usuario, tema, autor))
    ahora = time.time()
    n = 0
    for h in lista or []:
        tipo = str(h.get("tipo") or "otro")[:40]
        grav = h.get("gravedad") if h.get("gravedad") in ("alta", "media", "baja") else "media"
        det = str(h.get("detalle") or "")[:400]
        preg = h.get("pregunta")
        preg_i = int(preg) if isinstance(preg, int) and not isinstance(preg, bool) else None
        ejecutar(
            """INSERT INTO calidad_hallazgo(usuario,tema,tipo,gravedad,detalle,pregunta,autor,fecha)
               VALUES(?,?,?,?,?,?,?,?)""",
            (usuario, tema, tipo, grav, det, preg_i, str(autor)[:40], ahora),
        )
        n += 1
    return n


def hallazgos(usuario, tema=None):
    iniciar()
    sql = "SELECT tema, tipo, gravedad, detalle, pregunta, autor, fecha FROM calidad_hallazgo WHERE usuario=?"
    args = [usuario]
    if tema:
        sql += " AND tema=?"
        args.append(tema)
    sql += " ORDER BY CASE gravedad WHEN 'alta' THEN 0 WHEN 'media' THEN 1 ELSE 2 END, fecha DESC"
    return [dict(r) for r in filas(sql, tuple(args))]


def revisar_reglas(usuario, tema):
    """Ejecuta `reglas()` sobre la lección guardada de `(usuario, tema)` y persiste bajo `qa-reglas`."""
    import curriculo as cur
    lecc = fila("SELECT tema, contenido, ejercicios, fuentes FROM leccion WHERE usuario=? AND tema=?", (usuario, tema))
    if not lecc:
        return 0
    t = cur.tema(tema, usuario)
    idioma = bool(t and (cur.areas(usuario).get(t["area"]) or {}).get("idioma"))
    hs = reglas({**dict(lecc), "idioma": idioma})
    return guardar(usuario, tema, hs, "qa-reglas")


def examinador_ciego(ctx, titulo, preguntas):
    """Contesta preguntas de opción sin la lección (temperatura 0); si acierta y tiene pista > 1.0, marca `adivinable`."""
    if not ctx or not preguntas:
        return []
    esquema_r = {"type": "object", "properties": {"respuesta": {"type": "integer", "minimum": 0, "maximum": 3}},
                 "required": ["respuesta"]}
    out = []
    for i, q in enumerate(preguntas):
        if q.get("tipo", "opcion") != "opcion" or len(q.get("opciones") or []) != 4:
            continue
        c = q.get("correcta")
        if not isinstance(c, int) or not (0 <= c < 4):
            continue
        ops = "\n".join(f"{k}. {o}" for k, o in enumerate(q["opciones"]))
        try:
            r = ctx.chat(
                [{"role": "system", "content": "Responde solo el índice (0-3) de la única opción correcta."},
                 {"role": "user", "content": f"Tema: {titulo}\n\n{q.get('pregunta', '')}\n\n{ops}"}],
                max_tokens=120, temperatura=0.0, esquema=esquema_r, mostrar=False,
            )
            if r.get("respuesta") == c and idx.pista(q["opciones"], c) > 1.0:
                out.append({
                    "tipo": "adivinable",
                    "gravedad": "media",
                    "detalle": f"Pregunta {i + 1} adivinable sin leer la lección (pista {idx.pista(q['opciones'], c)}).",
                    "pregunta": i,
                })
        except Exception:
            continue
    return out


def qa_local(ctx, usuario, tema):
    """QA local: verifica claves en modo ciego (registra dudosas en auditoría) y busca preguntas adivinables."""
    import curriculo as cur
    import lecciones as lec
    lecc = fila("SELECT ejercicios FROM leccion WHERE usuario=? AND tema=?", (usuario, tema))
    t = cur.tema(tema, usuario)
    if not lecc or not t or not lecc["ejercicios"]:
        return 0
    try:
        quiz = (json.loads(lecc["ejercicios"]) or {}).get("quiz") or []
    except (TypeError, ValueError):
        return 0
    opcion_qs = [q for q in quiz if q.get("tipo", "opcion") == "opcion" and len(q.get("opciones") or []) == 4]
    if not opcion_qs:
        return 0
    confirmadas = lec.verificar_claves(ctx, t["t"], opcion_qs, minimo=0)
    conf_set = {q.get("pregunta") for q in confirmadas}
    for q in opcion_qs:
        if q.get("pregunta") not in conf_set:
            aud.guardar(usuario, {
                "tema": tema,
                "fuente": "quiz",
                "pregunta": q.get("pregunta", ""),
                "opciones": q.get("opciones", []),
                "veredicto": "ambigua",
                "nota": "No confirmada en segunda lectura ciega (qa-local).",
            }, autor="qa-local")
    hs = examinador_ciego(ctx, t["t"], quiz)
    return guardar(usuario, tema, hs, "qa-local")


def revisar_externo(usuario, tema, cmd="claude", timeout=600):
    """Ejecuta un revisor externo (`claude -p` / `agy -p`) sobre el texto técnico de la lección."""
    if cmd not in ("claude", "agy"):
        raise ValueError("comando externo no permitido")
    lecc = fila("SELECT contenido, ejercicios FROM leccion WHERE usuario=? AND tema=?", (usuario, tema))
    if not lecc:
        return 0
    prompt = (
        "Revisa esta lección educativa técnica y su quiz en JSON. Busca errores de hecho, cálculos equivocados, "
        "analogías invertidas o claves de quiz incorrectas. Responde ÚNICAMENTE JSON válido con la forma: "
        '{"hallazgos": [{"tipo": "error_hecho|cuenta_mal|clave_mal|fuga_prompt|otro", '
        '"gravedad": "alta|media|baja", "detalle": "...", "pregunta": null o índice 0-based}]}.\n\n'
        f"CONTENIDO:\n{str(lecc['contenido'] or '')[:16000]}\n\nEJERCICIOS:\n{str(lecc['ejercicios'] or '')[:5000]}"
    )
    autor = f"qa-{cmd}"
    try:
        res = subprocess.run([cmd, "-p", prompt], capture_output=True, text=True, timeout=timeout)
        txt = (res.stdout or "").strip()
        if res.returncode != 0 or not txt:
            raise ValueError(res.stderr or "salida vacía")
        dato = ia.parsear_json(txt)
        hs = dato.get("hallazgos")
        if not isinstance(hs, list):
            raise ValueError("sin lista hallazgos")
        return guardar(usuario, tema, hs, autor)
    except Exception:
        guardar(usuario, tema, [{
            "tipo": "qa_no_disponible",
            "gravedad": "baja",
            "detalle": f"Revisor externo «{cmd}» no disponible o no devolvió JSON válido.",
            "pregunta": None,
        }], autor)
        return 0


def encolar_externo(usuario, tema):
    """Lanza `revisar_externo` en hilo propio limitado por `qa_externo` (0 = apagado)."""
    try:
        n = max(0, min(4, int(config.C.get("qa_externo") or 0)))
    except (TypeError, ValueError):
        n = 0
    if n <= 0:
        return None
    cmd = config.C.get("qa_externo_cmd") or "claude"
    if cmd not in ("claude", "agy"):
        cmd = "claude"
    with _EXT_LOCK:
        sem = _EXT_SEMAPHORES.get(n)
        if sem is None:
            sem = threading.Semaphore(n)
            _EXT_SEMAPHORES[n] = sem

    def correr():
        with sem:
            revisar_externo(usuario, tema, cmd=cmd)

    th = threading.Thread(target=correr, daemon=True, name=f"qa-ext-{tema[:20]}")
    th.start()
    return th


def revisar_todo(usuario):
    """Pasa `revisar_reglas` por todas las lecciones completas del usuario y devuelve un resumen."""
    iniciar()
    temas = [r["tema"] for r in filas("SELECT tema FROM leccion WHERE usuario=? AND completa!=0", (usuario,))]
    total_h = 0
    por_tipo = {}
    con_hallazgos = 0
    for tid in temas:
        n = revisar_reglas(usuario, tid)
        if n:
            con_hallazgos += 1
            total_h += n
    for h in hallazgos(usuario):
        por_tipo[h["tipo"]] = por_tipo.get(h["tipo"], 0) + 1
    return {"lecciones": len(temas), "con_hallazgos": con_hallazgos, "total_hallazgos": total_h, "por_tipo": por_tipo}


if __name__ == "__main__":
    base_mod = __import__("base")
    base_mod.iniciar()
    iniciar()
    parser = argparse.ArgumentParser(description="Control de calidad de lecciones de la Academia")
    parser.add_argument("--revisar-todo", metavar="USUARIO", help="Revisa con reglas todas las lecciones del usuario")
    args = parser.parse_args()
    if args.revisar_todo:
        print(json.dumps(revisar_todo(args.revisar_todo), ensure_ascii=False, indent=2))

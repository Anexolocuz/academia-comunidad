/* Academia — vista «Hoy»: qué toca ahora, la sesión del día y «Tu camino a la frontera».
   En el mapa, lo llena que está cada barra es lo dominado y lo vivo del color es la actividad de 14 días. Los colores salen
   siempre del tema que eligió la persona. */
"use strict";

/* ---------- actividad: cuatro grados por días distintos con estudio (no por minutos: no premia los atracones) ---------- */
const RITMO = ["En pausa", "Ritmo suave", "Ritmo constante", "Muy activa"];
const gradoDe = (dias) => (dias >= 7 ? 3 : dias >= 4 ? 2 : dias >= 1 ? 1 : 0);
const MAPA_MAX = 8;
const nivelesDe = (a, hoyDe) => [1, 2, 3, 4, 5].map((n) => {
  const ts = a.modulos.filter((m) => m.nivel === n).flatMap((m) => m.temas);
  return { d: ts.length ? Math.round(100 * ts.reduce((s, t) => s + t.dominio, 0) / ts.length) : 0, hoy: ts.some((t) => hoyDe.has(t.id)) };
});
/* Lo que subió desde la última visita: la barra crece una vez y una frase lo dice; si nada subió, no dice nada. La
   comparación dura toda la sesión, para que un refresco automático no borre la frase. */
const AVANCE = { clave: "", antes: {}, crece: false };
function desdeUltimaVez(areas) {
  const clave = "academia.mapa." + (E.yo?.usuario || ""), ahora = Object.fromEntries(areas.map((a) => [a.id, nivelesDe(a, new Set()).map((n) => n.d)]));
  AVANCE.crece = AVANCE.clave !== clave;
  if (AVANCE.crece) { AVANCE.clave = clave; try { AVANCE.antes = JSON.parse(leerLS(clave)) || {}; } catch (e) { AVANCE.antes = {}; } }
  escribirLS(clave, JSON.stringify(ahora));
  const subio = areas.filter((a) => AVANCE.antes[a.id] && ahora[a.id].some((n, i) => n > AVANCE.antes[a.id][i]));
  return subio.length ? `Desde tu última visita subiste en ${subio.map((a) => esc(a.nombre)).join(" y ")}.` : "";
}
function detalleArea(a) {
  const ts = a.modulos.flatMap((m) => m.temas), dom = ts.filter((t) => t.dominio >= 0.8).length, mem = ts.filter((t) => t.memoria != null);
  const m = mem.length ? Math.round(100 * mem.reduce((s, t) => s + t.memoria, 0) / mem.length) : null;
  const dias = a.dias14 == null ? "" : a.dias14 ? `Estudiaste ${a.dias14} de los últimos 14 días. ` : "Sin estudio en 14 días; tu avance sigue guardado. ";
  return `<b>${esc(a.nombre)}.</b> ${dias}Dominas ${dom} de ${ts.length} temas${m != null ? ` y hoy recordarías cerca del ${m} %` : ""}. <a href="#/ruta/${esc(encodeURIComponent(a.id))}">Abrir ruta</a>`;
}
async function mapaHoy(zona, d, yo) {
  if (!zona) return;
  let areas;
  try { areas = (await api("mapa")).areas.filter((a) => esActiva(a, yo)); }
  catch (e) { zona.innerHTML = `<h2>Tu camino a la frontera</h2><p class="suave">No se pudo cargar el mapa. <a href="#/ruta">Abrir tu ruta</a></p>`; return; }
  if (!zona.isConnected) return;   // ya se fue a otra vista
  if (!areas.length) {
    zona.innerHTML = `<h2>Tu camino a la frontera</h2><p>Crea una meta y cada área aparecerá aquí, de la base a la frontera.</p><button class="btn" onclick="ir('objetivos')">Crear mi primera meta</button>`;
    return;
  }
  const hoyDe = new Set(d.temas.map((t) => t.id)), conHoy = (a) => a.modulos.some((m) => m.temas.some((t) => hoyDe.has(t.id)));
  areas.sort((a, b) => conHoy(b) - conHoy(a) || (yo.prioridad?.[b.id] ?? 0) - (yo.prioridad?.[a.id] ?? 0));
  const frase = desdeUltimaVez(areas), conRitmo = areas.every((a) => a.dias14 != null);   // servidor sin actualizar: no se inventa el ritmo
  const fila = (a) => {
    const g = conRitmo ? gradoDe(a.dias14) : 3, ns = nivelesDe(a, hoyDe), antes = AVANCE.crece ? AVANCE.antes[a.id] : null, pct = Math.round(a.dominio * 100);
    return `<button type="button" class="hy-area g${g}" data-area="${esc(a.id)}" aria-pressed="false" aria-label="${esc(a.nombre)}: ${pct} % dominado${conRitmo ? ", " + RITMO[g].toLowerCase() : ""}${ns.some((n) => n.hoy) ? ", con tema de hoy" : ""}">
      <span class="hy-dat"><span class="hy-nom">${esc(a.nombre)}</span>${conRitmo ? `<small>${RITMO[g]}</small>` : ""}<b>${pct}%</b></span>
      <span class="hy-pila">${ns.map((n, i) => `<i class="${n.hoy ? "con-hoy" : ""}" style="--d:${n.d}%;--a:${antes?.[i] ?? n.d}%"></i>`).join("")}</span></button>`;
  };
  const pintar = (todas) => {
    zona.innerHTML = `<h2>Tu camino a la frontera</h2><div class="hy-ejes" aria-hidden="true"><span>Base</span><span>Frontera</span></div>
      <div class="hy-filas ${AVANCE.crece ? "crece" : ""}">${(todas ? areas : areas.slice(0, MAPA_MAX)).map(fila).join("")}</div>
      ${!todas && areas.length > MAPA_MAX ? `<button type="button" class="btn peq fantasma" id="hyTodas">Ver todas (${areas.length})</button>` : ""}
      <p class="hy-det" aria-live="polite">${frase || "Toca un área para ver cómo va."}</p>
      <p class="hy-ley">${conRitmo ? `<span><i class="g3"></i><i class="g2"></i><i class="g1"></i><i class="g0"></i> Más a menos actividad</span>` : ""}<span><i class="con-hoy"></i> Tema de hoy</span></p>`;
    $$("[data-area]", zona).forEach((b) => (b.onclick = () => {
      $$("[data-area]", zona).forEach((x) => x.setAttribute("aria-pressed", x === b));
      $(".hy-det", zona).innerHTML = detalleArea(areas.find((a) => a.id === b.dataset.area));
    }));
    if ($("#hyTodas")) $("#hyTodas").onclick = () => { AVANCE.crece = false; pintar(true); $("[data-area]", zona).focus(); };
  };
  pintar(false);
}

/* ---------- primer uso: tres pantallas cortas, dentro de Hoy ---------- */
function guiaInicio(caja, yo) {
  if (!caja) return;
  const pasos = [
    [`De la base a la frontera`, `<p>Cada día verás aquí <b>una sola cosa para empezar</b> y tu sesión en orden. «Tu camino a la frontera» muestra cuánto dominas de cada área.</p>`],
    [`¿Cuánto tiempo tienes al día?`, `<p>Tu plan se arma con ese tiempo. Puedes cambiarlo cuando quieras en Ajustes.</p>
      <div class="hy-opc">${[15, 30, 45, 60, 90].map((m) => `<button type="button" class="chip ${(yo.perfil.minutos_dia || 60) === m ? "activo" : ""}" data-min="${m}">${m} min</button>`).join("")}</div>`],
    [`¿Qué quieres aprender?`, `<p>Escribe tu primera meta y la IA arma las áreas y los temas que necesitas. Si además le cuentas quién eres, lo adapta mejor a ti.</p>
      <div class="fila"><button type="button" class="btn pri" onclick="ir('objetivos')">Crear una meta</button><button type="button" class="btn" onclick="ir('ajustes')">Mi perfil</button></div>`],
  ];
  const pintar = (i, foco) => {
    E.guia = i;
    caja.innerHTML = `<p class="suave peq">Primeros pasos · ${i + 1} de ${pasos.length}</p><h2 tabindex="-1">${pasos[i][0]}</h2>${pasos[i][1]}
      <div class="fila hy-guia-pie">${i ? `<button type="button" class="btn" data-ir-paso="${i - 1}">Atrás</button>` : ""}${i < pasos.length - 1 ? `<button type="button" class="btn pri" data-ir-paso="${i + 1}">Siguiente</button>` : ""}</div>`;
    $$("[data-ir-paso]", caja).forEach((b) => (b.onclick = () => pintar(+b.dataset.irPaso, true)));
    $$("[data-min]", caja).forEach((b) => (b.onclick = async () => {
      try { await api("perfil", { minutos_dia: +b.dataset.min }); yo.perfil.minutos_dia = +b.dataset.min; aviso(`Tu plan será de ${b.dataset.min} min al día`); $$("[data-min]", caja).forEach((x) => x.classList.toggle("activo", x === b)); }
      catch (e) { aviso(e.message); }
    }));
    if (foco) $("h2", caja).focus();
  };
  pintar(Math.min(E.guia || 0, pasos.length - 1));
}

/* ---------- la vista ---------- */
const detalleTema = (t) => [t.tipo === "recuperar" ? (t.motivo ? "Reforzar: " + t.motivo : "Para recuperar: lo olvidaste") : t.tipo === "extra" ? "Extra" : "", t.d].filter(Boolean).map(esc).join(" · ");
const estadoTema = (t) => (t.hecho ? "Hecho" : t.lista ? "Lección lista" : t.preparando ? "Preparándose…" : "Se prepara al abrir");
function listaHoy(d) {
  const porRepasar = d.repaso.vencidas + d.repaso.nuevas;
  const repaso = porRepasar ? `<li><a href="#/repasar"><span class="hy-que"><small>Memoria</small><b>Repasar ${porRepasar} ${porRepasar === 1 ? "tarjeta" : "tarjetas"}</b><small>${d.repaso.vencidas} pendientes y ${d.repaso.nuevas} nuevas</small></span><span class="hy-como">Lista</span></a></li>` : "";
  const temas = d.temas.map((t) => `<li class="${t.hecho ? "hecho" : ""}"><a href="#/tema/${esc(encodeURIComponent(t.id))}"><span class="hy-que"><small>${esc(t.area)} › ${esc(t.modulo)}</small><b>${esc(t.t)}</b><small>${detalleTema(t)}</small></span>
    <span class="hy-como">${esc(t.nivel_nombre)}<span class="hy-sep"> · </span><span>${estadoTema(t)}</span></span></a></li>`).join("");
  return repaso || temas ? `<ol class="hy-orden">${repaso}${temas}</ol>` : "";
}

VISTAS.hoy = async () => {
  const [yo, d] = await Promise.all([api("yo"), api("hoy")]);
  if (rutaActual() !== "hoy") return;   // se fue a otra vista mientras cargaba
  E.yo = yo; E.misAreas = yo.areas ? new Set(yo.areas) : null;
  const sig = d.siguiente, hechos = d.temas.filter((t) => t.hecho).length;
  const fecha = new Date().toLocaleDateString(LOC, { weekday: "long", day: "numeric", month: "long" });
  const hayPulso = !d.pulso_hecho && d.hay_tarjetas, pulsoEsElPaso = hayPulso && sig?.ir === "pulso";
  const sinAreas = !(yo.areas || []).length && !d.temas.length;
  const verPaso = sig && (d.configurado || sig.ir !== "objetivos");   // crear la primera meta ya lo propone la guía
  vista.innerHTML = `
    <header class="hy-dia"><h1>${esc(fecha)}</h1>
      <p>${yo.perfil.nombre ? `Hola, ${esc(yo.perfil.nombre)} · ` : ""}${d.minutos_hoy} de ${d.meta_minutos} min · ${hechos} de ${d.temas.length} ${d.temas.length === 1 ? "tema" : "temas"} · ${d.lecciones_hoy} ${d.lecciones_hoy === 1 ? "lección" : "lecciones"}</p></header>
    ${verPaso ? `<section class="hy-paso" aria-label="Tu siguiente paso"><div><h2>${esc(sig.titulo)}</h2><p>${esc(sig.por_que)}</p></div>${sig.ir ? `<button type="button" class="btn" id="sigPaso">Empezar</button>` : ""}</section>` : ""}
    ${!d.configurado ? `<section class="hy-guia" id="hyGuia" aria-label="Primeros pasos"></section>` : ""}
    <div class="hy-dos"><div class="hy-cuerpo">
    ${hayPulso ? `<div class="tarjeta" id="pulsoCaja" ${pulsoEsElPaso ? "hidden" : ""}><div class="fila entre" id="pulsoCab"><div><b>Pulso diario</b>
      <div class="suave peq">1-2 min · 5 tarjetas: lo de los últimos días (corto plazo) y lo más antiguo (largo plazo).</div></div>
      <button class="btn pri" id="pulsoBtn">Empezar</button></div><div id="pulsoZona"></div></div>` : ""}
    ${typeof sesionCortaHtml === "function" ? sesionCortaHtml(d) : ""}
    ${d.pruebas_listas ? `<a class="tarjeta hy-enlace" href="#/pruebas"><b>Tienes ${d.pruebas_listas} prueba(s) de nivel lista(s)</b><span class="suave peq">Se guardaron: retómalas donde ibas.</span></a>` : ""}
    ${d.chequeo ? `<a class="tarjeta hy-enlace" href="#/chequeo/${esc(d.chequeo.id)}"><b>Tu chequeo semanal está listo</b><span class="suave peq">10-15 min: descubre qué recuerdas y qué olvidaste de lo que estudiaste.</span></a>` : ""}
    <div class="fila entre"><h2>Tu sesión de hoy</h2>${d.temas.length ? `<span class="suave peq">${hechos}/${d.temas.length} hechos</span>` : ""}</div>
    ${d.temas.length && hechos === d.temas.length ? `<div class="tarjeta"><b>Terminaste lo de hoy.</b> Si te sobra energía, agrega otra sesión; si no, descansa: dormir también consolida lo aprendido.</div>` : ""}
    <div id="temasHoy">${listaHoy(d)}${d.temas.length ? "" : `<p class="vacio">${(yo.areas || []).length ? "No hay temas abiertos con las prioridades actuales. Sube alguna área en <a href='#/ajustes'>Ajustes</a>." : SIN_AREAS}</p>`}</div>
    <div class="fila" style="margin-bottom:.8rem" ${sinAreas ? "hidden" : ""}>
      ${d.temas.some((t) => !t.lista && !t.preparando) ? `<button class="btn" id="prepTodo">Preparar ya todas las lecciones de hoy</button>` : ""}
      <button class="btn" id="extraSesion">Otra sesión (+3 temas)</button>
      <button class="btn fantasma" id="extraDia">Adelantar un día (+${d.adaptacion.base})</button></div>
    <p class="suave peq" ${sinAreas ? "hidden" : ""}>Elegidas intercalando áreas según tu prioridad, lo que hace más tiempo no tocas, tus objetivos y tus datos (lo olvidado va primero). Se preparan solas a la hora de la actualización diaria.</p>
    </div><aside class="hy-lado" aria-label="Tu avance">
    <section class="hy-camino" id="hoyMapa"><h2>Tu camino a la frontera</h2><p class="vacio"><span class="cargando"></span></p></section>
    <div id="hoyIndice"></div>
    ${d.adaptacion.ajustes.length ? `<details class="tarjeta" open><summary><b>Hoy se adapta a ti</b> <span class="suave peq">(según tus datos)</span></summary>
      <ul class="consejos">${d.adaptacion.ajustes.map((a) => `<li>${esc(a)}</li>`).join("")}</ul></details>` : ""}
    <a class="tarjeta hy-enlace" href="#/horizonte"><b>Tu horizonte</b><span class="suave peq">Cuánto te falta para cada nivel a tu ritmo real, y cuánto antes llegas si te enfocas.</span></a>
    ${d.objetivos.length ? `<h2>Objetivos</h2>${d.objetivos.map((o) => `
      <a class="tarjeta hy-enlace" href="#/objetivos/${esc(o.id)}"><span class="fila entre"><b>${esc(o.titulo)}</b><span>${Math.round(o.progreso * 100)}%</span></span>
      <span class="barra-prog"><i style="width:${o.progreso * 100}%"></i></span></a>`).join("")}` : ""}
    <details class="tarjeta"><summary><b>Bloque de concentración</b></summary><div class="reloj" id="reloj">25:00</div>
      <div class="fila" style="justify-content:center"><button class="btn" id="pomo25">Enfoque 25</button><button class="btn" id="pomo50">Profundo 50</button><button class="btn fantasma" id="pomoParar">Parar</button></div>
      <p class="suave peq" style="text-align:center;margin:.5rem 0 0">Teléfono boca abajo, una sola tarea. Al terminar: 5 min de descanso real (sin pantalla).</p></details>
    <div id="hoyAcciones"></div>
    ${d.noticias.length ? `<h2>Lo más importante hoy</h2>${d.noticias.map(tarjetaNoticia).join("")}
      <button class="btn fantasma" onclick="ir('noticias')">Ver todas las noticias</button>` : ""}
    </aside></div>`;
  guiaInicio($("#hyGuia"), yo);
  mapaHoy($("#hoyMapa"), d, yo);   // sin esperar: si el mapa tarda o falla, Hoy ya sirve
  if (typeof indiceHoy === "function") indiceHoy($("#hoyIndice"));   // web/indice.js
  if (typeof acHoy === "function") acHoy($("#hoyAcciones"));   // web/acciones.js (lo guardado, sin esperar a internet)
  pomodoro(d.adaptacion.bloque);

  const pulso = async () => {
    $("#pulsoCaja").hidden = false; $("#pulsoBtn")?.remove(); if (pulsoEsElPaso) $("#pulsoCab").hidden = true;
    const zona = $("#pulsoZona"); zona.innerHTML = `<span class="cargando"></span>`;
    try {
      const p = await api("pulso?n=5");
      miniRepaso(zona, p.tarjetas, "pulso", async (bien, total) => {
        await api("pulso", { bien, total, modo: "diario" });
        zona.innerHTML = `<p><b>${bien}/${total}</b> recordadas. ${bien / total >= 0.8 ? "Memoria en forma." : "Lo fallado ya volvió a tu repaso y entra en el plan de recuperación."}</p>`;
      });
      $("#miniVer")?.focus();
    } catch (e) { zona.innerHTML = `<p>No se pudo abrir el pulso: ${esc(e.message)}</p>`; }
  };
  if ($("#pulsoBtn")) $("#pulsoBtn").onclick = pulso;
  if ($("#sigPaso")) $("#sigPaso").onclick = () => { if (pulsoEsElPaso) { $("#sigPaso").remove(); pulso(); } else ir(sig.ir); };
  if ($("#prepTodo")) $("#prepTodo").onclick = async () => { const r = await api("hoy/preparar", {}); aviso(`${r.encoladas} lecciones en preparación (cada una tarda ~6 min)`); enrutar(); };
  const extra = async (cantidad) => { const r = await api("hoy/extra", { cantidad }); aviso(r.agregados ? `${r.agregados} temas agregados; se están preparando` : "No hay más temas abiertos ahora"); enrutar(); };
  $("#extraSesion").onclick = () => extra(3);
  $("#extraDia").onclick = () => extra(d.adaptacion.base);
};

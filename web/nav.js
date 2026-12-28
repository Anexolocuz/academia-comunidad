/* Academia — navegación. Cinco secciones que contienen todas las vistas: barra lateral en el PC; en el celular, barra
   inferior que abre una hoja con las vistas de la sección. Una vista nueva se añade aquí (lo exige pruebas/unidad_apariencia.py). */
"use strict";
const SECCIONES = [
  { id: "hoy", t: "Hoy", vistas: [["hoy", "Hoy"]] },
  { id: "aprender", t: "Aprender", vistas: [["ruta", "Ruta"], ["repasar", "Repasar"], ["reto", "Reto"], ["objetivos", "Metas"], ["cuaderno", "Cuaderno"], ["tutor", "Tutor"], ["tareas", "Tareas"], ["pruebas", "Pruebas de nivel"]], dentro: ["tema", "tarea", "paper"] },
  { id: "noticias", t: "Noticias", vistas: [["noticias", "Noticias"], ["acciones", "Acciones"], ["verificar", "Verificar"]], dentro: ["noticia", "accion"] },
  { id: "progreso", t: "Progreso", vistas: [["tablero", "Tablero"], ["indice", "Índice"], ["progreso", "Cómo aprendes"], ["horizonte", "Horizonte"], ["chequeo", "Chequeo semanal"], ["metricas", "Qué sabe el sistema"], ["reporte", "Reporte"]] },
  { id: "mas", t: "Más", vistas: [["ajustes", "Ajustes"], ["conexiones", "Avisos y conexiones"], ["cola", "Cola de la IA"], ["salud", "Salud del sistema"]] },
];
/* Iconos propios: trazo de 1.75 sobre una rejilla de 24. */
const ICONOS = {
  hoy: '<path d="M4 9.5h16M7.5 3.5v3M16.5 3.5v3"/><rect x="4" y="5" width="16" height="15" rx="2.5"/><path d="m8.8 14.6 2.2 2.2 4.4-4.6"/>',
  aprender: '<path d="M12 6.5C10 4.9 7.2 4.3 3.5 4.5V18c3.700-.2 6.500.4 8.500 2 2-1.600 4.800-2.200 8.500-2V4.500C16.800 4.300 14 4.900 12 6.500Z"/><path d="M12 6.500V20"/>',
  noticias: '<path d="M4 5h12.500v12.500a2 2 0 0 0 2 2H6a2 2 0 0 1-2-2Z"/><path d="M16.500 9h4v8.500a2 2 0 0 1-4 0"/><path d="M7.200 9h6M7.200 12.500h6M7.200 16h3.500"/>',
  progreso: '<path d="M4 20h16"/><path d="M6.500 16.500v-4M12 16.500V9M17.500 16.500v-12"/>',
  mas: '<path d="M4 7h9M17 7h3M4 17h3M11 17h9"/><circle cx="15" cy="7" r="2"/><circle cx="9" cy="17" r="2"/>',
};
const icono = (id) => `<svg class="nv-ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ICONOS[id]}</svg>`;
const seccionDe = (r) => SECCIONES.find((s) => s.vistas.some(([v]) => v === r) || (s.dentro || []).includes(r)) || SECCIONES[0];

(function montarNav() {
  const nav = $("#nav"), hoja = $("#hoja"), ancha = matchMedia("(min-width: 900px)");
  nav.innerHTML = SECCIONES.map((s) => `<div class="nv-sec"><button type="button" data-sec="${s.id}">${icono(s.id)}<span>${s.t}</span>${s.id === "aprender" ? `<i class="nv-punto"></i>` : ""}</button>
    ${s.vistas.length > 1 ? `<ul>${s.vistas.map(([r, t]) => `<li><a href="#/${r}" data-vista="${r}">${t}${r === "repasar" ? `<i class="globo" id="globoRepaso" hidden></i>` : ""}</a></li>`).join("")}</ul>` : ""}</div>`).join("");
  const abrirHoja = (s) => {
    const r = rutaActual(), g = $("#globoRepaso");
    hoja.innerHTML = `<div class="hoja-c"><h2 id="hojaT">${s.t}</h2><button type="button" class="btn" data-cerrar>Cerrar</button></div>
      <div class="hoja-l">${s.vistas.map(([v, t]) => `<a href="#/${v}" ${v === r ? 'aria-current="page"' : ""}><b>${t}</b>${v === "repasar" && !g.hidden ? `<small>${esc(g.textContent)} por repasar</small>` : ""}</a>`).join("")}</div>`;
    hoja.showModal();
  };
  hoja.addEventListener("click", (e) => { if (e.target === hoja || e.target.closest("a,[data-cerrar]")) hoja.close(); });
  $$("[data-sec]", nav).forEach((b) => (b.onclick = () => {
    const s = SECCIONES.find((x) => x.id === b.dataset.sec);
    if (s.vistas.length < 2 || ancha.matches) ir(s.vistas[0][0]); else abrirHoja(s);
  }));
  $("#saltar").onclick = (e) => { e.preventDefault(); vista.focus(); };
})();

/* La llama enrutar() en cada cambio de vista. */
function marcarNav(r) {
  const s = seccionDe(r), nombre = (s.vistas.find(([v]) => v === r) || [null, s.t])[1];
  $$("#nav [data-sec]").forEach((b) => (b.dataset.sec === s.id ? b.setAttribute("aria-current", "true") : b.removeAttribute("aria-current")));
  $$("#nav [data-vista]").forEach((x) => (x.dataset.vista === r ? x.setAttribute("aria-current", "page") : x.removeAttribute("aria-current")));
  document.title = nombre + " · Academia";
}

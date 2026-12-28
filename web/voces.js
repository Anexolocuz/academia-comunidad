/* Academia — 🗣️ Voces de una noticia: quién habla, el espectro y la opinión pública. Aparte de la verificación de hechos.
   Se carga después de app.js y usa sus utilidades (api, esc, escUrl, aviso, $, $$, LOC). */
"use strict";

const POSTURAS_VOZ = { a_favor: "A favor", en_contra: "En contra", matizada: "Matizada", otra: "Otra postura" };

function pintarVoces(v) {
  const caja = $("#vocesCaja"), enl = (u, t) => `<a href="${escUrl(u)}" target="_blank" rel="noopener">${esc(t)}</a>`;
  let cuerpo = `<p class="suave">Aún no se han buscado las voces de esta noticia.</p>`;
  if (v && v.error) cuerpo = `<p style="color:var(--medio)">${esc(v.error)}</p>`;
  else if (v) {
    const e = v.espectro || {}, o = v.opinion;
    const col = (tit, nota, xs, vacio) => `<div class="tarjeta peq"><b>${tit}</b><p class="suave" style="margin:.2rem 0">${nota}</p>${xs && xs.length ? `<ul>${xs.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` : `<p class="suave">${vacio}</p>`}</div>`;
    cuerpo = `<h3>El espectro</h3><div class="matriz">
        ${col("Bien establecido", "Lo respaldan varias fuentes fiables (sale de la comparación).", e.establecido, "Nada alcanza un respaldo alto, o aún no se ha comparado.")}
        ${col("En discusión", "Los medios no coinciden.", e.discutido, "La comparación no encontró desacuerdos.")}
        ${col("Depende del punto de vista", "Valores e intereses, no hechos comprobables.", e.punto_de_vista, "Nada que señalar.")}</div>
      <h3>Quién habla</h3>
      ${v.voces.length ? `<ul class="afirmaciones">${v.voces.map((x) => `<li><b>${esc(x.nombre || x.rol)}</b>${x.nombre && x.rol ? `, ${esc(x.rol)}` : ""} <span class="etq">${esc(x.tipo)}</span> <span class="etq ${x.relacion === "parte interesada" ? "medio" : ""}">${esc(x.relacion)}</span>
          <br>Sostiene: ${esc(x.afirma)}<br><span class="suave">«${esc(x.cita)}» — ${enl(x.url, x.medio)}</span></li>`).join("")}</ul>` : `<p class="suave">Los artículos leídos no citan a nadie de forma comprobable.</p>`}
      ${v.periodistas.length ? `<p class="peq"><b>Firman:</b> ${v.periodistas.map((x) => `${esc(x.nombre)} (${enl(x.url, x.medio)})`).join(" · ")}</p>` : ""}
      ${v.expertos.length ? `<details class="peq"><summary><b>Expertos que han investigado el tema</b></summary><p class="suave">Son trabajos previos sobre el asunto: no opinan de esta noticia.</p><ul>${v.expertos.map((p) => `<li>${esc(p.autores)} (${esc(p.anio)}). ${enl(p.url, p.titulo)}</li>`).join("")}</ul></details>` : ""}
      <h3>Opinión pública</h3>${opinionVoces(o)}
      <p class="suave peq">Preparado el ${new Date(v.creado * 1000).toLocaleString(LOC)}. Aquí hay opiniones y declaraciones, no hechos comprobados: no cambian el respaldo de la comparación.${v.descartadas ? ` ${v.descartadas === 1 ? "Se descartó 1 voz porque su cita no estaba" : `Se descartaron ${v.descartadas} voces porque su cita no estaba`} en la fuente.` : ""}</p>`;
  }
  caja.innerHTML = `<div class="fila entre"><h2 style="margin:0">Voces</h2><button class="btn peq" id="btnVoces">${v ? "Rehacer" : "Buscar voces"}</button></div>
    <p class="suave peq">Quién habla en esta historia, qué relación tiene con el tema y qué opina la gente. Va aparte de la verificación de hechos.</p>
    <div id="vozCuerpo">${cuerpo}</div>`;
}

function opinionVoces(o) {
  if (!o) return `<p class="suave">Apagada. Quien administra la Academia puede encenderla en Ajustes → Noticias.</p>`;
  const de = `<p class="suave peq">${o.lugares.map((l) => `${esc(l.nombre)}: ${l.error ? esc(l.error) : `${l.n} ${l.n === 1 ? "mensaje" : "mensajes"}`}`).join(" · ")}</p>`;
  if (o.pocos) return de + `<p class="suave">Hay muy pocos mensajes para resumir una opinión.</p>`;
  if (!o.total) return de + `<p class="suave">Nadie toma una postura clara en los ${o.leidos} mensajes leídos.</p>`;
  return `${de}<p><b>${esc(o.pregunta)}</b></p>${o.posturas.map((p) => `<div style="margin:.7rem 0">
      <div class="fila entre peq"><b>${POSTURAS_VOZ[p.postura]}</b><span>${p.n} de ${o.total}</span></div>
      <div class="barra-prog" aria-hidden="true"><i style="width:${Math.round(100 * p.n / o.total)}%"></i></div>
      <ul class="peq">${p.ejemplos.map((x) => `<li>«${esc(x.cita)}» <a href="${escUrl(x.url)}" target="_blank" rel="noopener">ver en ${esc(x.lugar)}</a></li>`).join("")}</ul></div>`).join("")}
    <p class="suave peq">${o.sin_postura ? `Otros ${o.sin_postura} mensajes no toman postura. ` : ""}No es una encuesta: son personas que escribieron en esos sitios, y la IA puede clasificar mal alguna.</p>`;
}

/* ---------- Ajustes → Noticias (solo quien administra) ---------- */
async function ajustesVoces(caja) {
  let d;
  try { d = await api("voces/conectores"); } catch (e) { return; }        // servidor de una versión anterior
  const ETIQ = { usuario: "Usuario", clave: "Clave o token", servidor: "Servidor" };
  const pintar = (cs) => {
    caja.innerHTML = `<div class="tarjeta"><b>Opinión pública en las noticias</b>
      <p class="suave peq">Dónde buscar qué opina la gente al preparar las voces de una noticia. Todo está apagado hasta que lo enciendas. Se manda solo la búsqueda (palabras del titular) y se guardan citas cortas sin nombre de usuario. Las claves se quedan en este PC.</p>
      ${cs.map((c) => `<form data-voz="${c.id}" style="border-top:1px solid var(--borde);padding:.6rem 0">
        <label class="fila" style="font-weight:600"><input type="checkbox" name="activo" ${c.activo ? "checked" : ""} style="width:auto;min-height:0"> ${esc(c.nombre)}</label>
        <p class="suave peq" style="margin:.2rem 0">${esc(c.nota)}${c.id === "x" ? ` Tope: ${d.x_max_dia} búsquedas al día.` : ""}</p>
        ${c.campos.map((k) => `<label for="voz-${c.id}-${k.id}" class="peq">${ETIQ[k.id]}${k.secreto && k.puesto ? ` <span class="suave">· guardada ${esc(k.valor)}</span>` : ""}</label>
          <input id="voz-${c.id}-${k.id}" name="${k.id}" type="${k.secreto ? "password" : "text"}" autocomplete="off" ${k.secreto ? `placeholder="${k.puesto ? "vacío = conservar la guardada" : ""}"` : `value="${esc(k.valor)}"`}>`).join("")}
        <div class="fila" style="margin-top:.5rem"><button class="btn peq pri">Guardar ${esc(c.nombre)}</button>${c.campos.some((k) => k.puesto) ? `<button type="button" class="btn peq" data-olvidar>Borrar mis datos de acceso</button>` : ""}</div></form>`).join("")}</div>`;
    $$("form[data-voz]", caja).forEach((f) => {
      const mandar = async (extra) => {
        try { pintar((await api("voces/conectores", { id: f.dataset.voz, ...extra })).conectores); aviso("Guardado"); } catch (e) { aviso(e.message, 6000); }
      };
      f.onsubmit = (ev) => { ev.preventDefault(); const x = Object.fromEntries(new FormData(f)); const activo = !!x.activo; delete x.activo; mandar({ activo, campos: x }); };
      const o = $("[data-olvidar]", f); if (o) o.onclick = () => mandar({ olvidar: true });
    });
  };
  pintar(d.conectores);
}

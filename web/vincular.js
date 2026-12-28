/* Academia — 📱 Vincular celular (Ajustes → Sistema). El QR se dibuja aquí mismo (vendor/qrcode.js): el código no sale del PC.
   Se carga después de app.js y usa sus utilidades (api, esc, aviso, $, $$, LOC). */
"use strict";

let vincReloj = null;

function vincQR(texto) {
  const qr = qrcode(0, "M"); qr.addData(texto, "Byte"); qr.make();
  return qr.createSvgTag({ cellSize: 4, margin: 16, scalable: true });     // 4 módulos de borde, como pide la norma
}

async function montarVincular(caja) {
  clearInterval(vincReloj);
  let d;
  try { d = await api("vincular"); } catch (e) { caja.innerHTML = ""; return; }     // servidor de una versión anterior
  const fecha = (t) => (t ? new Date(t * 1000).toLocaleString(LOC, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "aún no");
  if (!d.disponible) {
    caja.innerHTML = `<div class="tarjeta"><b>Vincular celular</b><p class="suave peq" style="margin-bottom:0">${esc(d.motivo)}</p></div>`;
    return;
  }
  const filasDisp = (l) => l.length ? `<ul class="temas">${l.map((x) => `<li style="cursor:default${x.revocado ? ";opacity:.65" : ""}">
      <span style="flex:1;min-width:0"><b>${esc(x.nombre)}</b> <span class="suave peq">· ${esc(x.usuario)}<br>vinculado ${fecha(x.creado)} · último uso ${fecha(x.usado)}</span></span>
      ${x.revocado ? `<span class="etq">revocado</span>` : `<button class="btn peq" data-revocar="${x.id}" aria-label="Revocar ${esc(x.nombre)}">Revocar</button>`}</li>`).join("")}</ul>`
    : `<p class="vacio">Aún no hay celulares vinculados.</p>`;
  caja.innerHTML = `<div class="tarjeta"><b>Vincular celular</b>
    <p class="suave peq">Genera un código, escanéalo con la app de la Academia y listo. Sirve una sola vez y vence en 10 minutos.</p>
    ${d.direcciones.length ? `<div class="fila" style="align-items:flex-end">
        ${d.perfiles.length > 1 ? `<div style="flex:1;min-width:12rem"><label for="vincPerfil">¿A qué perfil entra?</label><select id="vincPerfil">${d.perfiles.map((p) => `<option ${p === d.perfil ? "selected" : ""}>${esc(p)}</option>`).join("")}</select></div>` : ""}
        <button class="btn pri" id="vincCrear">Generar código</button></div>`
      : `<p class="peq" style="color:var(--medio)">Falta una dirección cifrada para el celular. Vuelve a correr el instalador y acepta «HTTPS en casa», o activa Tailscale en este PC (manual «Sistemas y dispositivos»).</p>`}
    <div id="vincQR" aria-live="polite"></div>
    <h3>Dispositivos</h3><div id="vincLista">${filasDisp(d.dispositivos)}</div>
    <p class="suave peq" style="margin-bottom:0">Revocar anula el acceso de ese celular con su código. Si además usa Tailscale con una cuenta permitida, seguirá entrando por ahí.</p></div>`;

  const lista = (l) => {
    $("#vincLista").innerHTML = filasDisp(l);
    $$("[data-revocar]", caja).forEach((b) => (b.onclick = async () => {
      if (!confirm("¿Revocar este dispositivo? Tendrá que vincularse otra vez.")) return;
      try { lista((await api("vincular/revocar", { id: +b.dataset.revocar })).dispositivos); aviso("Dispositivo revocado"); } catch (e) { aviso(e.message); }
    }));
  };
  lista(d.dispositivos);

  if ($("#vincCrear")) $("#vincCrear").onclick = async () => {
    clearInterval(vincReloj);
    let r;
    try { r = await api("vincular/codigo", { perfil: $("#vincPerfil") ? $("#vincPerfil").value : d.perfil }); } catch (e) { return aviso(e.message, 6000); }
    const antes = d.dispositivos.length ? Math.max(...d.dispositivos.map((x) => x.id)) : 0;
    $("#vincQR").innerHTML = `<div class="vinc-qr" role="img" aria-label="Código QR para vincular el celular">${vincQR(r.enlace)}</div>
      <p class="peq" style="text-align:center">Entra al perfil <b>${esc(r.perfil)}</b> · vence en <b id="vincQueda"></b></p>
      <label for="vincEnlace">¿No puedes escanear? Abre este enlace en el celular</label>
      <div class="fila"><input type="text" id="vincEnlace" readonly value="${esc(r.enlace)}" style="flex:1;min-width:0"><button class="btn" id="vincCopiar">Copiar</button></div>
      <p class="suave peq">Quien tenga el enlace antes de que venza puede entrar a ese perfil: mándalo solo a tu propio celular.</p>
      <details class="peq"><summary>Detalles técnicos</summary><p>Direcciones: ${r.direcciones.map((x) => `<code>${esc(x)}</code>`).join(" ")}</p>
        <p style="overflow-wrap:anywhere">Huella del certificado: ${r.huella ? `<code>${esc(r.huella)}</code>` : "no hace falta (certificado público de Tailscale)"}</p></details>`;
    $("#vincCopiar").onclick = async () => {
      try { await navigator.clipboard.writeText(r.enlace); aviso("Enlace copiado"); } catch (e) { $("#vincEnlace").select(); aviso("Cópialo con Ctrl+C"); }
    };
    let n = 0;
    const tic = async () => {
      if (!$("#vincQueda")) return clearInterval(vincReloj);
      const s = Math.max(0, Math.round(r.vence - Date.now() / 1000));
      $("#vincQueda").textContent = `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
      if (!s) { clearInterval(vincReloj); $("#vincQR").innerHTML = `<p class="vacio">El código venció. Genera otro.</p>`; return; }
      if (++n % 4) return;
      const x = await api("vincular").catch(() => null);
      const nuevo = x && x.dispositivos && x.dispositivos.find((y) => y.id > antes);
      if (nuevo && $("#vincQR")) {
        clearInterval(vincReloj); d.dispositivos = x.dispositivos; lista(x.dispositivos);
        $("#vincQR").innerHTML = `<p role="status">✅ <b>${esc(nuevo.nombre)}</b> quedó vinculado.</p>`;
      }
    };
    tic(); vincReloj = setInterval(tic, 1000);
  };
}

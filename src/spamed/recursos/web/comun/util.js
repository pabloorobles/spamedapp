/* Spamed Travel — utilidades compartidas por todas las pantallas web.
   Sin dependencias de ninguna pantalla en particular. */
window.SpamedUtil = (function () {
  "use strict";

  function slug(nombre) {
    return String(nombre).toLowerCase().replace(/ /g, "-");
  }

  function dinero(valor, moneda) {
    var n = Number(valor) || 0;
    var texto = new Intl.NumberFormat("es-AR",
      {minimumFractionDigits: 2, maximumFractionDigits: 2}).format(n);
    var simbolo = moneda === "PESOS" ? "$" : moneda === "DOLAR" ? "US$" : "";
    return (simbolo + " " + texto).trim();
  }

  function fecha(iso) {
    if (!iso) return "";
    var p = String(iso).slice(0, 10).split("-");
    return p.length === 3 ? p[2] + "/" + p[1] + "/" + p[0] : "";
  }

  function badge(estado) {
    return '<span class="badge" style="background:var(--estado-' + slug(estado) + ')">' +
      estado + '</span>';
  }

  function llenarSelect(sel, valores, primeraOpcion) {
    sel.innerHTML = "";
    if (primeraOpcion) {
      var op0 = document.createElement("option");
      op0.value = "";
      op0.textContent = primeraOpcion;
      sel.appendChild(op0);
    }
    valores.forEach(function (v) {
      var op = document.createElement("option");
      op.value = v;
      op.textContent = v;
      sel.appendChild(op);
    });
  }

  // ---------------------------------------------------------------------
  // Tablas configurables (1.2.0): elegir que columnas se ven y ordenar
  // haciendo clic en el encabezado. Funciona sobre cualquier <table> que
  // tenga el atributo data-config="<clave>", sin tocar como cada pantalla
  // pinta sus filas: un MutationObserver vuelve a aplicar el orden cada vez
  // que la pantalla repinta el <tbody>. Las columnas se identifican por el
  // texto del encabezado; las que no tienen texto (botones) no se pueden
  // ocultar ni ordenar. La eleccion se guarda en la base (parametro
  // "columnas.<clave>") a traves del objeto "preferencias" del canal.
  //
  // Uso, dentro del callback de QWebChannel de cada pantalla:
  //   SpamedUtil.tablasConfigurables(canal.objects.preferencias);
  // Una pantalla que cambia los encabezados (Reportes) puede cambiar
  // data-config antes de repintar y la configuracion se recarga sola.
  var prefs = null;
  var contador = 0;

  function textoTh(th) {
    return (th.getAttribute("data-col") || th.textContent || "").trim();
  }

  function encabezados(tabla) {
    var fila = tabla.tHead && tabla.tHead.rows[0];
    return fila ? Array.prototype.slice.call(fila.cells) : [];
  }

  function valorOrden(td) {
    if (!td) return null;
    var t = (td.hasAttribute("data-orden") ? td.getAttribute("data-orden")
                                           : td.textContent).trim();
    if (!t || t === "-" || t === "—") return null;
    var m = t.match(/^(\d{2})\/(\d{2})\/(\d{4})/);
    if (m) return {n: Number(m[3] + m[2] + m[1])};
    var limpio = t.replace(/US\$|\$|%/g, "").replace(/\s/g, "");
    if (/^-?[\d.]*,?\d+$/.test(limpio)) {
      return {n: Number(limpio.replace(/\./g, "").replace(",", "."))};
    }
    return {s: t};
  }

  function comparar(a, b) {
    if (a === null && b === null) return 0;
    if (a === null) return 1;      // vacios siempre al final
    if (b === null) return -1;
    if (a.n !== undefined && b.n !== undefined) return a.n - b.n;
    var sa = a.s !== undefined ? a.s : String(a.n);
    var sb = b.s !== undefined ? b.s : String(b.n);
    return sa.localeCompare(sb, "es", {numeric: true, sensitivity: "base"});
  }

  function aplicar(tabla) {
    var cfg = tabla._cfg || {ocultas: [], orden: null};
    var ths = encabezados(tabla);
    var reglas = [];
    ths.forEach(function (th, i) {
      var nombre = textoTh(th);
      th.classList.remove("orden-asc", "orden-desc");
      if (!nombre) return;
      th.classList.add("ordenable");
      if (cfg.ocultas.indexOf(nombre) >= 0) {
        reglas.push("#" + tabla.id + " > thead > tr > th:nth-child(" + (i + 1) + "),#" +
          tabla.id + " > tbody > tr > td:nth-child(" + (i + 1) + "):not(.vacio)");
      }
      if (cfg.orden && cfg.orden.col === nombre) {
        th.classList.add(cfg.orden.dir === "desc" ? "orden-desc" : "orden-asc");
      }
    });
    tabla._estilo.textContent = reglas.length
      ? reglas.join(",") + "{display:none}" : "";

    if (!cfg.orden) return;
    var idx = -1;
    ths.forEach(function (th, i) { if (textoTh(th) === cfg.orden.col) idx = i; });
    if (idx < 0) return;
    var cuerpo = tabla.tBodies[0];
    if (!cuerpo) return;
    var filas = Array.prototype.slice.call(cuerpo.rows).filter(function (tr) {
      return tr.cells.length === ths.length;
    });
    if (filas.length < 2) return;
    var signo = cfg.orden.dir === "desc" ? -1 : 1;
    var ordenadas = filas.map(function (tr, pos) {
      return {tr: tr, v: valorOrden(tr.cells[idx]), pos: pos};
    }).sort(function (a, b) {
      var c = comparar(a.v, b.v);
      if (a.v === null || b.v === null) return c || a.pos - b.pos;  // nulos al final
      return c * signo || a.pos - b.pos;
    });
    tabla._observador.disconnect();
    ordenadas.forEach(function (o) { cuerpo.appendChild(o.tr); });
    observar(tabla);
  }

  function observar(tabla) {
    tabla._observador.observe(tabla, {childList: true, subtree: true});
  }

  function guardar(tabla) {
    if (prefs) prefs.guardar(tabla._clave, JSON.stringify(tabla._cfg));
  }

  function cargar(tabla) {
    tabla._clave = tabla.getAttribute("data-config");
    tabla._cfg = {ocultas: [], orden: null};
    if (!prefs) { aplicar(tabla); return; }
    var clave = tabla._clave;
    prefs.leer(clave, function (json) {
      if (tabla._clave !== clave) return;   // cambio de clave mientras tanto
      try {
        var c = JSON.parse(json || "{}");
        tabla._cfg = {ocultas: c.ocultas || [], orden: c.orden || null};
      } catch (e) { /* configuracion corrupta: se usa la de fabrica */ }
      aplicar(tabla);
    });
  }

  function cerrarMenus() {
    Array.prototype.forEach.call(document.querySelectorAll(".menu-columnas"),
      function (m) { m.remove(); });
  }

  function abrirMenu(tabla, boton) {
    var yaAbierto = boton._menu && document.body.contains(boton._menu);
    cerrarMenus();
    if (yaAbierto) return;
    var menu = document.createElement("div");
    menu.className = "menu-columnas";
    var titulo = document.createElement("div");
    titulo.className = "menu-columnas__titulo";
    titulo.textContent = "Columnas visibles";
    menu.appendChild(titulo);
    encabezados(tabla).forEach(function (th) {
      var nombre = textoTh(th);
      if (!nombre) return;
      var lbl = document.createElement("label");
      lbl.className = "check";
      var cb = document.createElement("input");
      cb.type = "checkbox";
      cb.checked = tabla._cfg.ocultas.indexOf(nombre) < 0;
      cb.addEventListener("change", function () {
        var o = tabla._cfg.ocultas.filter(function (x) { return x !== nombre; });
        if (!cb.checked) o.push(nombre);
        tabla._cfg.ocultas = o;
        aplicar(tabla);
        guardar(tabla);
      });
      lbl.appendChild(cb);
      lbl.appendChild(document.createTextNode(" " + nombre.charAt(0) +
        nombre.slice(1).toLowerCase()));
      menu.appendChild(lbl);
    });
    var reset = document.createElement("button");
    reset.type = "button";
    reset.className = "btn btn-suave menu-columnas__reset";
    reset.textContent = "Restablecer";
    reset.addEventListener("click", function () {
      tabla._cfg = {ocultas: [], orden: null};
      guardar(tabla);
      // Sin orden propio, el original lo da la pantalla al repintar.
      if (window.refrescar) window.refrescar(); else aplicar(tabla);
      cerrarMenus();
    });
    menu.appendChild(reset);
    menu.addEventListener("click", function (e) { e.stopPropagation(); });
    document.body.appendChild(menu);
    var r = boton.getBoundingClientRect();
    var izq = Math.min(r.left + window.scrollX,
                       window.scrollX + document.documentElement.clientWidth -
                       menu.offsetWidth - 8);
    menu.style.left = Math.max(8, izq) + "px";
    menu.style.top = (r.bottom + window.scrollY + 6) + "px";
    boton._menu = menu;
  }

  function preparar(tabla) {
    if (tabla._preparada) return;
    tabla._preparada = true;
    if (!tabla.id) tabla.id = "tablaCfg" + (++contador);
    tabla._estilo = document.createElement("style");
    document.head.appendChild(tabla._estilo);
    tabla._observador = new MutationObserver(function () {
      if (tabla.getAttribute("data-config") !== tabla._clave) { cargar(tabla); return; }
      aplicar(tabla);
    });

    // Boton "Columnas": en la barra de acciones del panel si hay una; si
    // no, en una barrita propia arriba de la tabla.
    var boton = document.createElement("button");
    boton.type = "button";
    boton.className = "btn btn-suave btn-columnas";
    boton.textContent = "Columnas";
    boton.addEventListener("click", function (e) {
      e.stopPropagation();
      abrirMenu(tabla, boton);
    });
    var wrap = tabla.closest(".tabla-wrap") || tabla;
    var previo = wrap.previousElementSibling;
    if (previo && previo.classList.contains("acciones")) {
      previo.appendChild(boton);
    } else {
      var barra = document.createElement("div");
      barra.className = "acciones acciones--columnas";
      barra.appendChild(boton);
      wrap.parentNode.insertBefore(barra, wrap);
    }

    // Clic en el encabezado: ascendente -> descendente -> sin orden.
    tabla.addEventListener("click", function (e) {
      var th = e.target.closest("th");
      if (!th || !tabla.tHead || !tabla.tHead.contains(th)) return;
      var nombre = textoTh(th);
      if (!nombre) return;
      var o = tabla._cfg.orden;
      if (!o || o.col !== nombre) tabla._cfg.orden = {col: nombre, dir: "asc"};
      else if (o.dir === "asc") tabla._cfg.orden = {col: nombre, dir: "desc"};
      else tabla._cfg.orden = null;
      guardar(tabla);
      if (!tabla._cfg.orden && window.refrescar) window.refrescar();
      else aplicar(tabla);
    });
    observar(tabla);
    cargar(tabla);
  }

  function tablasConfigurables(objPrefs) {
    prefs = objPrefs || null;
    Array.prototype.forEach.call(document.querySelectorAll("table[data-config]"), preparar);
  }

  document.addEventListener("click", cerrarMenus);

  return {slug: slug, dinero: dinero, fecha: fecha, badge: badge,
          llenarSelect: llenarSelect, tablasConfigurables: tablasConfigurables};
})();

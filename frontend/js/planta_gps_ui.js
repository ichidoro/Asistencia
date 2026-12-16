/**
 * Portería › Flota: «Camiones en planta» (solo Tradicional).
 * A qué hora sale cada camión de la planta, a qué hora llega del viaje y cuánto tiempo está adentro entre un viaje y otro, con los indicadores del GPS (km, velocidad
 * máxima, paradas, ralentí) y la jornada que el chofer anotó en la libreta. Todo viene de /api/asistencia/gps/planta/ (GPS de Nexacol, que reporta cada ~30 s).
 * Las cadenas se arman con «+» (el minificador del servidor junta las plantillas anidadas). Todo vive en window.PlantaGps.
 */
(function () {
    'use strict';

    var ST = { desde: '', hasta: '', camion: '', datos: null, estado: 'idle', error: '', orden: { k: 'fecha', desc: true } };
    var DIAS = ['dom', 'lun', 'mar', 'mié', 'jue', 'vie', 'sáb'];

    function esc(s) { return window.Ayuda ? window.Ayuda.esc(s) : String(s == null ? '' : s).replace(/[&<>"']/g, function (c) { return '&#' + c.charCodeAt(0) + ';'; }); }
    function pad(n) { return (n < 10 ? '0' : '') + n; }
    function iso(d) { return d.getFullYear() + '-' + pad(d.getMonth() + 1) + '-' + pad(d.getDate()); }
    function hoy() { return iso(new Date()); }
    function restar(f, n) { var d = new Date(f + 'T12:00:00'); d.setDate(d.getDate() - n); return iso(d); }
    function dmy(f) { var p = String(f).split('-'); return p[2] + '-' + p[1]; }
    function dia(f) { return DIAS[new Date(f + 'T12:00:00').getDay()]; }
    function dur(m) { if (m == null) return '–'; m = Math.round(m); return m >= 60 ? Math.floor(m / 60) + ' h ' + pad(m % 60) + ' min' : m + ' min'; }
    function num(n, d) { return n == null ? '–' : Number(n).toLocaleString('es-CL', { maximumFractionDigits: d == null ? 0 : d }); }
    function hm(s) { if (s == null) return '–'; s = Math.round(s); return pad(Math.floor(s / 3600) % 24) + ':' + pad(Math.floor((s % 3600) / 60)); }
    function token() { return localStorage.getItem('access_token'); }

    function estilos() {
        if (document.getElementById('pgp-estilos')) return;
        var st = document.createElement('style');
        st.id = 'pgp-estilos';
        st.textContent = [
            '.pgp{margin-top:28px;font-family:var(--font-sans,"Barlow","Segoe UI",system-ui,sans-serif);color:#1a2326}',
            '.pgp-card{background:#fff;border:1px solid #dde5e5;border-radius:14px;padding:16px 18px;margin-bottom:16px}',
            '.pgp h3{font-size:18px;font-weight:700;margin:0 0 2px}',
            '.pgp .pgp-sub{font-size:13px;color:#5a6a6a;margin:0 0 12px}',
            '.pgp-ctl{display:flex;flex-wrap:wrap;gap:8px;align-items:flex-end}',
            '.pgp-ctl label{display:flex;flex-direction:column;font-size:12px;font-weight:600;color:#5a6a6a;gap:3px}',
            '.pgp-ctl input,.pgp-ctl select{min-height:40px;padding:0 10px;border:1px solid #cdd9d9;border-radius:10px;font-size:14px;background:#fff;color:#1a2326}',
            '.pgp-btn{min-height:40px;padding:0 14px;border-radius:10px;border:1px solid #cdd9d9;background:#fff;font-weight:600;font-size:13.5px;cursor:pointer;color:#1a2326}',
            '.pgp-btn.p{background:#1b2f8f;border-color:#1b2f8f;color:#fff}',
            '.pgp-btn:disabled{opacity:.55;cursor:default}',
            '.pgp-kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:10px;margin-bottom:16px}',
            '.pgp-kpi{background:#fff;border:1px solid #dde5e5;border-radius:12px;padding:12px 14px}',
            '.pgp-kpi .t{font-size:12px;font-weight:600;color:#5a6a6a}',
            '.pgp-kpi .v{font-size:24px;font-weight:700;line-height:1.15;margin-top:2px;font-variant-numeric:tabular-nums}',
            '.pgp-kpi .n{font-size:12px;color:#5a6a6a;margin-top:2px}',
            '.pgp-hist{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:16px}',
            '.pgp-bars{display:flex;align-items:flex-end;gap:3px;height:86px;margin-top:8px}',
            '.pgp-bar{flex:1;background:#3f6fd6;border-radius:3px 3px 0 0;min-height:2px;position:relative}',
            '.pgp-bar.l{background:#4a8f24}',
            '.pgp-eje{display:flex;gap:3px;font-size:10.5px;color:#5a6a6a;margin-top:3px}',
            '.pgp-eje span{flex:1;text-align:center}',
            '.pgp-tabla{width:100%;border-collapse:collapse;font-size:13px}',
            '.pgp-tabla th{position:sticky;top:0;background:#f3f6f6;text-align:left;font-weight:700;font-size:12px;padding:8px 10px;white-space:nowrap;cursor:pointer;user-select:none}',
            '.pgp-tabla td{padding:7px 10px;border-top:1px solid #eef1f1;white-space:nowrap;font-variant-numeric:tabular-nums}',
            '.pgp-tabla th.r,.pgp-tabla td.r{text-align:right}',
            '.pgp-scroll{overflow:auto;max-height:560px;border:1px solid #eef1f1;border-radius:10px}',
            '.pgp-chip{display:inline-block;border-radius:999px;padding:1px 8px;font-size:11.5px;font-weight:700}',
            '.pgp-chip.ok{background:#e6f4ea;color:#2e7d32}.pgp-chip.dud{background:#fff4e0;color:#a85d00}.pgp-chip.sin{background:#eef1f1;color:#5a6a6a}',
            '.pgp-nota{font-size:12.5px;color:#5a6a6a;margin-top:8px}',
            '.pgp-error{background:#fdecea;color:#b42318;border-radius:10px;padding:10px 12px;font-size:13.5px}',
            '@media (max-width:767px){.pgp-card{padding:12px}.pgp-kpi .v{font-size:21px}}'
        ].join('\n');
        document.head.appendChild(st);
    }

    function kpi(t, v, n) { return '<div class="pgp-kpi"><div class="t">' + esc(t) + '</div><div class="v">' + v + '</div><div class="n">' + n + '</div></div>'; }

    function histograma(titulo, arr, clase) {
        var max = Math.max.apply(null, arr.concat([1]));
        var barras = '', eje = '';
        for (var h = 0; h < 24; h++) {
            var pct = Math.round((arr[h] / max) * 100);
            barras += '<div class="pgp-bar ' + clase + '" style="height:' + pct + '%" title="' + pad(h) + ':00 a ' + pad(h) + ':59 · ' + arr[h] + '"></div>';
            eje += '<span>' + (h % 3 === 0 ? pad(h) : '') + '</span>';
        }
        return '<div class="pgp-card" style="margin-bottom:0"><h3 style="font-size:15px">' + esc(titulo) + '</h3><p class="pgp-sub" style="margin:0">Cantidad por hora del día</p><div class="pgp-bars">' + barras + '</div><div class="pgp-eje">' + eje + '</div></div>';
    }

    function resumenHtml(r) {
        var t = r.total;
        var kp = '';
        kp += kpi('Salida de la planta', t.salida.mediana_hm || '–', 'mediana · promedio ' + (t.salida.prom_hm || '–') + ' · el 90 % sale antes de las ' + (t.salida.p90_hm || '–'));
        kp += kpi('Llegada a la planta', t.llegada.mediana_hm || '–', 'mediana · promedio ' + (t.llegada.prom_hm || '–') + ' · el 90 % llega antes de las ' + (t.llegada.p90_hm || '–'));
        kp += kpi('Tiempo en ruta por día', dur(t.fuera_min.mediana), 'mediana · promedio ' + dur(t.fuera_min.prom) + ' · máximo ' + dur(t.fuera_min.max));
        kp += kpi('Viajes por día', t.viajes_por_dia == null ? '–' : num(t.viajes_por_dia, 2), 'salidas de la planta por camión y día');
        kp += kpi('Tiempo adentro entre viajes', t.estadia_min.n ? dur(t.estadia_min.mediana) : '–', t.estadia_min.n ? ('mediana de ' + t.estadia_min.n + ' pasadas · promedio ' + dur(t.estadia_min.prom) + ' · máx. ' + dur(t.estadia_min.max)) : 'ningún camión volvió y volvió a salir en el período');
        kp += kpi('Días medidos', num(t.dias), (t.dias_dudosos ? t.dias_dudosos + ' dudosos fuera del promedio · ' : '') + (t.dias_sin_dato ? t.dias_sin_dato + ' sin salida registrada (domingos, camión detenido o sin señal)' : 'todos con salida registrada'));
        return '<div class="pgp-kpis">' + kp + '</div>';
    }

    function porCamionHtml(r) {
        var filas = '';
        Object.keys(r.camiones).forEach(function (pat) {
            var c = r.camiones[pat];
            filas += '<tr><td><b>' + esc(pat) + '</b></td><td class="r">' + num(c.dias) + '</td>'
                + '<td class="r">' + (c.salida.mediana_hm || '–') + '</td><td class="r">' + (c.salida.p90_hm || '–') + '</td>'
                + '<td class="r">' + (c.llegada.mediana_hm || '–') + '</td><td class="r">' + (c.llegada.p90_hm || '–') + '</td>'
                + '<td class="r">' + dur(c.fuera_min.prom) + '</td><td class="r">' + (c.viajes_por_dia == null ? '–' : num(c.viajes_por_dia, 2)) + '</td>'
                + '<td class="r">' + (c.estadia_min.n ? dur(c.estadia_min.prom) + ' (' + c.estadia_min.n + ')' : '–') + '</td>'
                + '<td class="r">' + num(c.km.prom) + '</td><td class="r">' + num(c.vel_max.max) + '</td><td class="r">' + num(c.paradas_n.prom, 1) + '</td><td class="r">' + dur(c.ralenti_min.prom) + '</td></tr>';
        });
        var cab = ['Camión', 'Días', 'Salida (mediana)', 'Salida (P90)', 'Llegada (mediana)', 'Llegada (P90)', 'En ruta (prom.)', 'Viajes/día', 'Adentro entre viajes', 'Km (prom.)', 'Vel. máx.', 'Paradas/día', 'Ralentí (prom.)'];
        var th = cab.map(function (c, i) { return '<th class="' + (i ? 'r' : '') + '">' + esc(c) + '</th>'; }).join('');
        return '<div class="pgp-card"><h3>Por camión</h3><p class="pgp-sub">Solo días con dato y sin duda. «P90»: el 90 % de los días fue antes de esa hora.</p><div class="pgp-scroll"><table class="pgp-tabla"><thead><tr>' + th + '</tr></thead><tbody>' + filas + '</tbody></table></div></div>';
    }

    var COLS = [
        ['fecha', 'Fecha', function (d) { return d.fecha; }, false],
        ['patente', 'Camión', function (d) { return d.patente; }, false],
        ['chofer', 'Chofer (libreta)', function (d) { return d.libreta ? d.libreta.chofer || '' : ''; }, false],
        ['salida', 'Salida', function (d) { return d.salida_s; }, true],
        ['llegada', 'Llegada', function (d) { return d.llegada_s; }, true],
        ['fuera', 'En ruta', function (d) { return d.fuera_min; }, true],
        ['viajes', 'Viajes', function (d) { return d.n_viajes; }, true],
        ['estadia', 'Adentro entre viajes', function (d) { return d.estadias.length ? d.estadias.reduce(function (a, b) { return a + b; }, 0) : null; }, true],
        ['km', 'Km', function (d) { return d.km; }, true],
        ['vel', 'Vel. máx.', function (d) { return d.vel_max; }, true],
        ['paradas', 'Paradas', function (d) { return d.paradas_min; }, true],
        ['ralenti', 'Ralentí', function (d) { return d.ralenti_min; }, true],
        ['libreta', 'Libreta (inicio–fin)', function (d) { return d.libreta ? d.libreta.inicio_s : null; }, false],
        ['cond', 'Conducción libreta / GPS', function (d) { return d.libreta ? d.libreta.cond_min : null; }, true]
    ];

    function detalleHtml(r) {
        var dias = r.dias.filter(function (d) { return !ST.camion || d.patente === ST.camion; });
        var col = COLS.filter(function (c) { return c[0] === ST.orden.k; })[0] || COLS[0];
        dias = dias.slice().sort(function (a, b) {
            var x = col[2](a), y = col[2](b);
            if (x == null && y == null) return 0;
            if (x == null) return 1;
            if (y == null) return -1;
            var c = typeof x === 'string' ? x.localeCompare(y) : x - y;
            if (c === 0) c = a.fecha < b.fecha ? -1 : 1;
            return ST.orden.desc ? -c : c;
        });
        var cuerpo = '';
        dias.slice(0, 500).forEach(function (d) {
            var sinDato = !d.hay_datos;
            var estado = sinDato ? '<span class="pgp-chip sin">Sin salida</span>' : d.todo_el_dia ? '<span class="pgp-chip sin">Todo el día en planta</span>'
                : d.incierto ? '<span class="pgp-chip dud" title="' + esc(d.motivo) + '">Dudoso</span>' : d.motivo ? '<span class="pgp-chip dud" title="' + esc(d.motivo) + '">Hora aprox.</span>' : '<span class="pgp-chip ok">Ok</span>';
            var lib = d.libreta ? ((d.libreta.inicio || '–') + ' a ' + (d.libreta.fin || '–')) : '–';
            var cond = d.libreta && d.libreta.cond_min != null ? (dur(d.libreta.cond_min) + ' / ' + dur(d.min_mov)) : '–';
            var est = d.estadias.length ? d.estadias.map(dur).join(' + ') : '–';
            cuerpo += '<tr><td>' + dia(d.fecha) + ' ' + dmy(d.fecha) + '</td><td><b>' + esc(d.patente) + '</b></td><td>' + esc(d.libreta ? d.libreta.chofer || '–' : '–') + '</td>'
                + '<td class="r">' + (d.salida || '–') + '</td><td class="r">' + (d.llegada || '–') + '</td><td class="r">' + (d.n_viajes ? dur(d.fuera_min) : '–') + '</td><td class="r">' + num(d.n_viajes) + '</td>'
                + '<td class="r">' + est + '</td><td class="r">' + num(d.km) + '</td><td class="r">' + num(d.vel_max) + '</td><td class="r">' + (sinDato ? '–' : num(d.paradas_n) + ' · ' + dur(d.paradas_min)) + '</td><td class="r">' + (sinDato ? '–' : dur(d.ralenti_min)) + '</td>'
                + '<td>' + lib + '</td><td class="r">' + cond + '</td><td>' + estado + '</td></tr>';
        });
        var th = COLS.map(function (c) { return '<th data-pgp-ord="' + c[0] + '" class="' + (c[3] ? 'r' : '') + '" aria-sort="' + (ST.orden.k === c[0] ? (ST.orden.desc ? 'descending' : 'ascending') : 'none') + '">' + esc(c[1]) + (ST.orden.k === c[0] ? (ST.orden.desc ? ' ↓' : ' ↑') : '') + '</th>'; }).join('') + '<th>Estado</th>';
        return '<div class="pgp-card"><h3>Detalle por día</h3><p class="pgp-sub">' + dias.length + ' registros' + (dias.length > 500 ? ' (se muestran los primeros 500)' : '') + '. Una fila por camión y día; pulse un encabezado para ordenar.</p>'
            + '<div class="pgp-scroll"><table class="pgp-tabla"><thead><tr>' + th + '</tr></thead><tbody>' + cuerpo + '</tbody></table></div>'
            + '<p class="pgp-nota">Salida = última señal dentro de la planta antes de irse; llegada = primera señal al volver. El GPS reporta cada ~' + (ST.datos.intervalo_reporte_seg || 30) + ' s, así que las horas tienen ese margen. «Dudoso» = el recorrido no calza con las salidas que cuenta Nexacol; «Hora aprox.» = hubo un hueco de más de 10 min sin señal junto a la salida o llegada.</p></div>';
    }

    function pintar() {
        var raiz = document.getElementById('planta-gps-container');
        if (!raiz) return;
        var camiones = ST.datos ? ST.datos.camiones : [];
        var opts = '<option value="">Todos</option>' + camiones.map(function (c) { return '<option value="' + esc(c) + '"' + (c === ST.camion ? ' selected' : '') + '>' + esc(c) + '</option>'; }).join('');
        var html = '<div class="pgp"><div class="pgp-card"><h3>Camiones en planta · Tradicional</h3><p class="pgp-sub">A qué hora salen, a qué hora llegan del viaje y cuánto están adentro entre un viaje y otro. Datos del GPS de cada camión, junto con la libreta del chofer.</p>'
            + '<div class="pgp-ctl"><label>Desde<input type="date" id="pgp-desde" value="' + ST.desde + '" max="' + hoy() + '"></label><label>Hasta<input type="date" id="pgp-hasta" value="' + ST.hasta + '" max="' + hoy() + '"></label>'
            + '<label>Camión<select id="pgp-camion">' + opts + '</select></label>'
            + '<button type="button" class="pgp-btn" data-pgp-rango="14">Últimos 14 días</button><button type="button" class="pgp-btn" data-pgp-rango="30">Últimos 30 días</button>'
            + '<button type="button" class="pgp-btn p" id="pgp-ir"' + (ST.estado === 'cargando' ? ' disabled' : '') + '>' + (ST.estado === 'cargando' ? 'Cargando…' : 'Actualizar') + '</button></div></div>';
        if (ST.estado === 'cargando' && !ST.datos) html += '<div class="pgp-card">Leyendo el GPS de los camiones… puede tardar unos segundos.</div>';
        if (ST.error) html += '<div class="pgp-error" role="alert">' + esc(ST.error) + '</div>';
        if (ST.datos) {
            var r = ST.datos.resumen;
            html += resumenHtml(r)
                + '<div class="pgp-hist" style="margin-bottom:16px">' + histograma('Salidas de la planta por hora', r.salidas_por_hora, '') + histograma('Llegadas a la planta por hora', r.llegadas_por_hora, 'l') + '</div>'
                + porCamionHtml(r) + detalleHtml(ST.datos);
            if (ST.datos.errores && ST.datos.errores.length) html += '<div class="pgp-nota">No se pudieron leer algunos días: ' + esc(ST.datos.errores.join(' · ')) + '</div>';
        }
        raiz.innerHTML = html + '</div>';
    }

    async function cargar() {
        ST.estado = 'cargando'; ST.error = '';
        pintar();
        try {
            var r = await fetch('/api/asistencia/gps/planta/?desde=' + ST.desde + '&hasta=' + ST.hasta, { headers: { 'Authorization': 'Bearer ' + token() } });
            var d = await r.json().catch(function () { return {}; });
            if (!r.ok) throw new Error(d.detail || 'No se pudo leer el GPS.');
            ST.datos = d;
            if (ST.camion && d.camiones.indexOf(ST.camion) < 0) ST.camion = '';
        } catch (e) { ST.error = e.message || 'No se pudo leer el GPS.'; }
        ST.estado = 'listo';
        pintar();
    }

    function rango(n) { ST.hasta = restar(hoy(), 1); ST.desde = restar(ST.hasta, n - 1); }

    function alClic(e) {
        var el = e.target;
        var b = el.closest && el.closest('#planta-gps-container');
        if (!b) return;
        var r = el.closest('[data-pgp-rango]');
        if (r) { rango(Number(r.getAttribute('data-pgp-rango'))); cargar(); return; }
        if (el.closest('#pgp-ir')) {
            var d = document.getElementById('pgp-desde').value, h = document.getElementById('pgp-hasta').value;
            if (d && h) { ST.desde = d; ST.hasta = h; }
            cargar();
            return;
        }
        var th = el.closest('[data-pgp-ord]');
        if (th) { var k = th.getAttribute('data-pgp-ord'); ST.orden = { k: k, desc: ST.orden.k === k ? !ST.orden.desc : (k === 'fecha' || k !== 'patente' && k !== 'chofer') }; pintar(); }
    }

    function init() {
        estilos();
        var raiz = document.getElementById('planta-gps-container');
        if (!raiz || raiz.getAttribute('data-listo')) return;
        raiz.setAttribute('data-listo', '1');
        if (!ST.desde) rango(14);
        document.addEventListener('click', alClic);
        raiz.addEventListener('change', function (e) { if (e.target && e.target.id === 'pgp-camion') { ST.camion = e.target.value; pintar(); } });
        pintar();
        cargar();
    }

    // Se carga la primera vez que se muestra la pestaña Flota (no antes: cada lectura consulta el GPS de 9 camiones)
    function vigilar() {
        var pane = document.getElementById('tab-flota-aguacol');
        if (!pane) return;
        var revisar = function () { if (pane.classList.contains('active') || pane.classList.contains('show')) init(); };
        new MutationObserver(revisar).observe(pane, { attributes: true, attributeFilter: ['class'] });
        revisar();
    }

    window.PlantaGps = { init: init };
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', vigilar); else vigilar();
})();

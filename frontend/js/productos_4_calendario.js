// productos_4_calendario.js - Pestaña Calendario de 4 Productos (04-12-2026): qué días se evalúan para el beneficio
// de cada mes y qué días se entrega en cada área. La ve quien entra a 4 Productos. Desde el 07-12-2026 cada mes se
// programa de una vez con el asistente «Programar mes» (permiso «productos_4.entregas»; cambiar los días que se evalúan
// pide además «productos_4.calendario»): evaluación, rango de entrega de cada área y qué pasa con quien no retiró.
// Las reglas viven en el servidor (productos_4_ciclos.py y productos_4_entregas.py): aquí se muestran, se adelanta
// cómo queda y se avisa lo que el servidor rechaza.
// Se arma con cadenas, sin plantillas, porque el minificador del servidor las rompe.
(function () {
    'use strict';

    var MESES = ['Enero', 'Febrero', 'Marzo', 'Abril', 'Mayo', 'Junio', 'Julio', 'Agosto', 'Septiembre', 'Octubre',
        'Noviembre', 'Diciembre'];
    var DIAS = ['L', 'M', 'M', 'J', 'V', 'S', 'D'];
    var ESTADOS = {
        abierto: 'Abierto', por_empezar: 'Por empezar', cerrado: 'Cerrado', cierre: 'Período de cierre', sin_ciclo: 'Sin ciclo'
    };
    // panel: null, «ed» (ciclo de un mes), «lote» (ciclos de varios meses) o «asis» (asistente «Programar mes»,
    // que usa «ed» para su paso 1)
    // vista: «meses» (las 12 tarjetas con su calendario) o «resumen» (09-12-2026: cada mes y sus fechas en una lista)
    var S = { anio: null, datos: null, panel: null, ed: null, lote: null, as: null, entMap: {}, vista: leerVista() };

    function leerVista() {
        try { return localStorage.getItem('p4c-vista') === 'resumen' ? 'resumen' : 'meses'; } catch (e) { return 'meses'; }
    }
    var COLORES = 8; // colores de área en productos-4.css (.p4a-0 … .p4a-7)

    function esc(x) { return window.Ayuda.esc(x == null ? '' : String(x)); }
    function pad(n) { return (n < 10 ? '0' : '') + n; }
    function iso(a, m, d) { return a + '-' + pad(m) + '-' + pad(d); }
    function diasDelMes(m, a) { return new Date(a, m, 0).getDate(); }
    function huecoInicial(m, a) { return (new Date(a, m - 1, 1).getDay() + 6) % 7; }
    function diaSemana(s) { return (new Date(s + 'T12:00:00').getDay() + 6) % 7; }
    function ddmm(s) { return window.Ayuda.ddmm(s); }
    function ddmmaaaa(s) { return s ? window.Ayuda.ddmm(s) + '-' + s.slice(0, 4) : ''; }
    function largo(s) {
        return new Date(s + 'T12:00:00').toLocaleDateString('es-CL', { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' });
    }
    // «martes 1 de diciembre» (con el año solo si no es el del mes que se programa)
    function corto(s, anio) {
        var o = { weekday: 'long', day: 'numeric', month: 'long' };
        if (+s.slice(0, 4) !== anio) o.year = 'numeric';
        return new Date(s + 'T12:00:00').toLocaleDateString('es-CL', o).replace(',', '');
    }
    function cuantos(a, b) {
        var ua = Date.UTC(+a.slice(0, 4), +a.slice(5, 7) - 1, +a.slice(8, 10));
        var ub = Date.UTC(+b.slice(0, 4), +b.slice(5, 7) - 1, +b.slice(8, 10));
        return Math.round((ub - ua) / 86400000) + 1;
    }
    function clave(m, a) { return a * 100 + m; }
    function anterior(m, a) { return m === 1 ? [12, a - 1] : [m - 1, a]; }
    function siguiente(m, a) { return m === 12 ? [1, a + 1] : [m + 1, a]; }
    function nombreMes(m, a) { return MESES[m - 1] + ' ' + a; }
    function aviso(texto, tipo) { if (typeof showToast === 'function') showToast(texto, tipo || 'success'); }
    function sumarDias(s, n) {
        return new Date(Date.UTC(+s.slice(0, 4), +s.slice(5, 7) - 1, +s.slice(8, 10) + n)).toISOString().slice(0, 10);
    }
    // «viernes 08-01-2027» (los nombres de los días vienen del servidor)
    function fechaLarga(s) {
        var ds = (S.datos && S.datos.dias_semana) || [];
        return ((ds[diaSemana(s)] || '') + ' ' + ddmmaaaa(s)).trim();
    }
    function colorDe(id) {
        var as = (S.datos && S.datos.areas_entrega) || [];
        for (var i = 0; i < as.length; i++) if (as[i].id === id) return 'p4a-' + (i % COLORES);
        return 'p4a-' + (Math.abs(+id || 0) % COLORES);
    }

    function api(url, metodo, cuerpo) {
        var o = { method: metodo || 'GET', headers: { 'Authorization': 'Bearer ' + localStorage.getItem('access_token') } };
        if (cuerpo) { o.headers['Content-Type'] = 'application/json'; o.body = JSON.stringify(cuerpo); }
        return fetch(url, o).then(function (r) {
            return r.json().catch(function () { return {}; }).then(function (d) {
                if (!r.ok) throw new Error(typeof (d && d.detail) === 'string' ? d.detail : 'No se pudo completar. Revise los datos.');
                return d;
            });
        });
    }

    // ---------- Datos ----------

    function dueno(s) {
        var ms = (S.datos && S.datos.meses) || [];
        for (var i = 0; i < ms.length; i++) {
            if (ms[i].inicio && ms[i].inicio <= s && s <= ms[i].fin) return ms[i];
        }
        return null;
    }

    function feriado(s) {
        var fs = (S.datos && S.datos.feriados) || [];
        for (var i = 0; i < fs.length; i++) if (fs[i].fecha === s) return fs[i];
        return null;
    }

    function mesDe(m, a) {
        var ms = (S.datos && S.datos.meses) || [];
        for (var i = 0; i < ms.length; i++) if (ms[i].mes === m && ms[i].anio === a) return ms[i];
        return null;
    }

    function cargar(anio) {
        var raiz = document.getElementById('p4-calendario');
        if (!raiz) return Promise.resolve();
        enlazar(raiz);
        if (anio) S.anio = anio;
        if (!S.anio) {
            var pa = (typeof Productos4Module !== 'undefined' && Productos4Module.periodoActivo) || null;
            S.anio = (pa && pa.anio) || new Date().getFullYear();
        }
        if (!S.datos || S.datos.anio !== S.anio) raiz.innerHTML = '<div class="p4c-cargando" role="status">Cargando el calendario…</div>';
        return api('/api/productos-4/calendario?anio=' + S.anio).then(function (d) {
            S.datos = d;
            pintar();
        }).catch(function (e) {
            raiz.innerHTML = '<div class="p4c-err" role="alert">' + esc(e.message) + '</div>';
        });
    }

    function alGuardar() {
        // La cabecera de 4 Productos (estado del mes elegido) también cambia
        if (typeof Productos4Module !== 'undefined' && Productos4Module.verificarEstadoPeriodo) Productos4Module.verificarEstadoPeriodo();
        return cargar();
    }

    // ---------- Pintar ----------

    function pintar() {
        var raiz = document.getElementById('p4-calendario');
        if (!raiz || !S.datos) return;
        var d = S.datos;
        var meses = d.meses.filter(function (m) { return m.anio === d.anio; });
        S.entMap = {};
        d.meses.forEach(function (m) {
            ((m.entrega && m.entrega.dias) || []).forEach(function (x) {
                (S.entMap[x.fecha] = S.entMap[x.fecha] || []).push({ nombre: m.nombre, area: x.area });
            });
        });
        var resumen = S.vista === 'resumen';
        raiz.innerHTML = '<section class="p4c" aria-label="Calendario de 4 Productos">'
            + cabecera(d) + notaRegla(d) + (resumen ? '' : leyenda())
            + '<div id="p4c-panel">' + panel() + '</div>'
            + (resumen ? resumenDelAnio(meses) : '<div class="p4c-anio">' + meses.map(tarjetaMes).join('') + '</div>')
            + '</section>';
    }

    function repintarPanel(enfocar) {
        var caja = document.getElementById('p4c-panel');
        if (!caja) return pintar();
        caja.innerHTML = panel();
        var activo = document.querySelector('.p4c-mes-activo');
        document.querySelectorAll('.p4c-mes').forEach(function (n) { n.classList.remove('p4c-mes-activo'); });
        if (activo && S.panel !== 'ed') activo.classList.remove('p4c-mes-activo');
        var sel = (S.panel === 'ed' && S.ed) || (S.panel === 'asis' && S.as);
        if (sel) {
            var t = document.querySelector('.p4c-mes[data-mes="' + sel.mes + '"][data-anio="' + sel.anio + '"]');
            if (t) t.classList.add('p4c-mes-activo');
        }
        if (enfocar) {
            var b = caja.querySelector(enfocar);
            if (b) b.focus();
        }
    }

    function cabecera(d) {
        var falta = [];
        if (!d.puede_programar) falta.push('«Calendario»');
        if (!d.puede_programar_entregas) falta.push('«Entregas por área»');
        return '<header class="p4c-cab"><div class="p4c-cab-txt"><h3 class="p4c-tit">Ciclos y entregas ' + d.anio + '</h3>'
            + '<p class="p4c-sub">Qué días se evalúan para el beneficio de cada mes y cuándo se entrega en cada área.' + (d.puede_programar_entregas ? ' Con «Programar mes», en la tarjeta de cada mes, se deja todo listo de una vez.' : '') + '</p></div>'
            + '<div class="p4c-acc">' + selectorVista()
            + '<div class="p4c-seg" role="group" aria-label="Año">'
            + '<button type="button" data-acc="anio" data-delta="-1" aria-label="Año anterior"><i class="bi bi-chevron-left" aria-hidden="true"></i></button>'
            + '<b class="p4c-seg-anio">' + d.anio + '</b>'
            + '<button type="button" data-acc="anio" data-delta="1" aria-label="Año siguiente"><i class="bi bi-chevron-right" aria-hidden="true"></i></button></div>'
            + (d.puede_programar ? '<button type="button" class="p4c-btn p4c-btn-pri" data-acc="lote"><i class="bi bi-calendar-plus" aria-hidden="true"></i>Programar varios meses</button>' : '')
            + '</div></header>'
            + (falta.length ? '<div class="p4c-nota">Para programar ' + (d.puede_programar ? 'los días de entrega' : d.puede_programar_entregas ? 'los ciclos' : 'los ciclos y los días de entrega')
                + ' se necesita el permiso ' + falta.join(' y ') + ' de 4 Productos (Configuración → Seguridad).</div>' : '');
    }

    // La regla que vale para todos los meses, a la vista (se cambia en el paso 3 de «Programar mes»)
    function notaRegla(d) {
        var r = d.reglas_entrega || {}, op = r.opciones_sin_retirar || {};
        if (!r.completas) return '';
        return '<p class="p4c-regla"><i class="bi bi-truck" aria-hidden="true"></i><span>Quien no retiró cuando se cierra la entrega: <b>'
            + esc((op[r.sin_retirar] || '').toLowerCase()) + '</b>. Vale para todos los meses.</span></p>';
    }

    function leyenda() {
        var item = function (cls, txt) { return '<li><i class="p4c-muestra ' + cls + '" aria-hidden="true"></i>' + txt + '</li>'; };
        return '<ul class="p4c-leyenda" aria-label="Qué significa cada color">'
            + item('p4d-ciclo', 'Días del ciclo del mes') + item('p4d-cierre', 'Medido con el período de cierre')
            + item('p4d-otro', 'Cuenta para el mes de al lado') + item('p4d-nada', 'No cuenta en ningún mes')
            + item('p4d-ent', 'Día de entrega') + item('p4d-hoy', 'Hoy') + item('p4d-fer', 'Feriado') + '</ul>';
    }

    function notaDelMes(m) {
        if (m.estado === 'abierto') return 'Se puede pedir hasta el ' + ddmm(m.fin) + '; al terminar ese día se cierra sola.';
        if (m.estado === 'por_empezar') return 'Se puede pedir desde el ' + ddmm(m.inicio) + '.';
        if (m.estado === 'cerrado') return 'Se cerró sola el ' + ddmmaaaa(m.fin) + '.';
        if (m.estado === 'sin_ciclo') return 'Falta programar sus días: mientras tanto no se puede pedir.';
        return 'Como antes: se cierra a mano.';
    }

    function tarjetaMes(m) {
        var activo = (S.panel === 'ed' || S.panel === 'asis') && S.ed && S.ed.mes === m.mes && S.ed.anio === m.anio;
        var hoy = S.datos.hoy;
        var esHoy = hoy.slice(0, 7) === iso(m.anio, m.mes, 1).slice(0, 7);
        var rango = m.inicio ? ddmm(m.inicio) + ' al ' + ddmm(m.fin) + ' · ' + cuantos(m.inicio, m.fin) + ' días' : 'Sin días programados';
        var boton = botonCiclo(m);
        return '<article class="p4c-mes' + (activo ? ' p4c-mes-activo' : '') + (esHoy ? ' p4c-mes-hoy' : '') + '" data-mes="' + m.mes + '" data-anio="' + m.anio + '" aria-label="' + esc(nombreMes(m.mes, m.anio)) + '">'
            + '<div class="p4c-mes-cab"><b class="p4c-mes-nom">' + MESES[m.mes - 1] + '</b><b class="p4c-est p4c-est-' + m.estado + '">' + esc(ESTADOS[m.estado] || '') + '</b></div>'
            + '<div class="p4c-mes-rango">' + esc(rango) + '</div>'
            + grilla(m.mes, m.anio, m, false)
            + '<div class="p4c-mes-pie"><small class="p4c-mes-nota">' + esc(notaDelMes(m)) + '</small>' + boton + '</div>'
            + lineaEntrega(m)
            + '</article>';
    }

    // Quien solo tiene «Calendario» cambia o programa el ciclo con el editor del mes
    function botonCiclo(m) {
        if (!S.datos.puede_programar || S.datos.puede_programar_entregas) return '';
        if (m.origen === 'ciclo' && m.cambia_fin) return '<button type="button" class="p4c-btn p4c-btn-mini" data-acc="editar" data-mes="' + m.mes + '" data-anio="' + m.anio + '">Cambiar</button>';
        if (m.origen !== 'ciclo' && iso(m.anio, m.mes, diasDelMes(m.mes, m.anio)) >= S.datos.hoy) {
            return '<button type="button" class="p4c-btn p4c-btn-mini p4c-btn-ent" data-acc="editar" data-mes="' + m.mes + '" data-anio="' + m.anio + '">Programar</button>';
        }
        return '';
    }

    var EST_ENTREGA = { por_empezar: 'Por empezar', abierta: 'Abierta', cerrada: 'Cerrada' };

    function lineaEntrega(m) {
        var e = m.entrega, puede = puedeAsistente(m);
        if (!e && !puede) return '';
        var fechas = [], areas = {};
        ((e && e.dias) || []).forEach(function (x) { if (fechas.indexOf(x.fecha) < 0) fechas.push(x.fecha); areas[x.area_id] = true; });
        fechas.sort();
        var n = Object.keys(areas).length;
        var txt = !e ? 'Sin programar' : !fechas.length ? 'Entrega sin días'
            : 'Entrega ' + (fechas.length === 1 ? 'el ' + ddmm(fechas[0]) : 'del ' + ddmm(fechas[0]) + ' al ' + ddmm(fechas[fechas.length - 1])) + ' · ' + n + (n === 1 ? ' área' : ' áreas');
        var est = e && fechas.length && EST_ENTREGA[e.estado] && e.estado !== 'por_empezar' ? '<b class="p4c-ent-est p4c-ent-est-' + e.estado + '">' + EST_ENTREGA[e.estado] + '</b>' : '';
        var boton = puede ? botonAsistente(m) : '';
        return '<div class="p4c-mes-ent"' + (e ? ' title="' + esc(e.mensaje) + '"' : '') + '><i class="bi bi-truck" aria-hidden="true"></i>'
            + '<span class="p4c-mes-ent-txt">' + esc(txt) + est + chipProgramacion(m) + '</span>' + boton + '</div>';
    }

    function chipProgramacion(m) {
        var prog = m.entrega ? estadoProgramacion(m) : null;
        return prog ? '<b class="p4c-prog p4c-prog-' + prog.cls + '">' + (prog.cls === 'listo' ? '<i class="bi bi-check-circle-fill" aria-hidden="true"></i>' : '') + esc(prog.txt) + '</b>' : '';
    }

    function botonAsistente(m) {
        var prog = m.entrega ? estadoProgramacion(m) : null, listo = !!(prog && prog.cls === 'listo');
        return '<button type="button" class="p4c-btn p4c-btn-mini' + (listo ? '' : ' p4c-btn-pri') + '" data-acc="asis" data-mes="' + m.mes + '" data-anio="' + m.anio + '">'
            + (listo ? 'Cambiar' : 'Programar mes') + '</button>';
    }

    // ---------- Resumen de fechas (09-12-2026): cada mes del año, lo que se evalúa y la entrega de cada área, a la vista ----------

    function selectorVista() {
        var b = function (v, icono, txt) {
            return '<button type="button" data-acc="vista" data-vista="' + v + '" aria-pressed="' + (S.vista === v ? 'true' : 'false') + '">'
                + '<i class="bi ' + icono + '" aria-hidden="true"></i>' + txt + '</button>';
        };
        return '<div class="p4c-vista" role="group" aria-label="Cómo ver el año">' + b('meses', 'bi-calendar3', 'Meses') + b('resumen', 'bi-list-ul', 'Resumen de fechas') + '</div>';
    }

    function cambiarVista(v) {
        if (v === S.vista) return;
        S.vista = v;
        try { localStorage.setItem('p4c-vista', v); } catch (e) { /* sin almacenamiento: vale solo mientras siga abierta */ }
        pintar();
        var b = document.querySelector('#p4-calendario [data-acc="vista"][data-vista="' + v + '"]');
        if (b) b.focus();
    }

    // «lun 04-01» y «lunes 04-01» (con el año cuando no es el del mes)
    function diaCorto(s) {
        var ds = (S.datos && S.datos.dias_semana) || [];
        return ((ds[diaSemana(s)] || '').slice(0, 3) + ' ' + ddmm(s)).trim();
    }
    function diaMedio(s, anio) {
        var ds = (S.datos && S.datos.dias_semana) || [];
        return ((ds[diaSemana(s)] || '') + ' ' + (+s.slice(0, 4) === anio ? ddmm(s) : ddmmaaaa(s))).trim();
    }

    // Las áreas del mes agrupadas por su rango de entrega: las que empiezan y terminan el mismo día van juntas
    function gruposEntrega(m) {
        var rangos = rangosGuardados(m), nombres = {}, cuenta = {}, g = {};
        ((m.entrega && m.entrega.dias) || []).forEach(function (x) {
            nombres[x.area_id] = x.area;
            cuenta[x.area_id] = (cuenta[x.area_id] || 0) + 1;
        });
        Object.keys(rangos).forEach(function (k) {
            var r = rangos[k], c = r.desde + '|' + r.hasta;
            (g[c] = g[c] || { desde: r.desde, hasta: r.hasta, areas: [] }).areas.push({
                id: +k, nombre: nombres[k] || '', dias: cuenta[k], seguidos: cuenta[k] === cuantos(r.desde, r.hasta) });
        });
        return Object.keys(g).sort().map(function (c) {
            g[c].areas.sort(function (a, b) { return a.nombre.localeCompare(b.nombre, 'es'); });
            return g[c];
        });
    }

    // Los meses seguidos medidos con el período de cierre van en una sola fila, para que se vean los que tienen ciclo
    function resumenDelAnio(meses) {
        var filas = [], tramo = [];
        var soltar = function () {
            if (tramo.length === 1) filas.push(filaResumen(tramo[0]));
            else if (tramo.length) filas.push(filaCierres(tramo));
            tramo = [];
        };
        meses.forEach(function (m) {
            if (m.estado === 'cierre') tramo.push(m);
            else { soltar(); filas.push(filaResumen(m)); }
        });
        soltar();
        return '<ol class="p4r" aria-label="' + esc('Resumen de fechas ' + S.datos.anio) + '">' + filas.join('') + '</ol>';
    }

    function filaCierres(ms) {
        var a = ms[0], b = ms[ms.length - 1], nombre = MESES[a.mes - 1] + ' a ' + MESES[b.mes - 1];
        return '<li class="p4r-mes p4r-suave" aria-label="' + esc(nombre + ' ' + a.anio) + '">'
            + '<div class="p4r-cab"><b class="p4r-nom">' + esc(nombre) + '</b><b class="p4c-est p4c-est-cierre">' + esc(ESTADOS.cierre) + '</b></div>'
            + '<dl class="p4r-datos"><div class="p4r-fila"><dt>Se evalúa</dt><dd><div class="p4r-linea"><span class="p4r-fecha">'
            + esc('Cada mes con su período de cierre: del ' + ddmmaaaa(a.inicio) + ' al ' + ddmmaaaa(b.fin)) + '</span>'
            + '<span class="p4r-dias">' + ms.length + ' meses</span></div>'
            + '<small class="p4r-nota">Como antes: se cierran a mano y se entregan cualquier día.</small></dd></div></dl>'
            + '<div class="p4r-acc"></div></li>';
    }

    function filaResumen(m) {
        var ciclo = m.origen === 'ciclo';
        var esHoy = S.datos.hoy.slice(0, 7) === iso(m.anio, m.mes, 1).slice(0, 7);
        var acc = puedeAsistente(m) ? botonAsistente(m) : botonCiclo(m);
        return '<li class="p4r-mes' + (esHoy ? ' p4r-hoy' : '') + (ciclo ? '' : ' p4r-suave') + '" aria-label="' + esc(nombreMes(m.mes, m.anio)) + '">'
            + '<div class="p4r-cab"><b class="p4r-nom">' + MESES[m.mes - 1] + '</b><b class="p4c-est p4c-est-' + m.estado + '">' + esc(ESTADOS[m.estado] || '') + '</b></div>'
            + '<dl class="p4r-datos">' + evaluacionResumen(m) + (ciclo ? entregaResumen(m) : '') + '</dl>'
            + '<div class="p4r-acc">' + acc + '</div></li>';
    }

    function evaluacionResumen(m) {
        var ciclo = m.origen === 'ciclo', linea, nota;
        if (!m.inicio) linea = '<span class="p4r-txt">Sin días programados</span>';
        else linea = '<span class="p4r-fecha">' + esc(ciclo ? 'del ' + diaMedio(m.inicio, m.anio) + ' al ' + diaMedio(m.fin, m.anio) : 'del ' + ddmm(m.inicio) + ' al ' + ddmm(m.fin)) + '</span>'
            + '<span class="p4r-dias">' + cuantos(m.inicio, m.fin) + ' días</span>';
        nota = m.estado === 'cierre' ? 'Como antes: se cierra a mano y se entrega cualquier día.' : notaDelMes(m);
        return '<div class="p4r-fila"><dt>Se evalúa</dt><dd><div class="p4r-linea">' + linea + '</div><small class="p4r-nota">' + esc(nota) + '</small></dd></div>';
    }

    function entregaResumen(m) {
        var e = m.entrega, dias = (e && e.dias) || [];
        if (!dias.length) {
            return '<div class="p4r-fila"><dt>Entrega</dt><dd><div class="p4r-linea"><span class="p4r-txt">Sin días de entrega</span>' + chipProgramacion(m) + '</div>'
                + '<small class="p4r-nota">Mientras tanto se entrega como antes, cualquier día y sin cierre.</small></dd></div>';
        }
        var est = EST_ENTREGA[e.estado] && e.estado !== 'por_empezar' ? '<b class="p4c-ent-est p4c-ent-est-' + e.estado + '">' + EST_ENTREGA[e.estado] + '</b>' : '';
        var con = rangosGuardados(m);
        var faltan = ((S.datos.areas_entrega) || []).filter(function (a) { return !con[a.id]; }).map(function (a) { return a.nombre; });
        var lista = gruposEntrega(m).map(function (g) {
            var cuando = diaCorto(g.desde) + (g.hasta !== e.ultimo_dia ? ' → ' + diaCorto(g.hasta) : '');
            return '<li><span class="p4r-cuando">' + esc(cuando) + '</span><span class="p4r-areas">' + g.areas.map(function (a) {
                return '<span class="p4r-area ' + colorDe(a.id) + '"><i class="p4c-chip-c" aria-hidden="true"></i>' + esc(a.nombre)
                    + (a.seguidos ? '' : '<small>' + a.dias + (a.dias === 1 ? ' día' : ' días') + '</small>') + '</span>';
            }).join('') + '</span></li>';
        }).join('');
        return '<div class="p4r-fila"><dt>Entrega</dt><dd>'
            + '<div class="p4r-linea"><span class="p4r-fecha">' + esc('del ' + diaMedio(e.primer_dia, m.anio) + ' al ' + diaMedio(e.ultimo_dia, m.anio)) + '</span>' + est + chipProgramacion(m) + '</div>'
            + '<p class="p4r-sub">Día oficial de cada área</p><ul class="p4r-grupos">' + lista + '</ul>'
            + (faltan.length ? '<p class="p4r-faltan"><i class="bi bi-exclamation-circle" aria-hidden="true"></i><span>Sin días propios: ' + esc(faltan.join(', ')) + '</span></p>' : '')
            + '<small class="p4r-nota">' + esc((e.estado === 'cerrada' ? 'Se cerró ' : 'Se cierra ') + (e.texto_cierre || '') + '. Cualquiera puede retirar en cualquiera de esos días.') + '</small>'
            + '</dd></div>';
    }

    function grilla(mes, anio, propio, editor) {
        var h = '<div class="p4c-grilla' + (editor ? ' p4c-grilla-ed' : '') + '">';
        DIAS.forEach(function (d, i) { h += '<div class="p4c-dsem' + (i === 6 ? ' p4c-dsem-dom' : '') + '" aria-hidden="true">' + d + '</div>'; });
        for (var b = 0; b < huecoInicial(mes, anio); b++) h += '<div class="p4c-hueco" aria-hidden="true"></div>';
        for (var d = 1; d <= diasDelMes(mes, anio); d++) {
            var s = iso(anio, mes, d);
            h += editor === 'asis' ? diaAsis(s) : editor ? diaEditor(s) : diaVista(s, propio);
        }
        return h + '</div>';
    }

    function diaVista(s, m) {
        var o = dueno(s), cls = 'p4d', tit = [ddmmaaaa(s)];
        if (o && o.mes === m.mes && o.anio === m.anio) {
            cls += o.origen === 'ciclo' ? ' p4d-ciclo' : ' p4d-cierre';
            if (s === o.inicio) cls += ' p4d-ini';
            if (s === o.fin) cls += ' p4d-fin';
            tit.push(o.origen === 'ciclo' ? 'día del ciclo' : 'período de cierre');
        } else if (o) {
            cls += ' p4d-otro';
            tit.push('cuenta para ' + nombreMes(o.mes, o.anio));
        } else {
            cls += ' p4d-nada';
            tit.push('no cuenta en ningún mes');
        }
        if (s === S.datos.hoy) { cls += ' p4d-hoy'; tit.push('hoy'); }
        var f = feriado(s);
        if (f) { cls += ' p4d-fer'; tit.push('feriado' + (f.nombre ? ': ' + f.nombre : '')); }
        if (diaSemana(s) === 6) cls += ' p4d-dom';
        var ents = S.entMap[s], marca = '';
        if (ents) {
            cls += ' p4d-ent';
            marca = '<i class="p4d-ent-m" aria-hidden="true"></i>';
            var porMes = {};
            ents.forEach(function (x) { (porMes[x.nombre] = porMes[x.nombre] || []).push(x.area); });
            Object.keys(porMes).forEach(function (k) { tit.push('entrega de ' + k + ': ' + porMes[k].join(', ')); });
        }
        return '<div class="' + cls + '" title="' + esc(tit.join(' · ')) + '">' + (+s.slice(8)) + marca + '</div>';
    }

    // ---------- Un mes: elegir el primer y el último día ----------

    function bloqueoDelDia(s) {
        var e = S.ed, o = dueno(s);
        if (o && !(o.mes === e.mes && o.anio === e.anio)) {
            if (o.origen === 'ciclo') return 'es del ciclo de ' + nombreMes(o.mes, o.anio);
            if (o.origen === 'cierre' && clave(o.mes, o.anio) < clave(e.mes, e.anio)) return 'es de ' + nombreMes(o.mes, o.anio) + ', medido con el período de cierre';
        }
        if (e.fijoIni && s < S.datos.hoy) return 'el ciclo ya empezó: el último día va de hoy en adelante';
        return '';
    }

    function diaEditor(s) {
        var e = S.ed, cls = 'p4e', no = bloqueoDelDia(s);
        var enSel = e.ini && e.fin && e.ini <= s && s <= e.fin;
        if (enSel) cls += ' p4e-sel';
        if (s === e.ini) cls += ' p4e-ini';
        if (s === e.fin || (s === e.ini && !e.fin)) cls += ' p4e-fin';
        if (s === S.datos.hoy) cls += ' p4e-hoy';
        if (feriado(s)) cls += ' p4e-fer';
        if (diaSemana(s) === 6) cls += ' p4e-dom';
        if (no) cls += ' p4e-no';
        var etiqueta = largo(s) + (no ? ': ' + no : '') + (feriado(s) ? ', feriado' : '');
        return '<button type="button" class="' + cls + '" data-acc="dia" data-iso="' + s + '"' + (no ? ' disabled' : '')
            + ' aria-pressed="' + (enSel || s === e.ini ? 'true' : 'false') + '" aria-label="' + esc(etiqueta) + '" title="' + esc(ddmmaaaa(s) + (no ? ': ' + no : '')) + '">'
            + (+s.slice(8)) + '</button>';
    }

    function cruceDeLaEleccion() {
        var e = S.ed;
        if (!e.ini || !e.fin) return '';
        var d = new Date(e.ini + 'T12:00:00'), fin = new Date(e.fin + 'T12:00:00');
        while (d <= fin) {
            var s = iso(d.getFullYear(), d.getMonth() + 1, d.getDate()), no = bloqueoDelDia(s);
            if (no && !(e.fijoIni && s < S.datos.hoy)) return 'El ' + ddmmaaaa(s) + ' ' + no + ': un día no puede contar en dos meses.';
            d.setDate(d.getDate() + 1);
        }
        return '';
    }

    function panelEditor() {
        var e = S.ed, nombre = nombreMes(e.mes, e.anio);
        var meses = [anterior(e.mes, e.anio), [e.mes, e.anio], siguiente(e.mes, e.anio)];
        var resumen;
        if (e.ini && e.fin) {
            resumen = '<div class="p4c-res"><div class="p4c-res-rango"><small>Desde el</small>' + esc(corto(e.ini, e.anio))
                + '<small>hasta el</small>' + esc(corto(e.fin, e.anio)) + '</div>'
                + '<div class="p4c-res-dias">' + cuantos(e.ini, e.fin) + ' días</div></div>';
        } else {
            resumen = '<div class="p4c-res p4c-res-vacio">' + (e.ini ? 'Ahora elija el último día.' : 'Haga clic en el primer día y después en el último.') + '</div>';
        }
        var cruce = cruceDeLaEleccion();
        var error = e.error || cruce;
        return '<div class="p4c-panel" role="region" aria-labelledby="p4c-ed-tit">'
            + '<div class="p4c-panel-cab"><h4 class="p4c-panel-tit" id="p4c-ed-tit" tabindex="-1">' + (e.nuevo ? 'Programar el ciclo de ' : 'Cambiar el ciclo de ') + esc(nombre) + '</h4>'
            + '<button type="button" class="p4c-x" data-acc="cerrar" aria-label="Cerrar sin guardar"><i class="bi bi-x-lg" aria-hidden="true"></i></button></div>'
            + '<div class="p4c-ed"><div class="p4c-ed-meses">'
            + meses.map(function (x) {
                return '<div class="p4c-ed-mes' + (x[0] === e.mes && x[1] === e.anio ? ' p4c-ed-mes-propio' : '') + '"><div class="p4c-ed-mes-nom">' + nombreMes(x[0], x[1]) + '</div>' + grilla(x[0], x[1], null, true) + '</div>';
            }).join('')
            + '</div><div class="p4c-ed-lado">' + resumen
            + '<div class="p4c-campos"><label class="p4c-campo">Primer día<input type="date" class="p4c-inp" data-campo="ini" value="' + (e.ini || '') + '"' + (e.fijoIni ? ' disabled' : '') + '></label>'
            + '<label class="p4c-campo">Último día<input type="date" class="p4c-inp" data-campo="fin" value="' + (e.fin || '') + '"></label></div>'
            + (e.fijoIni ? '' : '<button type="button" class="p4c-btn p4c-btn-mini" data-acc="mes-completo">Todo ' + MESES[e.mes - 1].toLowerCase() + ' (del 1 al ' + diasDelMes(e.mes, e.anio) + ')</button>')
            + '<ul class="p4c-reglas"><li>La elección de productos se cierra sola al terminar el último día.</li>'
            + '<li>Quien pide y después falta queda bloqueado, aunque ya haya pedido.</li>'
            + (e.fijoIni ? '<li>Este ciclo ya empezó: solo se puede mover su último día, de hoy en adelante.</li>' : '<li>Un día no puede contar en dos meses.</li>') + '</ul>'
            + (error ? '<div class="p4c-err" role="alert">' + esc(error) + '</div>' : '')
            + '<div class="p4c-botones">'
            + (e.puedeQuitar ? '<button type="button" class="p4c-btn p4c-btn-borra" data-acc="quitar">Quitar ciclo</button>' : '')
            + '<span class="p4c-esp"></span><button type="button" class="p4c-btn" data-acc="cerrar">Cancelar</button>'
            + '<button type="button" class="p4c-btn p4c-btn-pri" data-acc="guardar"' + (!(e.ini && e.fin) || cruce || e.guardando ? ' disabled' : '') + '>'
            + (e.guardando ? 'Guardando…' : 'Guardar ciclo') + '</button></div>'
            + '</div></div></div>';
    }

    function abrirEditor(mes, anio) {
        var m = mesDe(mes, anio);
        if (!m) return;
        var ciclo = m.origen === 'ciclo';
        cerrarTodo();
        S.panel = 'ed';
        S.ed = { mes: mes, anio: anio, ini: ciclo ? m.inicio : null, fin: ciclo ? m.fin : null, nuevo: !ciclo,
            fijoIni: ciclo && !m.cambia_inicio, puedeQuitar: ciclo && m.se_quita, error: '', guardando: false };
        repintarPanel('#p4c-ed-tit');
        llevarAlPanel();
    }

    function llevarAlPanel() {
        var caja = document.getElementById('p4c-panel');
        if (!caja || !caja.scrollIntoView) return;
        var quieto = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
        caja.scrollIntoView({ behavior: quieto ? 'auto' : 'smooth', block: 'start' });
    }

    function elegirDia(s) {
        var e = S.ed;
        if (e.fijoIni) { if (s >= e.ini) e.fin = s; }
        else if (!e.ini || e.fin) { e.ini = s; e.fin = null; }
        else if (s < e.ini) { e.ini = s; }
        else { e.fin = s; }
        e.error = '';
        repintarPanel('[data-iso="' + s + '"]');
    }

    function guardar() {
        var e = S.ed;
        if (!e || !e.ini || !e.fin || e.guardando) return;
        e.guardando = true;
        e.error = '';
        repintarPanel();
        api('/api/productos-4/ciclos/' + e.anio + '/' + e.mes, 'PUT', { fecha_inicio: e.ini, fecha_fin: e.fin }).then(function (r) {
            aviso(r.message || 'Listo. Ciclo guardado.');
            S.panel = null;
            S.ed = null;
            return alGuardar();
        }).catch(function (err) {
            e.guardando = false;
            e.error = err.message;
            repintarPanel();
        });
    }

    function quitar() {
        var e = S.ed;
        if (!e) return;
        var hacer = function () {
            api('/api/productos-4/ciclos/' + e.anio + '/' + e.mes, 'DELETE').then(function (r) {
                aviso(r.message || 'Listo. Ciclo quitado.');
                S.panel = null;
                S.ed = null;
                return alGuardar();
            }).catch(function (err) { e.error = err.message; repintarPanel(); });
        };
        if (typeof Swal === 'undefined') return hacer();
        Swal.fire({
            title: '¿Quitar el ciclo de ' + nombreMes(e.mes, e.anio) + '?',
            text: 'El mes queda sin días programados y no se podrá pedir hasta que se programe de nuevo.',
            icon: 'warning', showCancelButton: true, confirmButtonText: 'Sí, quitar', cancelButtonText: 'No, dejarlo',
            confirmButtonColor: '#a3261c'
        }).then(function (r) { if (r.isConfirmed) hacer(); });
    }

    // ---------- Varios meses de una vez ----------

    function abrirLote() {
        var hoy = S.datos.hoy, m = +hoy.slice(5, 7), a = +hoy.slice(0, 4);
        // Parte en el primer mes desde hoy que todavía no tiene su ciclo (entre los que trae el calendario)
        var ms = S.datos.meses.filter(function (x) { return x.origen !== 'ciclo' && clave(x.mes, x.anio) >= clave(m, a); });
        if (ms.length) { m = ms[0].mes; a = ms[0].anio; }
        cerrarTodo();
        S.panel = 'lote';
        S.lote = { dm: m, da: a, hm: m, ha: a, modo: '', dd: '', dh: '', res: null, error: '', guardando: false };
        repintarPanel('#p4c-lote-tit');
        llevarAlPanel();
    }

    function selMes(campo, valor) {
        return '<select class="p4c-inp p4c-inp-mes" data-lote="' + campo + '" aria-label="Mes">' + MESES.map(function (n, i) {
            return '<option value="' + (i + 1) + '"' + (i + 1 === valor ? ' selected' : '') + '>' + n + '</option>';
        }).join('') + '</select>';
    }

    function selAnio(campo, valor) {
        var base = +S.datos.hoy.slice(0, 4), h = '';
        for (var a = base; a <= base + 3; a++) h += '<option value="' + a + '"' + (a === valor ? ' selected' : '') + '>' + a + '</option>';
        return '<select class="p4c-inp p4c-inp-anio" data-lote="' + campo + '" aria-label="Año">' + h + '</select>';
    }

    function panelLote() {
        var L = S.lote, res = L.res;
        var lista = '';
        if (res) {
            lista = '<div class="p4c-lote-res">'
                + (res.nuevos.length ? '<div class="p4c-lote-col"><div class="p4c-lote-col-tit">Se programan (' + res.nuevos.length + ')</div><ul>'
                    + res.nuevos.map(function (n) { return '<li><b>' + esc(n.nombre) + '</b><small>' + ddmmaaaa(n.inicio) + ' al ' + ddmmaaaa(n.fin) + ' · ' + cuantos(n.inicio, n.fin) + ' días</small></li>'; }).join('')
                    + '</ul></div>' : '<div class="p4c-lote-col"><div class="p4c-lote-col-tit">No hay meses nuevos que programar</div></div>')
                + (res.omitidos.length ? '<div class="p4c-lote-col"><div class="p4c-lote-col-tit">No se programan (' + res.omitidos.length + ')</div><ul>'
                    + res.omitidos.map(function (n) { return '<li><b>' + esc(n.nombre) + '</b><small>' + esc(n.motivo) + '</small></li>'; }).join('')
                    + '</ul></div>' : '')
                + '</div>';
        }
        var puedeVer = L.modo === 'mes' || (L.modo === 'tramo' && L.dd && L.dh);
        return '<div class="p4c-panel" role="region" aria-labelledby="p4c-lote-tit">'
            + '<div class="p4c-panel-cab"><h4 class="p4c-panel-tit" id="p4c-lote-tit" tabindex="-1">Programar varios meses</h4>'
            + '<button type="button" class="p4c-x" data-acc="cerrar" aria-label="Cerrar sin guardar"><i class="bi bi-x-lg" aria-hidden="true"></i></button></div>'
            + '<div class="p4c-lote">'
            + '<div class="p4c-lote-fila"><div class="p4c-campo">Desde<div class="p4c-par">' + selMes('dm', L.dm) + selAnio('da', L.da) + '</div></div>'
            + '<div class="p4c-campo">Hasta<div class="p4c-par">' + selMes('hm', L.hm) + selAnio('ha', L.ha) + '</div></div></div>'
            + '<fieldset class="p4c-modo"><legend>Días que se evalúan en cada mes</legend>'
            + '<label class="p4c-radio"><input type="radio" name="p4c-modo" value="mes" data-lote="modo"' + (L.modo === 'mes' ? ' checked' : '') + '>Del 1 al último día del mes</label>'
            + '<label class="p4c-radio"><input type="radio" name="p4c-modo" value="tramo" data-lote="modo"' + (L.modo === 'tramo' ? ' checked' : '') + '>Del día'
            + '<input type="number" min="1" max="31" inputmode="numeric" class="p4c-inp p4c-inp-dia" data-lote="dd" value="' + esc(L.dd) + '" aria-label="Día de inicio">al día'
            + '<input type="number" min="1" max="31" inputmode="numeric" class="p4c-inp p4c-inp-dia" data-lote="dh" value="' + esc(L.dh) + '" aria-label="Día de término"></label>'
            + '<small class="p4c-ayuda">Si el primer día es mayor que el último (por ejemplo, del 26 al 25), empieza en el mes anterior.</small></fieldset>'
            + '<small class="p4c-ayuda">Los meses que ya tienen su ciclo quedan como están. Primero se ve cómo queda; nada se guarda hasta confirmar.</small>'
            + lista
            + (L.error ? '<div class="p4c-err" role="alert">' + esc(L.error) + '</div>' : '')
            + '<div class="p4c-botones"><span class="p4c-esp"></span><button type="button" class="p4c-btn" data-acc="cerrar">Cancelar</button>'
            + (res && res.nuevos.length
                ? '<button type="button" class="p4c-btn p4c-btn-pri" data-acc="lote-guardar"' + (L.guardando ? ' disabled' : '') + '>' + (L.guardando ? 'Guardando…' : 'Guardar ' + res.nuevos.length + (res.nuevos.length === 1 ? ' ciclo' : ' ciclos')) + '</button>'
                : '<button type="button" class="p4c-btn p4c-btn-pri" data-acc="lote-ver"' + (puedeVer && !L.guardando ? '' : ' disabled') + '>Ver cómo queda</button>')
            + '</div></div></div>';
    }

    function pedidoLote(ensayo) {
        var L = S.lote;
        return { desde_mes: L.dm, desde_anio: L.da, hasta_mes: L.hm, hasta_anio: L.ha, modo: L.modo,
            dia_desde: L.modo === 'tramo' ? +L.dd : null, dia_hasta: L.modo === 'tramo' ? +L.dh : null, ensayo: ensayo };
    }

    function verLote() {
        var L = S.lote;
        L.error = '';
        L.guardando = true;
        repintarPanel();
        api('/api/productos-4/ciclos/lote', 'POST', pedidoLote(true)).then(function (r) {
            L.guardando = false;
            L.res = r;
            repintarPanel('[data-acc="lote-guardar"]');
        }).catch(function (err) { L.guardando = false; L.res = null; L.error = err.message; repintarPanel(); });
    }

    function guardarLote() {
        var L = S.lote;
        L.guardando = true;
        repintarPanel();
        api('/api/productos-4/ciclos/lote', 'POST', pedidoLote(false)).then(function (r) {
            var n = r.nuevos.length;
            aviso('Listo. ' + (n === 1 ? '1 ciclo programado.' : n + ' ciclos programados.'));
            S.panel = null;
            S.lote = null;
            return alGuardar();
        }).catch(function (err) { L.guardando = false; L.error = err.message; repintarPanel(); });
    }

    // ---------- Asistente «Programar mes» (07-12-2026): evaluación, entrega por área y revisar, todo de una vez ----------

    var PASOS = ['Evaluación', 'Entrega por área', 'Revisar y guardar'];

    // Las áreas que se programan: las del bono con personas activas, más las que ya tienen días guardados en el mes
    function areasDelMes(m) {
        var lista = ((S.datos.areas_entrega) || []).map(function (a) { return { id: a.id, nombre: a.nombre, personas: a.personas }; });
        var ya = {};
        lista.forEach(function (a) { ya[a.id] = true; });
        ((m && m.entrega && m.entrega.dias) || []).forEach(function (x) {
            if (!ya[x.area_id]) { ya[x.area_id] = true; lista.push({ id: x.area_id, nombre: x.area, personas: null }); }
        });
        return lista;
    }

    // Los días guardados de cada área como rango (del primero al último)
    function rangosGuardados(m) {
        var r = {};
        ((m && m.entrega && m.entrega.dias) || []).forEach(function (x) {
            var a = r[x.area_id] || (r[x.area_id] = { desde: x.fecha, hasta: x.fecha });
            if (x.fecha < a.desde) a.desde = x.fecha;
            if (x.fecha > a.hasta) a.hasta = x.fecha;
        });
        return r;
    }

    // Cómo va la programación del mes, para su tarjeta: «Listo» o lo que falta
    function estadoProgramacion(m) {
        var e = m.entrega;
        if (!e || e.estado === 'cerrada') return null;
        var con = rangosGuardados(m);
        var faltan = ((S.datos.areas_entrega) || []).filter(function (a) { return !con[a.id]; }).length;
        if (!(e.dias || []).length) return { cls: 'falta', txt: 'Falta la entrega' };
        if (faltan) return { cls: 'falta', txt: 'Falta: ' + faltan + (faltan === 1 ? ' área' : ' áreas') };
        if (!(S.datos.reglas_entrega || {}).completas) return { cls: 'falta', txt: 'Falta: quien no retiró' };
        return { cls: 'listo', txt: 'Listo' };
    }

    // Se puede abrir el asistente: el mes tiene ciclo y su entrega no se cerró, o todavía se le puede programar el ciclo
    function puedeAsistente(m) {
        if (!S.datos.puede_programar_entregas) return false;
        if (m.origen === 'ciclo') return !!(m.entrega && m.entrega.se_cambia);
        return !!S.datos.puede_programar && iso(m.anio, m.mes, diasDelMes(m.mes, m.anio)) >= S.datos.hoy;
    }

    function abrirAsistente(mes, anio) {
        var m = mesDe(mes, anio);
        if (!m) return;
        var ciclo = m.origen === 'ciclo';
        var r = S.datos.reglas_entrega || {}, ops = Object.keys(r.opciones_sin_retirar || {});
        var fijoCiclo = ciclo ? !m.cambia_fin || !S.datos.puede_programar : false;
        cerrarTodo();
        S.panel = 'asis';
        // El ciclo se elige con el mismo editor de «Programar»; si el mes no tiene, parte del 1 al último día
        S.ed = { mes: mes, anio: anio, ini: ciclo ? m.inicio : iso(anio, mes, 1), fin: ciclo ? m.fin : iso(anio, mes, diasDelMes(mes, anio)),
            nuevo: !ciclo, fijoIni: ciclo && !m.cambia_inicio, puedeQuitar: false, error: '', guardando: false };
        var areas = areasDelMes(m), rangos = rangosGuardados(m);
        Object.keys(rangos).forEach(function (k) { if (rangos[k].desde < S.datos.hoy) rangos[k].fijo = true; });
        // Parte por la primera área que todavía no tiene días (si todas tienen, por la primera)
        var sinDias = areas.filter(function (a) { return !rangos[a.id]; })[0] || areas[0];
        S.as = { mes: mes, anio: anio, nombre: nombreMes(mes, anio), paso: 1, fijoCiclo: fijoCiclo, areas: areas,
            rangos: rangos, area: sinDias ? sinDias.id : null, aviso: '',
            sin_retirar: r.sin_retirar || ops[0] || '', res: null, error: '', revisando: false, guardando: false };
        repintarPanel('#p4w-tit');
        llevarAlPanel();
    }

    function cicloListo() {
        return !!(S.ed && S.ed.ini && S.ed.fin && S.ed.ini <= S.ed.fin && !cruceDeLaEleccion());
    }

    function esperandoUltimo() {
        var A = S.as;
        return Object.keys(A.rangos).some(function (k) { return !A.rangos[k].hasta; });
    }

    function irAPaso(n) {
        var A = S.as;
        if (n === A.paso || n < 1 || n > 3) return;
        if (n >= 2 && !cicloListo()) return;
        if (n === 3 && esperandoUltimo()) return;
        A.paso = n;
        A.error = '';
        A.aviso = '';
        if (n === 3) return revisar();
        repintarPanel('#p4w-tit');
    }

    function pasos() {
        var A = S.as;
        return '<ol class="p4w-pasos">' + PASOS.map(function (t, i) {
            var n = i + 1, cls = n === A.paso ? ' p4w-actual' : n < A.paso ? ' p4w-hecho' : '';
            var puede = n < A.paso || (n === 2 && cicloListo()) || (n === 3 && cicloListo() && !esperandoUltimo());
            return '<li class="p4w-paso' + cls + '"' + (n === A.paso ? ' aria-current="step"' : '') + '>'
                + '<button type="button" data-acc="asis-paso" data-paso="' + n + '"' + (puede && n !== A.paso ? '' : ' disabled') + '>'
                + '<b class="p4w-num" aria-hidden="true">' + (n < A.paso ? '<i class="bi bi-check-lg"></i>' : n) + '</b>'
                + '<span><small>Paso ' + n + '</small>' + esc(t) + '</span></button></li>';
        }).join('') + '</ol>';
    }

    function panelAsistente() {
        var A = S.as, cuerpo = A.paso === 1 ? pasoEvaluacion() : A.paso === 2 ? pasoEntrega() : pasoRevisar();
        return '<div class="p4c-panel p4w" role="region" aria-labelledby="p4w-tit">'
            + '<div class="p4c-panel-cab"><h4 class="p4c-panel-tit" id="p4w-tit" tabindex="-1">Programar ' + esc(A.nombre) + '</h4>'
            + '<button type="button" class="p4c-x" data-acc="cerrar" aria-label="Cerrar sin guardar"><i class="bi bi-x-lg" aria-hidden="true"></i></button></div>'
            + pasos() + cuerpo + '</div>';
    }

    // Paso 1: los días que se evalúan
    function pasoEvaluacion() {
        var A = S.as, e = S.ed;
        var botones = '<div class="p4c-botones"><span class="p4c-esp"></span><button type="button" class="p4c-btn" data-acc="cerrar">Cancelar</button>'
            + '<button type="button" class="p4c-btn p4c-btn-pri" data-acc="asis-sig"' + (cicloListo() ? '' : ' disabled') + '>Siguiente: entrega por área<i class="bi bi-arrow-right" aria-hidden="true"></i></button></div>';
        if (A.fijoCiclo) {
            var m = mesDe(A.mes, A.anio);
            var porque = !m.cambia_fin ? 'Su elección ya se cerró: estos días no se cambian.'
                : 'Para cambiar estos días se necesita el permiso «Calendario» de 4 Productos.';
            return '<div class="p4w-cuerpo"><div class="p4w-fijo">'
                + '<div class="p4c-res"><div class="p4c-res-rango"><small>Se evalúa desde el</small>' + esc(corto(e.ini, e.anio))
                + '<small>hasta el</small>' + esc(corto(e.fin, e.anio)) + '</div><div class="p4c-res-dias">' + cuantos(e.ini, e.fin) + ' días</div></div>'
                + '<p class="p4c-ayuda">' + esc(porque) + '</p></div>' + botones + '</div>';
        }
        var meses = [anterior(e.mes, e.anio), [e.mes, e.anio], siguiente(e.mes, e.anio)];
        var resumen = e.ini && e.fin
            ? '<div class="p4c-res"><div class="p4c-res-rango"><small>Se evalúa desde el</small>' + esc(corto(e.ini, e.anio))
                + '<small>hasta el</small>' + esc(corto(e.fin, e.anio)) + '</div><div class="p4c-res-dias">' + cuantos(e.ini, e.fin) + ' días</div></div>'
            : '<div class="p4c-res p4c-res-vacio">' + (e.ini ? 'Ahora elija el último día.' : 'Haga clic en el primer día y después en el último.') + '</div>';
        var cruce = cruceDeLaEleccion();
        return '<div class="p4w-cuerpo"><p class="p4c-ayuda p4w-intro">Qué días cuentan para el beneficio de ' + esc(A.nombre) + '. '
            + (e.nuevo ? 'Viene marcado del 1 al último día del mes; si es otro tramo, haga clic en el primer día y después en el último.'
                : e.fijoIni ? 'Ya empezó: solo se puede mover su último día, de hoy en adelante.' : 'Para cambiarlo, haga clic en el primer día y después en el último.') + '</p>'
            + '<div class="p4c-ed"><div class="p4c-ed-meses">'
            + meses.map(function (x) {
                return '<div class="p4c-ed-mes' + (x[0] === e.mes && x[1] === e.anio ? ' p4c-ed-mes-propio' : '') + '"><div class="p4c-ed-mes-nom">' + nombreMes(x[0], x[1]) + '</div>' + grilla(x[0], x[1], null, true) + '</div>';
            }).join('')
            + '</div><div class="p4c-ed-lado">' + resumen
            + (e.fijoIni ? '' : '<button type="button" class="p4c-btn p4c-btn-mini" data-acc="mes-completo">Todo ' + MESES[e.mes - 1].toLowerCase() + ' (del 1 al ' + diasDelMes(e.mes, e.anio) + ')</button>')
            + '<ul class="p4c-reglas"><li>La elección de productos se cierra sola al terminar el último día.</li>'
            + '<li>Quien pide y después falta queda bloqueado, aunque ya haya pedido.</li></ul>'
            + (cruce ? '<div class="p4c-err" role="alert">' + esc(cruce) + '</div>' : '')
            + '</div></div>' + botones + '</div>';
    }

    // Paso 2: el rango de entrega de cada área (el primer día es el oficial)
    function bloqueoAsis(s) {
        if (s <= S.ed.fin) return 'es parte de la evaluación';
        if (s < S.datos.hoy) return 'ya pasó';
        return '';
    }

    function enRango(r, s) { return !!(r && r.desde && s >= r.desde && s <= (r.hasta || r.desde)); }

    function diaAsis(s) {
        var A = S.as, no = bloqueoAsis(s), cls = 'p4x', r = A.rangos[A.area];
        var mio = enRango(r, s);
        if (mio) cls += ' p4x-on ' + colorDe(A.area);
        if (r && s === r.desde) cls += ' p4x-ini';
        if (r && s === (r.hasta || r.desde)) cls += ' p4x-fin';
        if (s === S.datos.hoy) cls += ' p4x-hoy';
        if (feriado(s)) cls += ' p4x-fer';
        if (diaSemana(s) === 6) cls += ' p4x-dom';
        var otros = A.areas.filter(function (a) { return a.id !== A.area && enRango(A.rangos[a.id], s); });
        var puntos = otros.slice(0, 3).map(function (a) { return '<i class="p4x-p ' + colorDe(a.id) + '"></i>'; }).join('')
            + (otros.length > 3 ? '<i class="p4x-mas">+' + (otros.length - 3) + '</i>' : '');
        var nombres = A.areas.filter(function (a) { return enRango(A.rangos[a.id], s); }).map(function (a) { return a.nombre; }).join(', ');
        var f = feriado(s);
        var etiqueta = largo(s) + (r && s === r.desde ? ', día oficial' : '') + (nombres ? ': entrega de ' + nombres : '')
            + (no ? ' (' + no + ')' : '') + (f ? ', feriado' + (f.nombre ? ' (' + f.nombre + ')' : '') : '');
        var fijo = r && r.fijo && s < r.desde;
        return '<button type="button" class="' + cls + '" data-acc="asis-dia" data-iso="' + s + '"' + (no || fijo || A.area == null ? ' disabled' : '')
            + ' aria-pressed="' + (mio ? 'true' : 'false') + '" aria-label="' + esc(etiqueta) + '" title="' + esc(ddmmaaaa(s) + (nombres ? ': ' + nombres : '') + (no ? ' (' + no + ')' : '') + (f ? ' · feriado' : '')) + '">'
            + '<span class="p4x-n">' + (+s.slice(8)) + '</span>' + (puntos ? '<span class="p4x-ps" aria-hidden="true">' + puntos + '</span>' : '') + '</button>';
    }

    function textoRango(r) {
        if (!r || !r.desde) return '';
        if (!r.hasta) return 'desde el ' + fechaLarga(r.desde) + '…';
        if (r.hasta === r.desde) return 'el ' + fechaLarga(r.desde);
        return 'del ' + fechaLarga(r.desde) + ' al ' + fechaLarga(r.hasta);
    }

    function filaArea(a) {
        var A = S.as, r = A.rangos[a.id], on = a.id === A.area;
        var estado = r && r.hasta ? esc(textoRango(r)) : r ? 'Falta el último día' : 'Falta';
        return '<li><button type="button" class="p4w-area ' + colorDe(a.id) + (on ? ' p4w-area-on' : '') + (r && r.hasta ? ' p4w-area-ok' : '') + '" data-acc="asis-area" data-area="' + a.id + '" aria-pressed="' + (on ? 'true' : 'false') + '">'
            + '<i class="p4c-chip-c" aria-hidden="true"></i><span class="p4w-area-txt"><b>' + esc(a.nombre) + '</b>'
            + (a.personas != null ? '<small>' + a.personas + (a.personas === 1 ? ' persona' : ' personas') + '</small>' : '') + '</span>'
            + '<span class="p4w-area-est">' + (r && r.hasta ? '<i class="bi bi-check-circle-fill" aria-hidden="true"></i>' : '') + estado + '</span></button></li>';
    }

    function ventanaLocal() {
        var A = S.as, ds = [], hs = [];
        Object.keys(A.rangos).forEach(function (k) { var r = A.rangos[k]; if (r.desde && r.hasta) { ds.push(r.desde); hs.push(r.hasta); } });
        if (!ds.length) return null;
        ds.sort();
        hs.sort();
        return { desde: ds[0], hasta: hs[hs.length - 1] };
    }

    function pasoEntrega() {
        var A = S.as, ini = sumarDias(S.ed.fin, 1);
        var m1 = [+ini.slice(5, 7), +ini.slice(0, 4)], m2 = siguiente(m1[0], m1[1]);
        var actual = A.areas.filter(function (a) { return a.id === A.area; })[0], r = actual ? A.rangos[actual.id] : null;
        var listas = A.areas.filter(function (a) { return A.rangos[a.id] && A.rangos[a.id].hasta; }).length;
        var v = ventanaLocal();
        var lado = !A.areas.length ? '<div class="p4c-res p4c-res-vacio">No hay áreas con personas activas a las que se aplique el bono «4 Productos».</div>'
            : '<ul class="p4w-areas" aria-label="Áreas">' + A.areas.map(filaArea).join('') + '</ul>';
        var guia = actual ? (r && !r.hasta ? 'Ahora el último día de ' + actual.nombre + '. Si es un solo día, haga clic de nuevo en el mismo.'
            : r && r.fijo ? 'La entrega de ' + actual.nombre + ' ya empezó: solo se puede mover su último día.'
            : r && r.hasta && listas === A.areas.length ? 'Todas las áreas tienen sus días: siga con «Siguiente: revisar». Para cambiar los de '
                + actual.nombre + ', haga clic en su nuevo primer día y después en el último.'
            : r && r.hasta ? 'Para cambiar los días de ' + actual.nombre + ', haga clic en su nuevo primer día y después en el último.'
            : 'Haga clic en el primer día de ' + actual.nombre + ' (el día oficial) y después en el último.') : '';
        var acciones = '';
        if (actual && r && r.hasta && A.areas.length > 1) acciones += '<button type="button" class="p4c-btn p4c-btn-mini p4c-btn-largo" data-acc="asis-todas">Mismos días para todas las áreas</button>';
        if (actual && r && !r.fijo) acciones += '<button type="button" class="p4c-btn p4c-btn-mini p4c-btn-borra" data-acc="asis-quitar">Quitar los días de ' + esc(actual.nombre) + '</button>';
        return '<div class="p4w-cuerpo"><p class="p4c-ayuda p4w-intro">La evaluación de ' + esc(A.nombre) + ' termina el ' + esc(fechaLarga(S.ed.fin))
            + ': la entrega va después. Elija un área y marque su primer día (el día oficial, cuando empieza su entrega) y su último día.</p>'
            + '<div class="p4w-ent"><div class="p4w-ent-lado">' + lado
            + '<div class="p4w-cuenta">' + listas + ' de ' + A.areas.length + (A.areas.length === 1 ? ' área lista' : ' áreas listas') + '</div></div>'
            + '<div class="p4w-ent-cal"><div class="p4w-guia" aria-live="polite">' + (A.aviso ? '<b>' + esc(A.aviso) + '</b> ' : '') + esc(guia) + '</div>'
            + '<div class="p4c-ent-meses">'
            + [m1, m2].map(function (x) {
                return '<div class="p4c-ed-mes"><div class="p4c-ed-mes-nom">' + nombreMes(x[0], x[1]) + '</div>' + grilla(x[0], x[1], null, 'asis') + '</div>';
            }).join('') + '</div>'
            + (acciones ? '<div class="p4w-acciones">' + acciones + '</div>' : '')
            + (v ? '<div class="p4c-res p4c-res-txt">La entrega empieza el ' + esc(fechaLarga(v.desde)) + ' y se cierra al terminar el ' + esc(fechaLarga(v.hasta))
                + '. Cualquiera puede retirar en cualquiera de esos días.</div>' : '')
            + '</div></div>'
            + '<div class="p4c-botones"><button type="button" class="p4c-btn" data-acc="asis-atras"><i class="bi bi-arrow-left" aria-hidden="true"></i>Atrás</button>'
            + '<span class="p4c-esp"></span><button type="button" class="p4c-btn" data-acc="cerrar">Cancelar</button>'
            + '<button type="button" class="p4c-btn p4c-btn-pri" data-acc="asis-sig"' + (esperandoUltimo() ? ' disabled' : '') + '>Siguiente: revisar<i class="bi bi-arrow-right" aria-hidden="true"></i></button></div></div>';
    }

    function siguienteSinRango() {
        var A = S.as, i0 = 0;
        A.areas.forEach(function (a, i) { if (a.id === A.area) i0 = i; });
        for (var k = 1; k <= A.areas.length; k++) {
            var a = A.areas[(i0 + k) % A.areas.length];
            if (!(A.rangos[a.id] && A.rangos[a.id].hasta)) return a;
        }
        return null;
    }

    function tocarDiaAsis(s) {
        var A = S.as, r = A.rangos[A.area];
        if (A.area == null || bloqueoAsis(s)) return;
        A.aviso = '';
        if (r && r.fijo) {
            if (s < r.desde) return;
            r.hasta = s;
        } else if (!r || r.hasta) {
            A.rangos[A.area] = { desde: s, hasta: null };
        } else if (s < r.desde) {
            r.desde = s;
        } else {
            r.hasta = s;
        }
        r = A.rangos[A.area];
        if (r.hasta) {
            var nombre = (A.areas.filter(function (a) { return a.id === A.area; })[0] || {}).nombre || '';
            var otra = siguienteSinRango();
            A.aviso = nombre + ': ' + textoRango(r) + '.';
            if (otra) A.area = otra.id;
        }
        repintarPanel('[data-acc="asis-dia"][data-iso="' + s + '"]');
    }

    function mismosDiasParaTodas() {
        var A = S.as, base = A.rangos[A.area];
        if (!base || !base.hasta) return;
        A.areas.forEach(function (a) {
            var r = A.rangos[a.id];
            if (a.id === A.area || (r && r.fijo)) return;
            A.rangos[a.id] = { desde: base.desde, hasta: base.hasta };
        });
        A.aviso = 'Todas las áreas: ' + textoRango(base) + '.';
        repintarPanel('[data-acc="asis-sig"]');
    }

    function quitarRango() {
        var A = S.as;
        delete A.rangos[A.area];
        A.aviso = '';
        repintarPanel('[data-acc="asis-area"][data-area="' + A.area + '"]');
    }

    // Paso 3: el servidor revisa todo (ensayo) y muestra cómo queda; nada se guarda hasta «Guardar todo»
    function pedidoAsistente(ensayo) {
        var A = S.as;
        return { fecha_inicio: S.ed.ini, fecha_fin: S.ed.fin, sin_retirar: A.sin_retirar, ensayo: ensayo,
            rangos: Object.keys(A.rangos).filter(function (k) { return A.rangos[k].desde && A.rangos[k].hasta; })
                .map(function (k) { return { area_id: +k, desde: A.rangos[k].desde, hasta: A.rangos[k].hasta }; }) };
    }

    function revisar() {
        var A = S.as;
        A.revisando = true;
        A.res = null;
        A.error = '';
        repintarPanel();
        api('/api/productos-4/entregas/mes/' + A.anio + '/' + A.mes, 'PUT', pedidoAsistente(true)).then(function (r) {
            A.revisando = false;
            A.res = r;
            repintarPanel('#p4w-tit');
        }).catch(function (err) { A.revisando = false; A.error = err.message; repintarPanel('#p4w-tit'); });
    }

    function pasoRevisar() {
        var A = S.as, res = A.res, ops = (S.datos.reglas_entrega || {}).opciones_sin_retirar || {};
        var atras = '<button type="button" class="p4c-btn" data-acc="asis-atras"><i class="bi bi-arrow-left" aria-hidden="true"></i>Atrás</button>';
        if (A.revisando) return '<div class="p4w-cuerpo"><div class="p4c-cargando" role="status">Revisando…</div></div>';
        if (!res) {
            return '<div class="p4w-cuerpo"><div class="p4c-err" role="alert">' + esc(A.error || 'No se pudo revisar.') + '</div>'
                + '<div class="p4c-botones">' + atras + '<span class="p4c-esp"></span><button type="button" class="p4c-btn" data-acc="cerrar">Cancelar</button></div></div>';
        }
        var filas = res.rangos.map(function (r) {
            return '<tr><th scope="row"><i class="p4c-chip-c ' + colorDe(r.area_id) + '" aria-hidden="true"></i>' + esc(r.area) + '</th>'
                + '<td><b>' + esc(r.desde_texto) + '</b></td><td>' + esc(r.desde === r.hasta ? '—' : r.hasta_texto) + '</td><td class="p4w-num-c">' + r.dias + '</td></tr>'
                + (r.feriados.length ? '<tr class="p4w-fer"><td colspan="4"><i class="bi bi-exclamation-triangle" aria-hidden="true"></i>'
                    + esc(r.feriados.map(function (f) { return ddmmaaaa(f.fecha) + ' es feriado' + (f.nombre ? ' (' + f.nombre + ')' : ''); }).join('; ')) + '</td></tr>' : '');
        }).join('');
        var radios = Object.keys(ops).map(function (k) {
            return '<label class="p4c-radio"><input type="radio" name="p4w-sin-retirar" value="' + esc(k) + '" data-asis="sin_retirar"'
                + (A.sin_retirar === k ? ' checked' : '') + '>' + esc(ops[k]) + '</label>';
        }).join('');
        var despues = A.sin_retirar === 'despues' ? 'Después del cierre se le puede entregar igual, y queda como «Fuera de plazo».'
            : 'Después del cierre, quien no retiró lo pierde: ya no se le entrega ni se puede deshacer una entrega.';
        return '<div class="p4w-cuerpo p4w-revisar">'
            + '<section class="p4w-bloque"><h5>Se evalúa</h5><p>Del <b>' + esc(res.inicio_texto) + '</b> al <b>' + esc(res.fin_texto) + '</b> · ' + cuantos(res.inicio, res.fin) + ' días'
            + (res.cambia_ciclo ? '' : ' <small class="p4w-igual">(como estaba)</small>') + '</p></section>'
            + '<section class="p4w-bloque"><h5>Entrega por área</h5>'
            + (res.rangos.length
                ? '<div class="p4w-tabla-caja"><table class="p4w-tabla"><thead><tr><th scope="col">Área</th><th scope="col">Día oficial</th><th scope="col">Hasta</th><th scope="col" class="p4w-num-c">Días</th></tr></thead><tbody>' + filas + '</tbody></table></div>'
                    + '<p class="p4w-ventana"><i class="bi bi-truck" aria-hidden="true"></i><span>La entrega empieza el <b>' + esc(res.empieza) + '</b> y se cierra <b>' + esc(res.cierra) + '</b>. Cualquiera puede retirar en cualquiera de esos días.</span></p>'
                : '<p class="p4c-res p4c-res-txt p4c-res-aviso">Sin días de entrega: lo de ' + esc(res.nombre) + ' se entrega como antes, cualquier día y sin cierre.</p>')
            + (res.faltan.length && res.rangos.length ? '<p class="p4w-faltan"><i class="bi bi-exclamation-circle" aria-hidden="true"></i><span>Sin días propios: ' + esc(res.faltan.join(', '))
                + '. Igual pueden retirar en los días de las otras áreas; la tarjeta del mes dirá «Falta: ' + res.faltan.length + (res.faltan.length === 1 ? ' área' : ' áreas') + '».</span></p>' : '')
            + '</section>'
            + '<section class="p4w-bloque"><h5>Quien no retiró cuando se cierra la entrega</h5><div class="p4w-radios">' + radios + '</div>'
            + '<p class="p4c-ayuda">' + esc(despues) + ' Vale para todos los meses.</p></section>'
            + (A.error ? '<div class="p4c-err" role="alert">' + esc(A.error) + '</div>' : '')
            + '<div class="p4c-botones">' + atras + '<span class="p4c-esp"></span><button type="button" class="p4c-btn" data-acc="cerrar">Cancelar</button>'
            + '<button type="button" class="p4c-btn p4c-btn-pri" data-acc="asis-guardar"' + (A.guardando || !A.sin_retirar ? ' disabled' : '') + '>'
            + (A.guardando ? 'Guardando…' : '<i class="bi bi-check2-circle" aria-hidden="true"></i>Guardar todo') + '</button></div></div>';
    }

    function guardarAsistente() {
        var A = S.as;
        if (!A || A.guardando) return;
        A.guardando = true;
        A.error = '';
        repintarPanel();
        api('/api/productos-4/entregas/mes/' + A.anio + '/' + A.mes, 'PUT', pedidoAsistente(false)).then(function (r) {
            aviso('Listo: ' + r.nombre + ' quedó programado.' + (r.faltan.length ? ' Faltan los días de ' + r.faltan.join(', ') + '.' : ''));
            cerrarTodo();
            return alGuardar();
        }).catch(function (err) { A.guardando = false; A.error = err.message; repintarPanel(); });
    }

    function panel() {
        if (S.panel === 'ed' && S.ed) return panelEditor();
        if (S.panel === 'lote' && S.lote) return panelLote();
        if (S.panel === 'asis' && S.as) return panelAsistente();
        return '';
    }

    function cerrarTodo() {
        S.panel = null;
        S.ed = null;
        S.lote = null;
        S.as = null;
    }

    function cerrarPanel() {
        cerrarTodo();
        repintarPanel();
    }

    // ---------- Eventos (una sola vez sobre la raíz, que no se reemplaza) ----------

    function enlazar(raiz) {
        if (raiz.dataset.p4c) return;
        raiz.dataset.p4c = '1';
        raiz.addEventListener('click', function (ev) {
            var b = ev.target.closest('[data-acc]');
            if (!b || b.disabled || !raiz.contains(b)) return;
            var acc = b.getAttribute('data-acc');
            if (acc === 'anio') { cerrarTodo(); cargar(S.anio + (+b.getAttribute('data-delta'))); }
            else if (acc === 'vista') cambiarVista(b.getAttribute('data-vista'));
            else if (acc === 'editar') abrirEditor(+b.getAttribute('data-mes'), +b.getAttribute('data-anio'));
            else if (acc === 'lote') abrirLote();
            else if (acc === 'cerrar') cerrarPanel();
            else if (acc === 'dia') elegirDia(b.getAttribute('data-iso'));
            else if (acc === 'mes-completo') {
                S.ed.ini = iso(S.ed.anio, S.ed.mes, 1);
                S.ed.fin = iso(S.ed.anio, S.ed.mes, diasDelMes(S.ed.mes, S.ed.anio));
                S.ed.error = '';
                repintarPanel('[data-acc="guardar"], [data-acc="asis-sig"]');
            }
            else if (acc === 'guardar') guardar();
            else if (acc === 'quitar') quitar();
            else if (acc === 'lote-ver') verLote();
            else if (acc === 'lote-guardar') guardarLote();
            else if (acc === 'asis') abrirAsistente(+b.getAttribute('data-mes'), +b.getAttribute('data-anio'));
            else if (acc === 'asis-paso') irAPaso(+b.getAttribute('data-paso'));
            else if (acc === 'asis-sig') irAPaso(S.as.paso + 1);
            else if (acc === 'asis-atras') irAPaso(S.as.paso - 1);
            else if (acc === 'asis-area') { S.as.area = +b.getAttribute('data-area'); S.as.aviso = ''; repintarPanel('[data-acc="asis-area"][data-area="' + S.as.area + '"]'); }
            else if (acc === 'asis-dia') tocarDiaAsis(b.getAttribute('data-iso'));
            else if (acc === 'asis-todas') mismosDiasParaTodas();
            else if (acc === 'asis-quitar') quitarRango();
            else if (acc === 'asis-guardar') guardarAsistente();
        });
        raiz.addEventListener('change', function (ev) {
            var t = ev.target;
            if (t.matches('[data-campo]') && S.ed) {
                S.ed[t.getAttribute('data-campo')] = t.value || null;
                S.ed.error = '';
                repintarPanel();
            } else if (t.matches('[data-lote]') && S.lote) {
                var c = t.getAttribute('data-lote');
                S.lote[c] = (c === 'dd' || c === 'dh' || c === 'modo') ? t.value : +t.value;
                if ((c === 'dd' || c === 'dh') && S.lote.modo !== 'tramo') S.lote.modo = 'tramo';
                S.lote.res = null;
                S.lote.error = '';
                repintarPanel();
            } else if (t.matches('[data-asis="sin_retirar"]') && S.as) {
                S.as.sin_retirar = t.value;
                S.as.error = '';
                repintarPanel('[data-asis="sin_retirar"]:checked');
            }
        });
        raiz.addEventListener('keydown', function (ev) {
            if (ev.key === 'Escape' && S.panel) { cerrarPanel(); }
        });
    }

    window.P4Calendario = { cargar: cargar };
})();

// productos_4_calendario.js - Pestaña Calendario de 4 Productos (04-12-2026): qué días se evalúan para el beneficio
// de cada mes y qué días se entrega en cada área. La ve quien entra a 4 Productos; los ciclos los programa quien tiene
// el permiso «productos_4.calendario» y los días y reglas de entrega, quien tiene «productos_4.entregas».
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
    // panel: null, «ed» (ciclo de un mes), «lote» (ciclos de varios meses), «reglas» (reglas de entrega),
    // «ent» (días de entrega de un mes) o «lent» (días de entrega de varios meses)
    var S = { anio: null, datos: null, panel: null, ed: null, lote: null, reg: null, ent: null, lent: null, entMap: {} };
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
    // Igual que el servidor: las horas se cuentan desde que termina el último día programado
    function textoCierre(ultimo, horas) {
        var c = new Date(Date.UTC(+ultimo.slice(0, 4), +ultimo.slice(5, 7) - 1, +ultimo.slice(8, 10) + 1) + horas * 3600000);
        var dia = c.toISOString().slice(0, 10), hh = c.toISOString().slice(11, 16);
        if (hh === '00:00') return 'al terminar el ' + fechaLarga(sumarDias(dia, -1));
        return 'el ' + fechaLarga(dia) + ' a las ' + hh;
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
        raiz.innerHTML = '<section class="p4c" aria-label="Calendario de 4 Productos">'
            + cabecera(d) + cajaReglas(d) + leyenda()
            + '<div id="p4c-panel">' + panel() + '</div>'
            + '<div class="p4c-anio">' + meses.map(tarjetaMes).join('') + '</div>'
            + '</section>';
    }

    function repintarPanel(enfocar) {
        var caja = document.getElementById('p4c-panel');
        if (!caja) return pintar();
        caja.innerHTML = panel();
        var activo = document.querySelector('.p4c-mes-activo');
        document.querySelectorAll('.p4c-mes').forEach(function (n) { n.classList.remove('p4c-mes-activo'); });
        if (activo && S.panel !== 'ed') activo.classList.remove('p4c-mes-activo');
        var sel = (S.panel === 'ed' && S.ed) || (S.panel === 'ent' && S.ent);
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
            + '<p class="p4c-sub">Qué días se evalúan para el beneficio de cada mes y qué días se entrega en cada área. La elección de productos se cierra sola al terminar el último día del ciclo.</p></div>'
            + '<div class="p4c-acc"><div class="p4c-seg" role="group" aria-label="Año">'
            + '<button type="button" data-acc="anio" data-delta="-1" aria-label="Año anterior"><i class="bi bi-chevron-left" aria-hidden="true"></i></button>'
            + '<b class="p4c-seg-anio">' + d.anio + '</b>'
            + '<button type="button" data-acc="anio" data-delta="1" aria-label="Año siguiente"><i class="bi bi-chevron-right" aria-hidden="true"></i></button></div>'
            + (d.puede_programar_entregas ? '<button type="button" class="p4c-btn" data-acc="lent"><i class="bi bi-truck" aria-hidden="true"></i>Entregas de varios meses</button>' : '')
            + (d.puede_programar ? '<button type="button" class="p4c-btn p4c-btn-pri" data-acc="lote"><i class="bi bi-calendar-plus" aria-hidden="true"></i>Programar varios meses</button>' : '')
            + '</div></header>'
            + (falta.length ? '<div class="p4c-nota">Para programar ' + (d.puede_programar ? 'los días de entrega' : d.puede_programar_entregas ? 'los ciclos' : 'los ciclos y los días de entrega')
                + ' se necesita el permiso ' + falta.join(' y ') + ' de 4 Productos (Configuración → Seguridad).</div>' : '');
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
        var activo = S.panel === 'ed' && S.ed && S.ed.mes === m.mes && S.ed.anio === m.anio;
        var hoy = S.datos.hoy;
        var esHoy = hoy.slice(0, 7) === iso(m.anio, m.mes, 1).slice(0, 7);
        var rango = m.inicio ? ddmm(m.inicio) + ' al ' + ddmm(m.fin) + ' · ' + cuantos(m.inicio, m.fin) + ' días' : 'Sin días programados';
        var boton = '';
        if (S.datos.puede_programar) {
            if (m.origen === 'ciclo' && m.cambia_fin) boton = '<button type="button" class="p4c-btn p4c-btn-mini" data-acc="editar" data-mes="' + m.mes + '" data-anio="' + m.anio + '">Cambiar</button>';
            else if (m.origen !== 'ciclo' && iso(m.anio, m.mes, diasDelMes(m.mes, m.anio)) >= hoy) {
                boton = '<button type="button" class="p4c-btn p4c-btn-mini p4c-btn-ent" data-acc="editar" data-mes="' + m.mes + '" data-anio="' + m.anio + '">Programar</button>';
            }
        }
        return '<article class="p4c-mes' + (activo ? ' p4c-mes-activo' : '') + (esHoy ? ' p4c-mes-hoy' : '') + '" data-mes="' + m.mes + '" data-anio="' + m.anio + '" aria-label="' + esc(nombreMes(m.mes, m.anio)) + '">'
            + '<div class="p4c-mes-cab"><b class="p4c-mes-nom">' + MESES[m.mes - 1] + '</b><b class="p4c-est p4c-est-' + m.estado + '">' + esc(ESTADOS[m.estado] || '') + '</b></div>'
            + '<div class="p4c-mes-rango">' + esc(rango) + '</div>'
            + grilla(m.mes, m.anio, m, false)
            + '<div class="p4c-mes-pie"><small class="p4c-mes-nota">' + esc(notaDelMes(m)) + '</small>' + boton + '</div>'
            + lineaEntrega(m)
            + '</article>';
    }

    var EST_ENTREGA = { por_empezar: 'Por empezar', abierta: 'Abierta', cerrada: 'Cerrada', sin_reglas: 'Faltan reglas' };

    function lineaEntrega(m) {
        var e = m.entrega;
        if (!e) return '';
        var dias = e.dias || [], fechas = [], areas = {};
        dias.forEach(function (x) { if (fechas.indexOf(x.fecha) < 0) fechas.push(x.fecha); areas[x.area_id] = true; });
        fechas.sort();
        var n = Object.keys(areas).length, txt;
        if (!fechas.length) txt = 'Entrega sin días programados';
        else txt = 'Entrega ' + (fechas.length === 1 ? 'el ' + ddmm(fechas[0]) : 'del ' + ddmm(fechas[0]) + ' al ' + ddmm(fechas[fechas.length - 1]))
            + ' · ' + n + (n === 1 ? ' área' : ' áreas');
        var est = fechas.length && EST_ENTREGA[e.estado] ? '<b class="p4c-ent-est p4c-ent-est-' + e.estado + '">' + EST_ENTREGA[e.estado] + '</b>' : '';
        var boton = S.datos.puede_programar_entregas && e.se_cambia
            ? '<button type="button" class="p4c-btn p4c-btn-mini p4c-btn-ent" data-acc="ent" data-mes="' + m.mes + '" data-anio="' + m.anio + '" aria-label="Días de entrega de ' + esc(nombreMes(m.mes, m.anio)) + '">Entregas</button>' : '';
        return '<div class="p4c-mes-ent" title="' + esc(e.mensaje) + '"><i class="bi bi-truck" aria-hidden="true"></i>'
            + '<span class="p4c-mes-ent-txt">' + esc(txt) + est + '</span>' + boton + '</div>';
    }

    function grilla(mes, anio, propio, editor) {
        var h = '<div class="p4c-grilla' + (editor ? ' p4c-grilla-ed' : '') + '">';
        DIAS.forEach(function (d, i) { h += '<div class="p4c-dsem' + (i === 6 ? ' p4c-dsem-dom' : '') + '" aria-hidden="true">' + d + '</div>'; });
        for (var b = 0; b < huecoInicial(mes, anio); b++) h += '<div class="p4c-hueco" aria-hidden="true"></div>';
        for (var d = 1; d <= diasDelMes(mes, anio); d++) {
            var s = iso(anio, mes, d);
            h += editor === 'ent' ? diaEnt(s) : editor ? diaEditor(s) : diaVista(s, propio);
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

    // ---------- Reglas de entrega (valen para todos los meses) ----------

    function cajaReglas(d) {
        var r = d.reglas_entrega || {}, op = r.opciones_sin_retirar || {}, od = r.opciones_desde || {};
        var boton = d.puede_programar_entregas
            ? '<button type="button" class="p4c-btn p4c-btn-mini' + (r.completas ? '' : ' p4c-btn-pri') + '" data-acc="reglas">' + (r.completas ? 'Cambiar reglas' : 'Configurar reglas') + '</button>' : '';
        if (!r.completas) {
            return '<section class="p4c-rc p4c-rc-falta" aria-label="Reglas de entrega"><i class="bi bi-exclamation-circle p4c-rc-ico" aria-hidden="true"></i>'
                + '<div class="p4c-rc-txt"><b>Falta configurar las reglas de entrega</b><span>Mientras tanto, se entrega como antes: cualquier día y sin cierre.</span></div>' + boton + '</section>';
        }
        var pil = function (t) { return '<span class="p4c-rc-pil">' + esc(t) + '</span>'; };
        return '<section class="p4c-rc" aria-label="Reglas de entrega"><i class="bi bi-truck p4c-rc-ico" aria-hidden="true"></i>'
            + '<div class="p4c-rc-txt"><b>Reglas de entrega</b><span class="p4c-rc-pils">'
            + pil(r.horas + (r.horas === 1 ? ' hora' : ' horas') + ' después del último día programado')
            + pil('Quien no retiró: ' + (op[r.sin_retirar] || '').toLowerCase())
            + pil(od[r.desde] || '') + '</span></div>' + boton + '</section>';
    }

    function abrirReglas() {
        var r = S.datos.reglas_entrega || {};
        cerrarTodo();
        S.panel = 'reglas';
        S.reg = { horas: r.horas == null ? '' : String(r.horas), sin_retirar: r.sin_retirar || '', desde: r.desde || '', error: '', guardando: false };
        repintarPanel('#p4c-reg-tit');
        llevarAlPanel();
    }

    function radios(campo, opciones, valor) {
        return Object.keys(opciones || {}).map(function (k) {
            return '<label class="p4c-radio"><input type="radio" name="p4c-' + campo + '" value="' + esc(k) + '" data-regla="' + campo + '"'
                + (valor === k ? ' checked' : '') + '>' + esc(opciones[k]) + '</label>';
        }).join('');
    }

    // El último día programado más cercano que todavía no se cierra, para el ejemplo (si no hay, hoy)
    function ultimoDiaDeEjemplo() {
        var ms = (S.datos.meses || []).filter(function (m) { return m.entrega && m.entrega.dias && m.entrega.dias.length && m.entrega.estado !== 'cerrada'; });
        if (!ms.length) return S.datos.hoy;
        var fs = ms[0].entrega.dias.map(function (x) { return x.fecha; }).sort();
        return fs[fs.length - 1];
    }

    function ejemploReglas() {
        var h = String(S.reg.horas).trim();
        if (!/^\d+$/.test(h)) return '';
        var u = ultimoDiaDeEjemplo();
        return '<div class="p4c-res p4c-res-txt">Con ' + (+h) + (+h === 1 ? ' hora' : ' horas') + ': si el último día programado es el '
            + esc(fechaLarga(u)) + ', la entrega se cierra ' + esc(textoCierre(u, +h)) + '.</div>';
    }

    function reglasIncompletas() {
        var R = S.reg;
        return R.guardando || String(R.horas).trim() === '' || !R.sin_retirar || !R.desde;
    }

    // Al escribir las horas solo cambian el ejemplo y el botón: el campo no se redibuja (no pierde el foco)
    function alEscribirHoras(valor) {
        S.reg.horas = valor;
        S.reg.error = '';
        var ej = document.getElementById('p4c-reg-ej'), b = document.querySelector('[data-acc="reglas-guardar"]');
        if (ej) ej.innerHTML = ejemploReglas();
        if (b) b.disabled = reglasIncompletas();
    }

    function panelReglas() {
        var R = S.reg, r = S.datos.reglas_entrega || {}, op = r.opciones_sin_retirar || {};
        return '<div class="p4c-panel" role="region" aria-labelledby="p4c-reg-tit">'
            + '<div class="p4c-panel-cab"><h4 class="p4c-panel-tit" id="p4c-reg-tit" tabindex="-1">Reglas de entrega</h4>'
            + '<button type="button" class="p4c-x" data-acc="cerrar" aria-label="Cerrar sin guardar"><i class="bi bi-x-lg" aria-hidden="true"></i></button></div>'
            + '<div class="p4c-lote">'
            + '<label class="p4c-campo p4c-campo-horas">Cuántas horas dura la entrega después de que termina el último día programado'
            + '<span class="p4c-par"><input type="number" min="0" step="1" inputmode="numeric" class="p4c-inp p4c-inp-dia" data-regla="horas" value="' + esc(R.horas) + '">horas</span></label>'
            + '<div id="p4c-reg-ej" aria-live="polite">' + ejemploReglas() + '</div>'
            + '<fieldset class="p4c-modo"><legend>Cuando se cierra la entrega, quien pidió y no retiró</legend>' + radios('sin_retirar', op, R.sin_retirar) + '</fieldset>'
            + '<fieldset class="p4c-modo"><legend>Desde cuándo se puede entregar</legend>' + radios('desde', r.opciones_desde, R.desde) + '</fieldset>'
            + '<ul class="p4c-reglas"><li>Valen para todos los meses, también los que ya se entregaron. Por ejemplo, si se cambia «' + esc(op.pierde || '') + '» por «'
            + esc(op.despues || '') + '», en un mes ya cerrado se vuelve a poder entregar, y queda como fuera de plazo.</li>'
            + '<li>Quien se dio de baja o no tiene área sigue el mismo cierre.</li>'
            + '<li>Mientras falte una regla, o un mes no tenga días de entrega, se entrega como antes: cualquier día y sin cierre.</li></ul>'
            + (R.error ? '<div class="p4c-err" role="alert">' + esc(R.error) + '</div>' : '')
            + '<div class="p4c-botones"><span class="p4c-esp"></span><button type="button" class="p4c-btn" data-acc="cerrar">Cancelar</button>'
            + '<button type="button" class="p4c-btn p4c-btn-pri" data-acc="reglas-guardar"' + (reglasIncompletas() ? ' disabled' : '') + '>'
            + (R.guardando ? 'Guardando…' : 'Guardar reglas') + '</button></div>'
            + '</div></div>';
    }

    function guardarReglas() {
        var R = S.reg;
        if (!R || R.guardando) return;
        R.guardando = true;
        R.error = '';
        repintarPanel();
        api('/api/productos-4/entregas/reglas', 'PUT', { horas: String(R.horas).trim(), sin_retirar: R.sin_retirar, desde: R.desde }).then(function (r) {
            aviso(r.message || 'Listo. Reglas guardadas.');
            cerrarTodo();
            return alGuardar();
        }).catch(function (err) { R.guardando = false; R.error = err.message; repintarPanel(); });
    }

    // ---------- Días de entrega de un mes, por área ----------

    function areasDelMes(m) {
        var lista = ((S.datos.areas_entrega) || []).map(function (a) { return { id: a.id, nombre: a.nombre }; });
        var ya = {};
        lista.forEach(function (a) { ya[a.id] = true; });
        ((m.entrega && m.entrega.dias) || []).forEach(function (x) {
            if (!ya[x.area_id]) { ya[x.area_id] = true; lista.push({ id: x.area_id, nombre: x.area }); }
        });
        return lista;
    }

    function abrirEnt(mes, anio) {
        var m = mesDe(mes, anio);
        if (!m || !m.entrega) return;
        var areas = areasDelMes(m), sel = {};
        (m.entrega.dias || []).forEach(function (x) { sel[x.area_id + '|' + x.fecha] = true; });
        cerrarTodo();
        S.panel = 'ent';
        S.ent = { mes: mes, anio: anio, nombre: m.nombre, fin: m.entrega.fin_evaluacion, areas: areas,
            area: areas.length ? areas[0].id : null, sel: sel, error: '', guardando: false };
        repintarPanel('#p4c-ent-tit');
        llevarAlPanel();
    }

    function bloqueoEnt(s) {
        if (s <= S.ent.fin) return 'es parte de la evaluación';
        if (s < S.datos.hoy) return 'ya pasó';
        return '';
    }

    function diasDeArea(id) {
        return Object.keys(S.ent.sel).filter(function (k) { return +k.split('|')[0] === id; })
            .map(function (k) { return k.split('|')[1]; }).sort();
    }

    function fechasDelEditor() {
        var fs = [];
        Object.keys(S.ent.sel).forEach(function (k) { var f = k.split('|')[1]; if (fs.indexOf(f) < 0) fs.push(f); });
        return fs.sort();
    }

    function diaEnt(s) {
        var e = S.ent, no = bloqueoEnt(s), cls = 'p4x';
        var quienes = e.areas.filter(function (a) { return e.sel[a.id + '|' + s]; });
        var mio = e.area != null && !!e.sel[e.area + '|' + s];
        if (mio) cls += ' p4x-on ' + colorDe(e.area);
        if (s === S.datos.hoy) cls += ' p4x-hoy';
        if (feriado(s)) cls += ' p4x-fer';
        if (diaSemana(s) === 6) cls += ' p4x-dom';
        var otros = quienes.filter(function (a) { return a.id !== e.area; });
        var puntos = otros.slice(0, 3).map(function (a) { return '<i class="p4x-p ' + colorDe(a.id) + '"></i>'; }).join('')
            + (otros.length > 3 ? '<i class="p4x-mas">+' + (otros.length - 3) + '</i>' : '');
        var nombres = quienes.map(function (a) { return a.nombre; }).join(', ');
        var etiqueta = largo(s) + (nombres ? ': entrega de ' + nombres : '') + (no ? ' (' + no + ')' : '') + (feriado(s) ? ', feriado' : '');
        return '<button type="button" class="' + cls + '" data-acc="ent-dia" data-iso="' + s + '"' + (no || e.area == null ? ' disabled' : '')
            + ' aria-pressed="' + (mio ? 'true' : 'false') + '" aria-label="' + esc(etiqueta) + '" title="' + esc(ddmmaaaa(s) + (nombres ? ': ' + nombres : '') + (no ? ' (' + no + ')' : '')) + '">'
            + '<span class="p4x-n">' + (+s.slice(8)) + '</span>' + (puntos ? '<span class="p4x-ps" aria-hidden="true">' + puntos + '</span>' : '') + '</button>';
    }

    function textoVentana() {
        var e = S.ent, r = S.datos.reglas_entrega || {}, fs = fechasDelEditor();
        if (!r.completas) return { cls: ' p4c-res-aviso', txt: 'Faltan las reglas de entrega: mientras tanto, lo de ' + e.nombre + ' se entrega como antes, cualquier día y sin cierre.' };
        if (!fs.length) return { cls: ' p4c-res-aviso', txt: 'Sin días de entrega: lo de ' + e.nombre + ' se entrega como antes, cualquier día y sin cierre.' };
        var desde = r.desde === 'fin_evaluacion' ? sumarDias(e.fin, 1) : fs[0];
        return { cls: '', txt: 'Se entrega desde el ' + fechaLarga(desde) + ' y se cierra ' + textoCierre(fs[fs.length - 1], r.horas) + '. '
            + (r.sin_retirar === 'pierde' ? 'Después, quien no retiró lo pierde.' : 'Después se puede entregar igual, y queda como fuera de plazo.') };
    }

    function panelEnt() {
        var e = S.ent, ini = sumarDias(e.fin, 1);
        var m1 = [+ini.slice(5, 7), +ini.slice(0, 4)], m2 = siguiente(m1[0], m1[1]);
        var chips = e.areas.length ? e.areas.map(function (a) {
            var n = diasDeArea(a.id).length;
            return '<button type="button" class="p4c-chip ' + colorDe(a.id) + (a.id === e.area ? ' p4c-chip-on' : '') + '" data-acc="ent-area" data-area="' + a.id + '" aria-pressed="' + (a.id === e.area ? 'true' : 'false') + '">'
                + '<i class="p4c-chip-c" aria-hidden="true"></i>' + esc(a.nombre) + (n ? '<b class="p4c-chip-n"><span class="visually-hidden">: </span>' + n + '<span class="visually-hidden">' + (n === 1 ? ' día' : ' días') + '</span></b>' : '') + '</button>';
        }).join('') : '<div class="p4c-res p4c-res-vacio">No hay áreas con personas activas a las que se aplique el bono «4 Productos».</div>';
        var porArea = e.areas.filter(function (a) { return diasDeArea(a.id).length; }).map(function (a) {
            return '<li><i class="p4c-chip-c ' + colorDe(a.id) + '" aria-hidden="true"></i><b>' + esc(a.nombre) + '</b><small>'
                + diasDeArea(a.id).map(function (f) { return esc(fechaLarga(f)); }).join(', ') + '</small></li>';
        }).join('');
        var v = textoVentana(), actual = e.areas.filter(function (a) { return a.id === e.area; })[0];
        var hayMios = e.area != null && diasDeArea(e.area).some(function (f) { return !bloqueoEnt(f); });
        return '<div class="p4c-panel" role="region" aria-labelledby="p4c-ent-tit">'
            + '<div class="p4c-panel-cab"><h4 class="p4c-panel-tit" id="p4c-ent-tit" tabindex="-1">Días de entrega de ' + esc(e.nombre) + '</h4>'
            + '<button type="button" class="p4c-x" data-acc="cerrar" aria-label="Cerrar sin guardar"><i class="bi bi-x-lg" aria-hidden="true"></i></button></div>'
            + '<p class="p4c-ayuda p4c-ent-intro">La evaluación de ' + esc(e.nombre) + ' termina el ' + esc(fechaLarga(e.fin)) + ': la entrega va después. Elija un área y marque sus días; un clic de nuevo lo quita.</p>'
            + '<div class="p4c-chips" role="group" aria-label="Área que se programa">' + chips + '</div>'
            + '<div class="p4c-ed"><div class="p4c-ent-meses">'
            + [m1, m2].map(function (x) {
                return '<div class="p4c-ed-mes"><div class="p4c-ed-mes-nom">' + nombreMes(x[0], x[1]) + '</div>' + grilla(x[0], x[1], null, 'ent') + '</div>';
            }).join('')
            + '</div><div class="p4c-ed-lado">'
            + '<div class="p4c-res p4c-res-txt' + v.cls + '">' + esc(v.txt) + '</div>'
            + (porArea ? '<ul class="p4c-ent-lista">' + porArea + '</ul>' : '')
            + (actual && hayMios && e.areas.length > 1 ? '<button type="button" class="p4c-btn p4c-btn-mini p4c-btn-largo" data-acc="ent-todas">Mismos días de ' + esc(actual.nombre) + ' para todas las áreas</button>' : '')
            + '<ul class="p4c-reglas"><li>El día del área es para organizarse: una persona de otra área igual puede recibir ese día.</li>'
            + '<li>Los días que ya pasaron no se cambian.</li></ul>'
            + (e.error ? '<div class="p4c-err" role="alert">' + esc(e.error) + '</div>' : '')
            + '<div class="p4c-botones">'
            + (fechasDelEditor().some(function (f) { return !bloqueoEnt(f); }) ? '<button type="button" class="p4c-btn p4c-btn-borra" data-acc="ent-vaciar">Quitar todos</button>' : '')
            + '<span class="p4c-esp"></span><button type="button" class="p4c-btn" data-acc="cerrar">Cancelar</button>'
            + '<button type="button" class="p4c-btn p4c-btn-pri" data-acc="ent-guardar"' + (e.guardando ? ' disabled' : '') + '>' + (e.guardando ? 'Guardando…' : 'Guardar días') + '</button></div>'
            + '</div></div></div>';
    }

    function tocarDiaEnt(s) {
        var e = S.ent;
        if (e.area == null || bloqueoEnt(s)) return;
        var k = e.area + '|' + s;
        if (e.sel[k]) delete e.sel[k]; else e.sel[k] = true;
        e.error = '';
        repintarPanel('[data-acc="ent-dia"][data-iso="' + s + '"]');
    }

    function mismosDiasParaTodas() {
        var e = S.ent, base = diasDeArea(e.area).filter(function (f) { return !bloqueoEnt(f); });
        e.areas.forEach(function (a) {
            if (a.id === e.area) return;
            diasDeArea(a.id).forEach(function (f) { if (!bloqueoEnt(f)) delete e.sel[a.id + '|' + f]; });
            base.forEach(function (f) { e.sel[a.id + '|' + f] = true; });
        });
        e.error = '';
        repintarPanel('[data-acc="ent-guardar"]');
    }

    function vaciarEnt() {
        var e = S.ent;
        Object.keys(e.sel).forEach(function (k) { if (!bloqueoEnt(k.split('|')[1])) delete e.sel[k]; });
        e.error = '';
        repintarPanel('[data-acc="ent-guardar"]');
    }

    function guardarEnt() {
        var e = S.ent;
        if (!e || e.guardando) return;
        e.guardando = true;
        e.error = '';
        repintarPanel();
        var dias = Object.keys(e.sel).map(function (k) { var p = k.split('|'); return { area_id: +p[0], fecha: p[1] }; });
        api('/api/productos-4/entregas/dias/' + e.anio + '/' + e.mes, 'PUT', { dias: dias }).then(function (r) {
            aviso(r.message || 'Listo. Días de entrega guardados.');
            cerrarTodo();
            return alGuardar();
        }).catch(function (err) { e.guardando = false; e.error = err.message; repintarPanel(); });
    }

    // ---------- Días de entrega de varios meses (mismo día de la semana por área) ----------

    function abrirLoteEnt() {
        var ms = (S.datos.meses || []).filter(function (x) { return x.entrega && !(x.entrega.dias || []).length && x.entrega.se_cambia; });
        var hoy = S.datos.hoy, m = ms.length ? ms[0].mes : +hoy.slice(5, 7), a = ms.length ? ms[0].anio : +hoy.slice(0, 4);
        cerrarTodo();
        S.panel = 'lent';
        S.lent = { dm: m, da: a, hm: m, ha: a, pat: {}, res: null, error: '', guardando: false };
        repintarPanel('#p4c-lent-tit');
        llevarAlPanel();
    }

    function selMesEnt(campo, valor) { return selMes(campo, valor).replace('data-lote=', 'data-lent='); }
    function selAnioEnt(campo, valor) { return selAnio(campo, valor).replace('data-lote=', 'data-lent='); }

    function tablaPatron() {
        var L = S.lent, areas = S.datos.areas_entrega || [], ds = S.datos.dias_semana || [];
        if (!areas.length) return '<div class="p4c-res p4c-res-vacio">No hay áreas con personas activas a las que se aplique el bono «4 Productos».</div>';
        var h = '<div class="p4c-pat-caja"><table class="p4c-pat"><caption class="visually-hidden">Día de la semana de entrega de cada área</caption><thead><tr><th scope="col">Área</th>';
        DIAS.forEach(function (d, i) {
            h += '<th scope="col"><button type="button" class="p4c-pat-col" data-acc="lent-col" data-dsem="' + i + '" aria-label="' + esc((ds[i] || '') + ' para todas las áreas') + '" title="' + esc((ds[i] || '') + ' para todas las áreas') + '">' + d + '</button></th>';
        });
        h += '</tr></thead><tbody>';
        areas.forEach(function (a) {
            var mis = L.pat[a.id] || [];
            h += '<tr><th scope="row"><i class="p4c-chip-c ' + colorDe(a.id) + '" aria-hidden="true"></i>' + esc(a.nombre) + '</th>';
            DIAS.forEach(function (d, i) {
                var on = mis.indexOf(i) >= 0;
                h += '<td><button type="button" class="p4c-pat-dia' + (on ? ' p4c-pat-on ' + colorDe(a.id) : '') + '" data-acc="lent-dia" data-area="' + a.id + '" data-dsem="' + i + '" aria-pressed="' + (on ? 'true' : 'false') + '" aria-label="' + esc(a.nombre + ': ' + (ds[i] || '')) + '">' + d + '</button></td>';
            });
            h += '</tr>';
        });
        return h + '</tbody></table></div>';
    }

    function panelLoteEnt() {
        var L = S.lent, res = L.res, lista = '';
        if (res) {
            lista = '<div class="p4c-lote-res">'
                + (res.nuevos.length ? '<div class="p4c-lote-col"><div class="p4c-lote-col-tit">Se programan (' + res.nuevos.length + ')</div><ul>'
                    + res.nuevos.map(function (n) {
                        var porDia = {}, orden = [];
                        n.dias.forEach(function (x) { if (!porDia[x.fecha]) { porDia[x.fecha] = { areas: [], feriado: x.feriado }; orden.push(x.fecha); } porDia[x.fecha].areas.push(x.area); });
                        return '<li><b>' + esc(n.nombre) + '</b>' + orden.map(function (f) {
                            var d = porDia[f];
                            return '<small>' + esc(fechaLarga(f) + ': ' + d.areas.join(', ')) + '</small>'
                                + (d.feriado != null ? '<small class="p4c-fer-aviso">Es feriado' + (d.feriado ? ' (' + esc(d.feriado) + ')' : '') + ': revíselo después en «Entregas» del mes.</small>' : '');
                        }).join('') + '</li>';
                    }).join('')
                    + '</ul></div>' : '<div class="p4c-lote-col"><div class="p4c-lote-col-tit">No hay meses nuevos que programar</div></div>')
                + (res.omitidos.length ? '<div class="p4c-lote-col"><div class="p4c-lote-col-tit">No se programan (' + res.omitidos.length + ')</div><ul>'
                    + res.omitidos.map(function (n) { return '<li><b>' + esc(n.nombre) + '</b><small>' + esc(n.motivo) + '</small></li>'; }).join('')
                    + '</ul></div>' : '')
                + '</div>';
        }
        var hayPatron = Object.keys(L.pat).some(function (k) { return L.pat[k].length; });
        return '<div class="p4c-panel" role="region" aria-labelledby="p4c-lent-tit">'
            + '<div class="p4c-panel-cab"><h4 class="p4c-panel-tit" id="p4c-lent-tit" tabindex="-1">Días de entrega de varios meses</h4>'
            + '<button type="button" class="p4c-x" data-acc="cerrar" aria-label="Cerrar sin guardar"><i class="bi bi-x-lg" aria-hidden="true"></i></button></div>'
            + '<div class="p4c-lote">'
            + '<div class="p4c-lote-fila"><div class="p4c-campo">Desde<div class="p4c-par">' + selMesEnt('dm', L.dm) + selAnioEnt('da', L.da) + '</div></div>'
            + '<div class="p4c-campo">Hasta<div class="p4c-par">' + selMesEnt('hm', L.hm) + selAnioEnt('ha', L.ha) + '</div></div></div>'
            + tablaPatron()
            + '<small class="p4c-ayuda">En cada mes se usa el primer día elegido de la semana que viene después de que termina su evaluación. Los meses sin ciclo o que ya tienen sus días quedan como están. Primero se ve cómo queda; nada se guarda hasta confirmar.</small>'
            + lista
            + (L.error ? '<div class="p4c-err" role="alert">' + esc(L.error) + '</div>' : '')
            + '<div class="p4c-botones"><span class="p4c-esp"></span><button type="button" class="p4c-btn" data-acc="cerrar">Cancelar</button>'
            + (res && res.nuevos.length
                ? '<button type="button" class="p4c-btn p4c-btn-pri" data-acc="lent-guardar"' + (L.guardando ? ' disabled' : '') + '>' + (L.guardando ? 'Guardando…' : 'Guardar ' + res.nuevos.length + (res.nuevos.length === 1 ? ' mes' : ' meses')) + '</button>'
                : '<button type="button" class="p4c-btn p4c-btn-pri" data-acc="lent-ver"' + (hayPatron && !L.guardando ? '' : ' disabled') + '>Ver cómo queda</button>')
            + '</div></div></div>';
    }

    function tocarPatron(area, dsem) {
        var L = S.lent, mis = (L.pat[area] || []).slice(), i = mis.indexOf(dsem);
        if (i >= 0) mis.splice(i, 1); else mis.push(dsem);
        L.pat[area] = mis.sort();
        L.res = null;
        L.error = '';
        repintarPanel('[data-acc="lent-dia"][data-area="' + area + '"][data-dsem="' + dsem + '"]');
    }

    function tocarColumna(dsem) {
        var L = S.lent, areas = S.datos.areas_entrega || [];
        var todas = areas.every(function (a) { return (L.pat[a.id] || []).indexOf(dsem) >= 0; });
        areas.forEach(function (a) {
            var mis = (L.pat[a.id] || []).filter(function (x) { return x !== dsem; });
            if (!todas) mis.push(dsem);
            L.pat[a.id] = mis.sort();
        });
        L.res = null;
        L.error = '';
        repintarPanel('[data-acc="lent-col"][data-dsem="' + dsem + '"]');
    }

    function pedidoLoteEnt(ensayo) {
        var L = S.lent;
        return { desde_mes: L.dm, desde_anio: L.da, hasta_mes: L.hm, hasta_anio: L.ha, ensayo: ensayo,
            patron: Object.keys(L.pat).filter(function (k) { return L.pat[k].length; }).map(function (k) { return { area_id: +k, dias_semana: L.pat[k] }; }) };
    }

    function verLoteEnt() {
        var L = S.lent;
        L.error = '';
        L.guardando = true;
        repintarPanel();
        api('/api/productos-4/entregas/dias/lote', 'POST', pedidoLoteEnt(true)).then(function (r) {
            L.guardando = false;
            L.res = r;
            repintarPanel('[data-acc="lent-guardar"]');
        }).catch(function (err) { L.guardando = false; L.res = null; L.error = err.message; repintarPanel(); });
    }

    function guardarLoteEnt() {
        var L = S.lent;
        L.guardando = true;
        repintarPanel();
        api('/api/productos-4/entregas/dias/lote', 'POST', pedidoLoteEnt(false)).then(function (r) {
            var n = r.nuevos.length;
            aviso('Listo. Días de entrega de ' + (n === 1 ? '1 mes programados.' : n + ' meses programados.'));
            cerrarTodo();
            return alGuardar();
        }).catch(function (err) { L.guardando = false; L.error = err.message; repintarPanel(); });
    }

    function panel() {
        if (S.panel === 'ed' && S.ed) return panelEditor();
        if (S.panel === 'lote' && S.lote) return panelLote();
        if (S.panel === 'reglas' && S.reg) return panelReglas();
        if (S.panel === 'ent' && S.ent) return panelEnt();
        if (S.panel === 'lent' && S.lent) return panelLoteEnt();
        return '';
    }

    function cerrarTodo() {
        S.panel = null;
        S.ed = null;
        S.lote = null;
        S.reg = null;
        S.ent = null;
        S.lent = null;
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
            else if (acc === 'editar') abrirEditor(+b.getAttribute('data-mes'), +b.getAttribute('data-anio'));
            else if (acc === 'lote') abrirLote();
            else if (acc === 'cerrar') cerrarPanel();
            else if (acc === 'dia') elegirDia(b.getAttribute('data-iso'));
            else if (acc === 'mes-completo') {
                S.ed.ini = iso(S.ed.anio, S.ed.mes, 1);
                S.ed.fin = iso(S.ed.anio, S.ed.mes, diasDelMes(S.ed.mes, S.ed.anio));
                S.ed.error = '';
                repintarPanel('[data-acc="guardar"]');
            }
            else if (acc === 'guardar') guardar();
            else if (acc === 'quitar') quitar();
            else if (acc === 'lote-ver') verLote();
            else if (acc === 'lote-guardar') guardarLote();
            else if (acc === 'reglas') abrirReglas();
            else if (acc === 'reglas-guardar') guardarReglas();
            else if (acc === 'ent') abrirEnt(+b.getAttribute('data-mes'), +b.getAttribute('data-anio'));
            else if (acc === 'ent-area') { S.ent.area = +b.getAttribute('data-area'); S.ent.error = ''; repintarPanel('[data-acc="ent-area"][data-area="' + S.ent.area + '"]'); }
            else if (acc === 'ent-dia') tocarDiaEnt(b.getAttribute('data-iso'));
            else if (acc === 'ent-todas') mismosDiasParaTodas();
            else if (acc === 'ent-vaciar') vaciarEnt();
            else if (acc === 'ent-guardar') guardarEnt();
            else if (acc === 'lent') abrirLoteEnt();
            else if (acc === 'lent-dia') tocarPatron(+b.getAttribute('data-area'), +b.getAttribute('data-dsem'));
            else if (acc === 'lent-col') tocarColumna(+b.getAttribute('data-dsem'));
            else if (acc === 'lent-ver') verLoteEnt();
            else if (acc === 'lent-guardar') guardarLoteEnt();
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
            } else if (t.matches('[data-lent]') && S.lent) {
                S.lent[t.getAttribute('data-lent')] = +t.value;
                S.lent.res = null;
                S.lent.error = '';
                repintarPanel();
            } else if (t.matches('[data-regla="horas"]') && S.reg) {
                alEscribirHoras(t.value);
            } else if (t.matches('[data-regla]') && S.reg) {
                var campo = t.getAttribute('data-regla');
                S.reg[campo] = t.value;
                S.reg.error = '';
                repintarPanel('[data-regla="' + campo + '"]:checked');
            }
        });
        raiz.addEventListener('input', function (ev) {
            if (ev.target.matches('[data-regla="horas"]') && S.reg) alEscribirHoras(ev.target.value);
        });
        raiz.addEventListener('keydown', function (ev) {
            if (ev.key === 'Escape' && S.panel) { cerrarPanel(); }
        });
    }

    window.P4Calendario = { cargar: cargar };
})();

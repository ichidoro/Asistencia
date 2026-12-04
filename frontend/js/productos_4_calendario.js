// productos_4_calendario.js - Pestaña Calendario de 4 Productos (04-12-2026): qué días se evalúan para el beneficio
// de cada mes. La ve quien entra a 4 Productos; la programa quien tiene el permiso «productos_4.calendario».
// Las reglas viven en el servidor (productos_4_ciclos.py): aquí se muestran y se avisa lo que el servidor rechaza.
// Se arma con cadenas, sin plantillas, porque el minificador del servidor las rompe.
(function () {
    'use strict';

    var MESES = ['Enero', 'Febrero', 'Marzo', 'Abril', 'Mayo', 'Junio', 'Julio', 'Agosto', 'Septiembre', 'Octubre',
        'Noviembre', 'Diciembre'];
    var DIAS = ['L', 'M', 'M', 'J', 'V', 'S', 'D'];
    var ESTADOS = {
        abierto: 'Abierto', por_empezar: 'Por empezar', cerrado: 'Cerrado', cierre: 'Período de cierre', sin_ciclo: 'Sin ciclo'
    };
    // panel: null, «ed» (un mes) o «lote» (varios meses)
    var S = { anio: null, datos: null, panel: null, ed: null, lote: null };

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
        raiz.innerHTML = '<section class="p4c" aria-label="Calendario de 4 Productos">'
            + cabecera(d) + leyenda()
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
        if (S.panel === 'ed' && S.ed) {
            var t = document.querySelector('.p4c-mes[data-mes="' + S.ed.mes + '"][data-anio="' + S.ed.anio + '"]');
            if (t) t.classList.add('p4c-mes-activo');
        }
        if (enfocar) {
            var b = caja.querySelector(enfocar);
            if (b) b.focus();
        }
    }

    function cabecera(d) {
        return '<header class="p4c-cab"><div class="p4c-cab-txt"><h3 class="p4c-tit">Ciclos de evaluación ' + d.anio + '</h3>'
            + '<p class="p4c-sub">Qué días se evalúan para el beneficio de cada mes. La elección de productos se cierra sola al terminar el último día del ciclo.</p></div>'
            + '<div class="p4c-acc"><div class="p4c-seg" role="group" aria-label="Año">'
            + '<button type="button" data-acc="anio" data-delta="-1" aria-label="Año anterior"><i class="bi bi-chevron-left" aria-hidden="true"></i></button>'
            + '<b class="p4c-seg-anio">' + d.anio + '</b>'
            + '<button type="button" data-acc="anio" data-delta="1" aria-label="Año siguiente"><i class="bi bi-chevron-right" aria-hidden="true"></i></button></div>'
            + (d.puede_programar ? '<button type="button" class="p4c-btn p4c-btn-pri" data-acc="lote"><i class="bi bi-calendar-plus" aria-hidden="true"></i>Programar varios meses</button>' : '')
            + '</div></header>'
            + (d.puede_programar ? '' : '<div class="p4c-nota">Para programar los ciclos se necesita el permiso «Calendario» de 4 Productos (Configuración → Seguridad).</div>');
    }

    function leyenda() {
        var item = function (cls, txt) { return '<li><i class="p4c-muestra ' + cls + '" aria-hidden="true"></i>' + txt + '</li>'; };
        return '<ul class="p4c-leyenda" aria-label="Qué significa cada color">'
            + item('p4d-ciclo', 'Días del ciclo del mes') + item('p4d-cierre', 'Medido con el período de cierre')
            + item('p4d-otro', 'Cuenta para el mes de al lado') + item('p4d-nada', 'No cuenta en ningún mes')
            + item('p4d-hoy', 'Hoy') + item('p4d-fer', 'Feriado') + '</ul>';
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
            + '</article>';
    }

    function grilla(mes, anio, propio, editor) {
        var h = '<div class="p4c-grilla' + (editor ? ' p4c-grilla-ed' : '') + '">';
        DIAS.forEach(function (d, i) { h += '<div class="p4c-dsem' + (i === 6 ? ' p4c-dsem-dom' : '') + '" aria-hidden="true">' + d + '</div>'; });
        for (var b = 0; b < huecoInicial(mes, anio); b++) h += '<div class="p4c-hueco" aria-hidden="true"></div>';
        for (var d = 1; d <= diasDelMes(mes, anio); d++) {
            var s = iso(anio, mes, d);
            h += editor ? diaEditor(s) : diaVista(s, propio);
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
        return '<div class="' + cls + '" title="' + esc(tit.join(' · ')) + '">' + (+s.slice(8)) + '</div>';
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
        S.panel = 'ed';
        S.lote = null;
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
        S.panel = 'lote';
        S.ed = null;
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

    function panel() {
        if (S.panel === 'ed' && S.ed) return panelEditor();
        if (S.panel === 'lote' && S.lote) return panelLote();
        return '';
    }

    function cerrarPanel() {
        S.panel = null;
        S.ed = null;
        S.lote = null;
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
            if (acc === 'anio') { S.panel = null; S.ed = null; S.lote = null; cargar(S.anio + (+b.getAttribute('data-delta'))); }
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
            }
        });
        raiz.addEventListener('keydown', function (ev) {
            if (ev.key === 'Escape' && S.panel) { cerrarPanel(); }
        });
    }

    window.P4Calendario = { cargar: cargar };
})();

/**
 * Vista «Fill Rate» de la grilla de Marcaciones (bono semanal, pedido de la persona dueña, 23-11-2026).
 * Cada día de turno de quien tiene el bono parte en «cumple» (✓); con un clic se marca «no cumple» (N/C), con un
 * comentario, y se pierde la semana completa. Los días con justificación muestran su sigla con el efecto configurado en
 * el bono (proporcional o pierde). Un feriado o libre se ve siempre como tal y nunca queda en «?»; si tiene libreta se
 * puede ingresar, y solo entonces cuenta (26-12-2026). En el domingo va el resultado de la semana. El cálculo lo hace el servidor
 * (bono_semanal.py) y llega en bonos_evaluacion de la grilla; este archivo solo lo dibuja y manda las marcas.
 * Todo vive en window.mxBs*; marcaciones_ui.js solo lo llama (botón de la vista, celda y leyenda).
 */
(function () {
    'use strict';

    const esc = s => window.Ayuda.esc(s);
    const pesos = n => '$' + Math.round(Number(n || 0)).toLocaleString('es-CL');
    const ddmm = f => String(f).slice(8, 10) + '-' + String(f).slice(5, 7);
    const authHead = () => ({ 'Authorization': `Bearer ${localStorage.getItem('access_token')}`, 'Content-Type': 'application/json' });

    function datos() {
        return (window.stateMarcacionesApp && window.stateMarcacionesApp.data) || null;
    }

    // El bono semanal de la grilla: el primero que llega en la evaluación de bonos ({nombre, id})
    function bonoSemanal(d) {
        d = d || datos();
        const ev = (d && d.bonos_evaluacion) || {};
        for (const emp of Object.keys(ev)) {
            for (const nombre of Object.keys(ev[emp] || {})) {
                const r = ev[emp][nombre];
                if (r && r.semanal) return { nombre, id: r.bono_id };
            }
        }
        return null;
    }

    function evalDe(emp) {
        const b = bonoSemanal();
        const d = datos();
        if (!b || !d || !d.bonos_evaluacion) return null;
        const e = d.bonos_evaluacion[emp.id] || d.bonos_evaluacion[String(emp.id)] || {};
        const r = e[b.nombre];
        return r && r.semanal && r.aplica !== false ? r : null;
    }

    // ¿El día es de la semana que sigue? (empieza en este período y se paga en el siguiente, donde cae su domingo)
    function deSemanaSiguiente(r, fecha) {
        const s = r && r.semana_siguiente;
        return !!(s && fecha >= s.desde && fecha <= s.hasta);
    }

    // Un día que la persona no cobra en este tramo: su semana es de otro, que tiene sus propias fechas (dueño, 26-12-2026)
    function deOtroTramo(r, fecha) {
        const t = r && r.tramo_fr;
        return !!(t && (fecha < t.desde || fecha > t.hasta));
    }

    // La semana que sigue se marca en el período siguiente, donde cae su domingo y se ve completa (dueño, 29-11-2026):
    // aquí sus días quedan solo de lectura. Un día del período anterior (primera semana) lo bloquea el cierre de este
    // período, que es el que paga la semana (lo revisa el servidor al guardar)
    function puedeEditar(r, fecha) {
        const d = datos();
        if (fecha && deSemanaSiguiente(r, fecha)) return false;
        const cerrado = !!(d && d.periodo && d.periodo.cerrado);
        const permiso = typeof AuthService !== 'undefined' && AuthService.hasPermission ? AuthService.hasPermission('marcaciones.editar') : false;
        return permiso && !cerrado;
    }

    // Las notas de crédito del día: las de las semanas de este período y las de la semana que sigue
    const notasDelDia = (r, fecha) => (r.notas_credito || []).concat(r.notas_siguiente || []).filter(n => n.fecha === fecha);

    // ¿Hay alguien en la grilla con el bono semanal? (para mostrar el botón de la vista)
    window.mxBsHay = function (respData) {
        const b = bonoSemanal(respData);
        if (!b) return false;
        const ev = (respData && respData.bonos_evaluacion) || {};
        return Object.keys(ev).some(k => ev[k] && ev[k][b.nombre] && ev[k][b.nombre].aplica !== false);
    };
    window.mxBsNombre = function (respData) {
        const b = bonoSemanal(respData);
        return b ? b.nombre : 'Fill Rate';
    };

    const SEM = {
        obtiene: ['bs-ok', ''], proporcional: ['bs-pr', ''], pierde: ['bs-x', ''], en_curso: ['bs-curso', '$0 · en curso'],
        por_evaluar: ['bs-curso', ''], sin_turno: ['bs-nada', 'sin turno']
    };

    function chipSemana(r, fecha) {
        const s = (r.semanas || []).find(x => x.hasta === fecha);
        if (!s) return '';
        const c = SEM[s.estado] || SEM.sin_turno;
        const tit = 'Semana ' + ddmm(s.desde) + ' al ' + ddmm(s.hasta) + ': '
            + (s.estado === 'pierde' ? 'no se paga (' + (s.perdidos || []).map(p => ddmm(p.fecha) + ' ' + p.causa).join('; ') + ')'
                : s.estado === 'proporcional' ? pesos(s.monto) + ' de ' + pesos(s.monto_completo) + ' (' + s.dias_proporcion + ' de ' + s.dias_turno + ' días en proporción)'
                    : s.estado === 'en_curso' ? 'en curso: parte en $0; si cumple hasta el domingo, ' + pesos(s.monto_posible != null ? s.monto_posible : s.monto_completo)
                        : s.estado === 'por_evaluar' ? 'queda en $0 hasta evaluar ' + (s.faltan || []).map(ddmm).join(', ') + '; si todos cumplen, ' + pesos(s.monto_posible)
                            : s.estado === 'sin_turno' ? 'sin días de turno' : pesos(s.monto));
        // Mientras falten días por evaluar, la semana dice cuántos (dueño, 23-11-2026)
        const nf = (s.faltan || []).length;
        const texto = s.estado === 'por_evaluar' ? 'Faltan ' + nf + (nf === 1 ? ' día' : ' días') : (c[1] || pesos(s.monto));
        return '<span class="bs-sem ' + c[0] + '" title="' + esc(tit) + '">' + esc(texto) + '</span>';
    }

    // Contenido de la celda de un día en la vista Fill Rate. normal(): lo que mostraría la vista Conceptos.
    window.mxBsCelda = function (emp, fecha, di, normal) {
        const r = evalDe(emp);
        if (!r) return '<span class="bs-na">·</span>';
        if (deOtroTramo(r, fecha)) return '<span class="bs-na" title="Esta semana se paga en otro tramo">·</span>';
        const cod = (r.dias || {})[fecha];
        const editable = puedeEditar(r, fecha);
        // Feriado o libre con libreta: se ve como feriado o libre aunque se haya trabajado (dueño, 26-12-2026)
        const descanso = (r.descansos || {})[fecha];
        const pastilla = (estado) => (typeof window._analiticaCellBadge === 'function' ? window._analiticaCellBadge({ estado }) : '');
        // En la semana que sigue, el aviso al pasar el mouse dice dónde se evalúa y se paga
        const esSig = deSemanaSiguiente(r, fecha);
        const sig = esSig ? ' · semana del ' + ddmm(r.semana_siguiente.desde) + ' al ' + ddmm(r.semana_siguiente.hasta)
            + ': se marca, se evalúa y se paga en el período siguiente, donde cae su domingo' : '';
        // En la semana que sigue, una flecha dice que esos días se marcan en el período siguiente
        const flecha = esSig ? '<span class="bs-sig" title="' + esc('Se marca en el período siguiente' + sig) + '">→</span>' : '';
        const boton = (clase, texto, tit) => '<span class="bs-dia ' + clase + (editable ? ' bs-click' : '') + '" title="' + esc(tit + sig) + '">' + texto + '</span>';
        // Los estados del día (justificado, inasistencia, libre, feriado…) se ven IGUAL que en el resto de las vistas de la
        // grilla: la misma pastilla de la vista Conceptos, sin marco ni estilo propio (dueño, 23-11-2026). Si el día no tiene
        // registro pero sí justificación, se dibuja la pastilla de ese estado, también la de siempre.
        const estadoNormal = () => {
            const n = typeof normal === 'function' ? normal() : '';
            if (n) return n;
            const sigla = (r.justif || {})[fecha];
            // Días fuera del período (la primera semana, o las que suman las fechas propias del Fill Rate)
            const fuera = (r.estados_fuera || {})[fecha];
            if (fuera && typeof window._analiticaCellBadge === 'function') {
                return window._analiticaCellBadge(sigla ? { estado: fuera, justificacion_id: 1, nomenclatura: sigla } : { estado: fuera });
            }
            if (!sigla || typeof window._analiticaCellBadge !== 'function') return '';
            const e = Object.entries(window._estadosAsistencia || {}).find(([, x]) => String(x.short_label || '').toUpperCase() === String(sigla).toUpperCase());
            return e ? window._analiticaCellBadge({ estado: e[0] }) : '';
        };
        const ncs = notasDelDia(r, fecha);
        const marcaNc = () => {
            if (!ncs.length) return '';
            // Cuántas notas de crédito tiene el día, con su número y razón al pasar el mouse
            const tit = ncs.map(n => (n.numero ? 'NC ' + n.numero : 'NC sin número') + ' · ' + (n.razon || '') + (n.descuenta && n.monto ? ' · descuenta ' + pesos(n.monto) : '')
                + (n.rol === 'peoneta' ? ' (del chofer con que iba)' : '')).join(' | ');
            // «1 NC», «2 NC»… del color del día: rojo si no cumple, verde si cumple (dueño, 23-11-2026)
            const color = cod === 'nc' ? ' bs-x' : (cod === 'cumple' || cod === 'ok') ? ' bs-ok' : (ncs.some(n => n.culpa) ? ' bs-x' : ' bs-ok');
            return '<span class="bs-ncn' + color + '" title="' + esc(tit) + '">' + ncs.length + ' NC</span>';
        };
        if (cod === 'libre_libreta') {
            const mas = editable ? '<span class="bs-mas" title="' + esc((descanso === 'FERIADO' ? 'Feriado' : 'Libre') + ' con libreta: no se evalúa. Si quiere, ingrese aquí el Fill Rate y entonces cuenta' + sig) + '">+</span>' : '';
            return '<div class="bs-cel' + (editable ? ' bs-click' : '') + '">' + pastilla(descanso) + marcaNc() + mas + flecha + '</div>';
        }
        if (!['cumple', 'ok', 'nc', 'pendiente', 'sin_evaluar'].includes(cod)) {
            if (cod === 'fuera') return '<span class="bs-na" title="Sin turno ese día">·</span>';
            const est = estadoNormal() || (cod === 'libre' ? '<span class="bs-na" title="Libre o feriado">·</span>' : '');
            return (ncs.length || flecha) ? '<div class="bs-cel">' + est + marcaNc() + flecha + '</div>' : est;
        }
        let html;
        // Cada día trabajado se marca: ✓ cumple, ✗ no cumple, «?» falta evaluar (dueño, 23-11-2026)
        if (cod === 'cumple' || cod === 'ok') html = boton('bs-ok', '✓', 'Cumple' + (editable ? ' · clic para cambiar' : ''));
        else if (cod === 'nc') {
            const p = (r.perdidos || []).find(x => x.fecha === fecha);
            html = boton('bs-x', '✗', (p ? p.causa : 'No cumple') + (editable ? ' · clic para cambiar' : ''));
        } else if (cod === 'sin_evaluar') html = boton('bs-sin', '?', 'Falta evaluar: marque «Cumple» o «No cumple»' + (editable ? ' · clic para evaluar' : ''));
        else html = '<span class="bs-vacio' + (editable ? ' bs-click' : '') + '" title="' + esc('Día por llegar' + (editable ? ' · clic para cambiar' : '') + sig) + '"></span>';
        return '<div class="bs-cel">' + (descanso ? pastilla(descanso) : '') + html + marcaNc() + flecha + '</div>';
    };

    // Días del período anterior que son de la primera semana: la semana empieza antes del período y se paga en este,
    // donde cae su domingo. En la vista Fill Rate van como columnas al inicio, para marcar la semana completa aquí
    // (dueño, 29-11-2026). Solo se ven en esta vista: las horas y el resto del período no cambian.
    const isoDe = (dt) => dt.getFullYear() + '-' + String(dt.getMonth() + 1).padStart(2, '0') + '-' + String(dt.getDate()).padStart(2, '0');
    // El servidor dice qué semanas paga este período (tramo_fr): un tramo puede tener sus propias fechas de Fill Rate, inicial
    // y final, aparte de la asistencia (dueño, 26-12-2026). Sin ese dato (cierres guardados antes), la regla de siempre: donde cae el domingo.
    function rangoDelTramo() {
        const b = bonoSemanal();
        const ev = (datos() || {}).bonos_evaluacion || {};
        const t = b ? Object.keys(ev).map(k => (ev[k] || {})[b.nombre]).filter(r => r && r.aplica !== false && r.tramo_fr).map(r => r.tramo_fr) : [];
        if (!t.length) return null;
        return { desde: t.map(x => x.desde).sort()[0], hasta: t.map(x => x.hasta).sort().pop(), propia: t.some(x => x.propia) };
    }
    // Los días entre dos fechas, sin incluir ninguna de las dos
    function entre(a, b) {
        const out = [];
        const x = new Date(a + 'T12:00:00');
        for (x.setDate(x.getDate() + 1); isoDe(x) < b; x.setDate(x.getDate() + 1)) out.push(isoDe(x));
        return out;
    }
    window.mxBsDiasPrevios = function (dates) {
        if (!dates || !dates.length) return [];
        const t = rangoDelTramo();
        if (t) return t.desde < dates[0] ? [t.desde].concat(entre(t.desde, dates[0])) : [];
        const d0 = new Date(dates[0] + 'T12:00:00');
        const out = [];
        for (let i = (d0.getDay() + 6) % 7; i >= 1; i--) { const x = new Date(d0); x.setDate(d0.getDate() - i); out.push(isoDe(x)); }
        return out;
    };
    // Días de la semana cortada al final del período (empieza aquí y termina en el siguiente): en la vista Fill Rate no se
    // ven, porque esa semana no se paga en este período; se ven y se marcan completos en el siguiente (dueño, 29-11-2026)
    window.mxBsDiasSiguientes = function (dates) {
        if (!dates || !dates.length) return [];
        // Tampoco se ven los primeros días si su semana ya la pagó el tramo anterior
        const t = rangoDelTramo();
        if (t) return dates.filter(d => d < t.desde || d > t.hasta);
        const fin = new Date(dates[dates.length - 1] + 'T12:00:00');
        if (fin.getDay() === 0) return [];
        const lunes = new Date(fin); lunes.setDate(fin.getDate() - ((fin.getDay() + 6) % 7));
        const desde = isoDe(lunes);
        return dates.filter(d => d >= desde);
    };
    // Días después del período que suman las fechas propias del Fill Rate (diciembre: 26 y 27), con su «Total semana»
    window.mxBsDiasPosteriores = function (dates) {
        const t = dates && dates.length ? rangoDelTramo() : null;
        const ult = t ? dates[dates.length - 1] : '';
        return t && t.hasta > ult ? entre(ult, t.hasta).concat(t.hasta) : [];
    };
    const esDomingo = f => new Date(f + 'T12:00:00').getDay() === 0;
    window.mxBsTituloPosteriores = dias => 'Hasta el ' + ddmm(dias[dias.length - 1]);
    window.mxBsCabeceraFuera = (f, despues) => window.mxBsCabeceraPrevia(f, despues ? 'Después del período: este tramo paga el Fill Rate de esta semana' : '')
        + (esDomingo(f) ? '<th class="col-day bs-sem-th text-center p-1" title="Total de la semana del bono"><div class="dh-wd">Total</div><div class="dh-wd">semana</div></th>' : '');
    window.mxBsCeldaFuera = (emp, f, despues) => window.mxBsCeldaPrevia(emp, f, despues ? 'posterior al período' : '') + (esDomingo(f) ? window.mxBsSemanaCelda(emp, f) : '');
    const MESES = ['ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'sep', 'oct', 'nov', 'dic'];
    const DIAS = ['DOM', 'LUN', 'MAR', 'MIÉ', 'JUE', 'VIE', 'SÁB'];
    window.mxBsCabeceraPrevia = function (fecha, titulo) {
        const dt = new Date(fecha + 'T12:00:00');
        return '<th class="col-day bs-prev-th text-center p-1" style="min-width:48px;font-size:0.75rem;white-space:nowrap;"'
            + ' title="' + esc(titulo || 'Del período anterior: se marca aquí porque su semana se paga en este período') + '">'
            + '<div class="dh-wd">' + DIAS[dt.getDay()] + '</div><div class="dh-dn">' + String(dt.getDate()).padStart(2, '0') + '</div>'
            + '<div class="bs-prev-mes">' + MESES[dt.getMonth()] + '</div></th>';
    };
    window.mxBsCeldaPrevia = function (emp, fecha, cual) {
        const r = evalDe(emp);
        const cont = r ? window.mxBsCelda(emp, fecha, null, () => '') : '';
        return '<td class="col-day bs-prev-td text-center p-0 align-middle cell-clickable" tabindex="0" role="button" data-fecha="' + fecha + '"'
            + ' aria-label="' + esc('Fill Rate del ' + ddmm(fecha) + ', ' + (cual || 'del período anterior')) + '"'
            + ' style="min-width:48px;height:28px;cursor:pointer;" onclick="window.mxBsMarcar(' + Number(emp.id) + ',\'' + fecha + '\')">'
            + (cont || '<span class="bs-na">·</span>') + '</td>';
    };

    // Columna «Total semana», después de cada domingo: el resultado de la semana que termina ese día
    window.mxBsSemanaCelda = function (emp, domingo) {
        const r = evalDe(emp);
        const cont = r ? chipSemana(r, domingo) : '';
        // La semana perdida ($0) lleva rayas rojas, como los días sin turno pero en rojo (dueño, 23-11-2026)
        const s = r ? (r.semanas || []).find(x => x.hasta === domingo) : null;
        const perdida = s && s.estado === 'pierde' ? ' bs-sem-perdida' : '';
        return '<td class="col-day bs-sem-td' + perdida + ' text-center p-0 align-middle">' + (cont || '<span class="bs-na">·</span>') + '</td>';
    };

    window.mxBsLeyenda = function () {
        const b = bonoSemanal();
        return '<span class="bs-ley"><b>' + esc(b ? b.nombre : 'Fill Rate') + '</b> · semana de lunes a domingo:</span>'
            + '<span><span class="bs-dia bs-ok">✓</span> cumple</span>'
            + '<span><span class="bs-dia bs-x">✗</span> no cumple: pierde la semana</span>'
            + '<span><span class="bs-dia bs-sin">?</span> falta evaluar: no se puede cerrar el período</span>'
            + '<span>Días justificados: con su estado de siempre</span>'
            + '<span>Feriados y libres: no se evalúan; con libreta llevan <span class="bs-mas">+</span> y cuentan solo si se ingresa el Fill Rate</span>'
            + '<span><span class="bs-ncn bs-ok">1 NC</span><span class="bs-ncn bs-x" style="margin-left:4px">2 NC</span> cuántas notas de crédito tiene el día, del color del día</span>'
            + '<span>«Total semana»: el resultado de cada semana</span>'
            + '<span>Se ven las semanas que paga este período, completas: los días de otro período van en gris</span>'
            + (((t) => t && t.propia ? '<span><b>Fechas propias de este tramo: ' + window.formatFechaDDMMYYYY(t.desde) + ' al ' + window.formatFechaDDMMYYYY(t.hasta) + '</b> (Configuración › Tramos de cierre)</span>' : '')(rangoDelTramo()))
            + (puedeEditar() ? '<span class="text-muted">Clic en un día: «Cumple» o «No cumple»</span>' : '');
    };

    // Razones de nota de crédito (Configuración › Notas de crédito), leídas cada vez que se abre un día: si alguien cambia
    // una razón (por ejemplo, la enciende para «descontar los productos») la ventana lo sabe sin recargar la página
    // (dueño, 25-11-2026: una razón que descuenta no pedía el monto)
    async function razones() {
        try {
            const r = await fetch('/api/configuracion/razones-nota-credito/', { headers: authHead() });
            return r.ok ? await r.json() : [];
        } catch (e) { return []; }
    }

    // Peonetas de la grilla que tienen el bono (para elegir con quién iba el chofer ese día)
    function peonetasConBono() {
        const d = datos();
        const esPeoneta = e => typeof window.categoriaCargo === 'function' && window.categoriaCargo(e.cargo || '') === 'peoneta';
        return ((d && d.empleados) || []).filter(e => esPeoneta(e) && evalDe(e))
            .sort((a, b) => String(a.nombre_completo || '').localeCompare(String(b.nombre_completo || ''), 'es'));
    }

    // Clic en un día de la vista (dueño, 23-11-2026): «Cumple» o «No cumple», con las notas de crédito del día (cada una
    // con su número y su razón; si alguna es responsabilidad del chofer, no cumple; si no, cumple; si la razón descuenta los
    // productos, pide su valor), comentario y, para un chofer, los peonetas que iban con él ese día (reciben la misma
    // marca). Se abre con lo que ya estaba, para corregirlo.
    window.mxBsMarcar = async function (empId, fecha) {
        const b = bonoSemanal();
        const d = datos();
        if (!b || !d) return;
        const emp = (d.empleados || []).find(e => Number(e.id) === Number(empId)) || { id: empId };
        const r = evalDe(emp);
        if (!r) return;
        if (deOtroTramo(r, fecha)) {
            if (window.Avisos) window.Avisos.info('Esta semana se paga en otro tramo: se marca allá.');
            return;
        }
        const cod = (r.dias || {})[fecha];
        const sigla = (r.justif || {})[fecha];
        const descanso = (r.descansos || {})[fecha];
        if (!['ok', 'nc', 'pendiente', 'cumple', 'sin_evaluar', 'libre_libreta'].includes(cod)) {
            if (window.Avisos) window.Avisos.info(cod === 'libre' ? 'Feriado o libre sin libreta: no se evalúa ni se puede ingresar el Fill Rate.'
                : sigla ? 'Ese día tiene «' + sigla + '»: no trabajó, así que no se evalúa ni puede tener nota de crédito.'
                    : cod === 'justificado' || cod === 'proporcion' || cod === 'pierde' ? 'Día justificado o con inasistencia: lo decide la configuración del bono.'
                        : 'Este día no se evalúa en este período.');
            return;
        }
        if (deSemanaSiguiente(r, fecha)) {
            if (window.Avisos) window.Avisos.info('Esta semana termina en el período siguiente: se marca allá, donde se ve completa y se paga.');
            return;
        }
        if (!puedeEditar(r, fecha)) { if (window.Avisos) window.Avisos.info('Período cerrado o sin permiso para cambiarlo.'); return; }
        const quien = emp.nombre_completo || emp.nombre || '';
        const previa = (r.marcas || {})[fecha] || {};
        const notasPrevias = notasDelDia(r, fecha).filter(n => n.rol === 'chofer');
        const todas = await razones();
        const usadas = new Set(notasPrevias.map(n => n.razon));
        const lista = todas.filter(x => x.activa || usadas.has(x.nombre));
        const esChofer = typeof window.categoriaCargo === 'function' && window.categoriaCargo(emp.cargo || '') === 'chofer';
        let peon = [], propuestos = [];
        if (esChofer) {
            peon = peonetasConBono();
            const guardados = (notasPrevias[0] && notasPrevias[0].peonetas_ids) || [];
            if (guardados.length) propuestos = guardados;
            else {
                try {
                    const rr = await fetch('/api/asistencia/bono-semanal/acompanantes/?chofer_id=' + Number(empId) + '&fecha=' + fecha, { headers: authHead() });
                    propuestos = rr.ok ? ((await rr.json()).peonetas_ids || []) : [];
                } catch (e) { propuestos = []; }
            }
        }
        const nombreDe = p => (window.nombreTitulo ? window.nombreTitulo(p.nombre_completo) : p.nombre_completo);
        const UI = window.mxBsUi;
        // Encabezado: el nombre de la persona; debajo, el bono y el día (dueño, 23-11-2026)
        const yaMarcado = !!previa.marca;
        const html = '<div class="av-quien">' + esc(b.nombre + ' · ' + window.formatFechaDDMMYYYY(fecha) + (yaMarcado ? ' · editar evaluación' : '')) + '</div>'
            + '<div class="av-tx">' + (yaMarcado ? 'Hoy está marcado <b>«' + (previa.marca === 'cumple' ? 'Cumple' : 'No cumple') + '»</b>' + (previa.usuario ? ' por ' + esc(previa.usuario) : '')
                + (notasPrevias.length ? ', con ' + (notasPrevias.length === 1 ? '1 nota de crédito' : notasPrevias.length + ' notas de crédito') : '') + '. Cambie lo que necesite y guarde, o elimine la marca.'
                : (descanso ? 'Es ' + (descanso === 'FERIADO' ? 'feriado' : 'día libre') + ' y tiene libreta: no es obligatorio evaluarlo. Si lo ingresa, cuenta en la semana. ' : '')
                    + 'Marque «Cumple» o «No cumple». Si un día no cumple, la semana no se paga.') + '</div>'
            + '<div class="av-campos bs-campos">'
            + '<section class="bs-seccion"><div class="bs-seccion-cab"><span class="bs-notas-tit">Notas de crédito del día</span>'
            + '<button type="button" id="bs-nota-mas" class="bs-nota-mas"><i class="bi bi-plus-lg" aria-hidden="true"></i> Agregar nota de crédito</button></div>'
            + '<div id="bs-notas" class="bs-notas"></div>'
            + '<div id="bs-notas-vacio" class="bs-vacio">Sin notas de crédito: el día se marca a mano con «Cumple» o «No cumple».</div>'
            + (lista.length ? '' : '<small>No hay razones: créelas en Configuración › Notas de crédito.</small>') + '</section>'
            + '<div id="bs-efecto" class="bs-efecto" role="status"></div>'
            + '<label for="bs-coment" class="bs-etq">Comentario<input id="bs-coment" type="text" placeholder="Por ejemplo: no completó la carga" value="' + esc(previa.comentario || '') + '"></label>'
            + (esChofer ? '<section class="bs-seccion"><span class="bs-notas-tit">Peonetas que iban con el chofer <i>(reciben la misma marca)</i></span>'
                + '<div id="bs-peon" class="bs-peon"></div>'
                + (propuestos.length ? '<small>' + (notasPrevias.length ? 'Los que se guardaron ese día' : 'Propuestos desde la libreta de ese día') + '; se pueden cambiar.</small>' : '') + '</section>' : '')
            + '</div>'
            + (yaMarcado ? '<div style="margin-top:12px;text-align:left"><button type="button" id="bs-eliminar" class="bs-eliminar">'
                + '<i class="bi bi-trash3" aria-hidden="true"></i> Eliminar marca y sus notas (el día queda sin marcar)</button></div>' : '');
        if (!window.Swal) { if (window.Avisos) window.Avisos.error('No se pudo abrir la ventana.'); return; }
        let eliminar = false;
        const notasUi = [];
        const leerNotas = () => notasUi.filter(n => n.el.isConnected).map(n => n.leer());
        const validar = (notas) => {
            const vistos = new Set();
            for (const n of notas) {
                if (!n.numero) return 'Cada nota de crédito necesita su número.';
                if (vistos.has(n.numero.toUpperCase())) return 'La nota de crédito ' + n.numero + ' está repetida.';
                vistos.add(n.numero.toUpperCase());
                if (!n.razon_id) return 'Elija la razón de la nota de crédito ' + n.numero + '.';
                if (n.descuenta && !(n.monto > 0)) return 'La nota de crédito ' + n.numero + ' descuenta los productos: indique su valor.';
            }
            return '';
        };
        let selP = [];
        const peonetasElegidos = () => esChofer ? [...new Set(selP.map(s => Number(s.get() || 0)).filter(Boolean))] : [];
        const res = await window.Swal.fire({
            title: (window.nombreTitulo ? window.nombreTitulo(quien) : quien),
            html: html, width: 'min(720px, calc(100vw - 32px))',
            showDenyButton: true, showCancelButton: true, reverseButtons: true, focusConfirm: false,
            // Con una lista abierta, Escape la cierra a ella y no a toda la ventana
            allowEscapeKey: () => !document.querySelector('.bs-lista:not(.sale)'),
            confirmButtonText: 'No cumple', denyButtonText: 'Cumple', cancelButtonText: 'Cancelar',
            customClass: { confirmButton: 'av-btn av-btn-borra', denyButton: 'av-btn av-btn-pri', title: 'bs-titulo' },
            didClose: () => { if (UI) UI.cerrarListas(); },
            didOpen: () => {
                const cont = document.getElementById('bs-notas');
                const vacio = document.getElementById('bs-notas-vacio');
                // Con notas de crédito, sus razones deciden: se oculta «Cumple» / «No cumple» y queda un solo «Guardar»
                const pintar = () => {
                    const notas = leerNotas();
                    vacio.style.display = notas.length ? 'none' : '';
                    const efecto = document.getElementById('bs-efecto');
                    const deny = window.Swal.getDenyButton(), conf = window.Swal.getConfirmButton();
                    const conRazon = notas.filter(n => n.razon_id);
                    if (notas.length) {
                        deny.style.display = 'none';
                        conf.textContent = 'Guardar';
                        const culpa = conRazon.some(n => n.culpa);
                        const desc = conRazon.filter(n => n.descuenta).reduce((s, n) => s + (n.monto || 0), 0);
                        efecto.className = 'bs-efecto' + (conRazon.length ? ' ver ' + (culpa ? 'mal' : 'ok') : '');
                        efecto.textContent = !conRazon.length ? '' : (culpa ? 'Hay una nota por responsabilidad del chofer: el día queda «No cumple» y la semana no se paga.'
                            : 'Ninguna nota es responsabilidad del chofer: el día queda «Cumple».') + (desc > 0 ? ' Valor a descontar al chofer: ' + pesos(desc) + '.' : '');
                    } else {
                        deny.style.display = '';
                        conf.textContent = 'No cumple';
                        efecto.className = 'bs-efecto';
                        efecto.textContent = '';
                    }
                };
                const agregar = (previaNota) => {
                    const n = UI.crearNota({ razones: lista, previa: previaNota, alCambiar: pintar, alQuitar: pintar });
                    notasUi.push(n);
                    cont.appendChild(n.el);
                    pintar();
                    return n;
                };
                notasPrevias.forEach(p => agregar(p));
                document.getElementById('bs-nota-mas').addEventListener('click', () => { agregar(null).foco(); });
                // Peonetas: el segundo aparece cuando hay un primero, y nadie se puede elegir dos veces
                const peonEl = document.getElementById('bs-peon');
                if (peonEl) {
                    const opciones = (i) => peon.map(p => ({ valor: p.id, etiqueta: nombreDe(p),
                        off: selP.some((x, j) => j !== i && x.get() === String(p.id)), extra: 'ya elegido' }));
                    const refrescar = () => {
                        selP.forEach((s, i) => s.poner(opciones(i)));
                        selP[1].el.classList.toggle('ver', !!selP[0].get());
                        if (!selP[0].get()) selP[1].set('');
                    };
                    selP = [0, 1].map(i => UI.crearSelect({ opciones: opciones(i), valor: propuestos[i] || '', vacio: 'Ninguno', buscar: true,
                        ariaLabel: i ? 'Segundo peoneta' : 'Primer peoneta', aviso: 'Ningún peoneta coincide', onCambio: refrescar }));
                    selP.forEach(s => peonEl.appendChild(s.el));
                    refrescar();
                }
                const del = document.getElementById('bs-eliminar');
                if (del) del.addEventListener('click', () => { eliminar = true; window.Swal.close(); });
            },
            preConfirm: () => {
                const notas = leerNotas();
                const error = validar(notas);
                if (error) { window.Swal.showValidationMessage(error); return false; }
                return { notas, comentario: (document.getElementById('bs-coment').value || '').trim() || null, peonetas: peonetasElegidos() };
            },
            preDeny: () => {
                if (leerNotas().length) { window.Swal.showValidationMessage('Con notas de crédito, sus razones deciden: use «Guardar».'); return false; }
                return { notas: [], comentario: (document.getElementById('bs-coment').value || '').trim() || null, peonetas: peonetasElegidos() };
            }
        });
        if (eliminar) {
            const ok = await window.uiConfirm('¿Eliminar la marca del ' + window.formatFechaDDMMYYYY(fecha) + '?',
                { quien, items: [descanso ? 'El día vuelve a quedar como ' + (descanso === 'FERIADO' ? 'feriado' : 'libre') + ': no cuenta en la semana.' : 'El día queda por evaluar («?»): su semana no se paga hasta marcarlo.', 'Sus notas de crédito de ese día también se borran.', 'Las marcas de sus peonetas se corrigen en la fila de cada uno.'], confirmText: 'Eliminar marca', danger: true });
            if (!ok) return;
            try {
                const resp = await fetch('/api/asistencia/bono-semanal/no-cumple/', { method: 'POST', headers: authHead(),
                    body: JSON.stringify({ bono_id: r.bono_id, empleado_id: Number(empId), fecha, eliminar: true }) });
                const out = await resp.json().catch(() => ({}));
                if (!resp.ok) throw new Error(out.detail || 'No se pudo eliminar.');
                if (window.Avisos) window.Avisos.listo('Marca eliminada');
                if (typeof window.reloadSingleEmployeeRow === 'function') await window.reloadSingleEmployeeRow(empId);
            } catch (e) {
                if (window.Avisos) window.Avisos.error(e.message || 'No se pudo eliminar.'); else alert(e.message);
            }
            return;
        }
        if (res.isDismissed) return;
        const v = res.value || {};
        const notas = (v.notas || []).map(n => ({ numero: n.numero, razon_id: n.razon_id, monto: n.descuenta ? n.monto : null, desde_nexacol: !!n.desde_nexacol }));
        const cuerpo = { bono_id: r.bono_id, empleado_id: Number(empId), fecha, no_cumple: !!res.isConfirmed && !notas.length,
            comentario: v.comentario || null, notas, peonetas_ids: v.peonetas || [] };
        try {
            const resp = await fetch('/api/asistencia/bono-semanal/no-cumple/', { method: 'POST', headers: authHead(), body: JSON.stringify(cuerpo) });
            const out = await resp.json().catch(() => ({}));
            if (!resp.ok) throw new Error(out.detail || 'No se pudo guardar.');
            const n = (v.peonetas || []).length;
            if (window.Avisos) window.Avisos.listo((out.no_cumple ? 'Marcado «no cumple»' : 'Marcado «cumple»')
                + (n ? ' · también ' + (n === 1 ? 'su peoneta' : 'sus 2 peonetas') : ''));
            // Las filas a la vista se refrescan; si un peoneta está en otra pestaña, se vuelven a pedir los datos de la grilla
            const personas = out.personas || [Number(empId)];
            if (personas.some(pid => !document.getElementById('row-empleado-' + pid)) && typeof window.loadMarcacionesData === 'function') {
                await window.loadMarcacionesData();
            } else {
                for (const pid of personas) {
                    if (typeof window.reloadSingleEmployeeRow === 'function') await window.reloadSingleEmployeeRow(pid);
                }
            }
        } catch (e) {
            if (window.Avisos) window.Avisos.error(e.message || 'No se pudo guardar.'); else alert(e.message);
        }
    };
})();

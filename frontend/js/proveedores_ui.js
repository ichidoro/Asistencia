/**
 * Ingreso de proveedores — Portería
 * Registro de llegada y salida de proveedores (lista tomada del ERP vía Nexacol) con la vista del día;
 * el historial por día se abre solo con el botón «Historial».
 * Las cadenas se arman con «+» (el minificador del servidor junta las plantillas anidadas).
 */
const ProveedoresModule = (() => {
    'use strict';
    const API = '/api/porteria-proveedores';
    // Motivo → ícono. «Servicio o contratistas» reemplaza a «Servicio» (el servidor sigue aceptando el nombre antiguo).
    const MOTIVOS = [['Descarga', 'bi-box-arrow-in-down'], ['Retiro', 'bi-box-arrow-up'], ['Servicio o contratistas', 'bi-tools'], ['Reunión', 'bi-people'], ['Otro', 'bi-three-dots']];
    const DIAS = ['Domingo', 'Lunes', 'Martes', 'Miércoles', 'Jueves', 'Viernes', 'Sábado'];
    const MESES = ['enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio', 'julio', 'agosto', 'septiembre', 'octubre', 'noviembre', 'diciembre'];

    let _dia = null, _hist = null, _vista = 'hoy', _fecha = null;
    let _lista = [], _origen = 'nexacol', _pendiente = false;
    let _enviando = false, _error = null, _refresco = null;
    let _desde = '', _hasta = '', _errorHist = null;

    // ── utilidades ─────────────────────────────────────────────
    function _pad(n) { return (n < 10 ? '0' : '') + n; }
    function _iso(d) { return d.getFullYear() + '-' + _pad(d.getMonth() + 1) + '-' + _pad(d.getDate()); }
    function _hoy() { return _iso(new Date()); }
    function _fechaDe(x) { return new Date(x + 'T12:00:00'); }
    function _sumar(x, n) { const d = _fechaDe(x); d.setDate(d.getDate() + n); return _iso(d); }
    function _esc(t) { return window.Ayuda.esc(t); }
    function _hm(h) { return h ? String(h).slice(0, 5) : ''; }
    function _ico(c) { return '<i class="bi ' + c + '" aria-hidden="true"></i>'; }
    // Nombres de empresa: mayúscula inicial, con «de/del/la/y» en minúscula y las siglas legales como se escriben (SpA, S.A., Ltda.)
    function _titulo(t) {
        return String(t || '').toLowerCase().replace(/(^|[\s\-'.])([a-záéíóúñü])/g, function (m, a, b) { return a + b.toUpperCase(); })
            .replace(/(.)\s(De|Del|La|Las|Los|Y|E)(?=\s)/g, function (m, a, w) { return a + ' ' + w.toLowerCase(); })
            .replace(/\bSpa\b/g, 'SpA').replace(/\bEirl\b/g, 'EIRL').replace(/\bS\.a\./g, 'S.A.').replace(/\bSa\b/g, 'S.A.');
    }
    function _plano(t) { return String(t || '').normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase(); }
    function _rut(r) {
        const t = String(r || '').replace(/[^0-9kK]/g, '');
        if (t.length < 2) return String(r || '');
        return t.slice(0, -1).replace(/\B(?=(\d{3})+(?!\d))/g, '.') + '-' + t.slice(-1).toUpperCase();
    }
    // Igual que el servidor (_validar_rut): cuerpo de al menos 6 dígitos y dígito verificador por módulo 11
    function _rutValido(r) {
        const t = String(r || '').toUpperCase().replace(/[^0-9K]/g, '');
        if (t.length < 7) return false;
        const cuerpo = t.slice(0, -1), dv = t.slice(-1);
        if (!/^\d+$/.test(cuerpo)) return false;
        let suma = 0, mul = 2;
        for (let i = cuerpo.length - 1; i >= 0; i--) { suma += parseInt(cuerpo[i], 10) * mul; mul = mul < 7 ? mul + 1 : 2; }
        const c = 11 - (suma % 11);
        return dv === (c === 11 ? '0' : c === 10 ? 'K' : String(c));
    }
    // Patente chilena: 4 letras y 2 números (desde 2007, BB·BB·12), 2 letras y 4 números (anterior, BB·12·34) y motos de 3 letras y 2 números (BBB·12).
    // Cualquier otra (extranjera, remolque con otro formato) se guarda igual y se muestra sin los puntos.
    function _formatoPatente(p) {
        const t = String(p || '').toUpperCase().replace(/[^A-Z0-9]/g, '');
        if (/^[A-Z]{4}\d{2}$/.test(t)) return { chilena: true, partes: [t.slice(0, 2), t.slice(2, 4), t.slice(4)], texto: t };
        if (/^[A-Z]{2}\d{4}$/.test(t)) return { chilena: true, partes: [t.slice(0, 2), t.slice(2, 4), t.slice(4)], texto: t };
        if (/^[A-Z]{3}\d{2}$/.test(t)) return { chilena: true, partes: [t.slice(0, 3), t.slice(3)], texto: t };
        return { chilena: false, partes: [t], texto: t };
    }
    function _patente(p, tam) {
        const f = _formatoPatente(p);
        if (!f.texto) return '';
        return '<span class="pv-pat ' + (tam || '') + (f.chilena ? '' : ' ext') + '" role="img" aria-label="Patente ' + _esc(f.texto) + '"><span class="pv-pat-n">'
            + f.partes.map(_esc).join('<i>·</i>') + '</span>' + (f.chilena ? '<span class="pv-pat-c">CHILE</span>' : '') + '</span>';
    }
    function _dur(m) { m = Math.max(0, Math.round(m || 0)); return m >= 60 ? Math.floor(m / 60) + ' h ' + _pad(m % 60) + ' min' : m + ' min'; }
    function _largo(x) { const d = _fechaDe(x); return DIAS[d.getDay()] + ' ' + d.getDate() + ' de ' + MESES[d.getMonth()]; }
    function _aviso(m, t) { if (typeof showToast === 'function') showToast(m, t || 'success'); }
    function _token() { return localStorage.getItem('access_token'); }
    async function _leer(url) {
        const r = await fetch(url, { headers: { 'Authorization': 'Bearer ' + _token() } });
        const d = await r.json().catch(function () { return {}; });
        if (!r.ok) throw new Error(d.detail || ('Error ' + r.status));
        return d;
    }
    async function _enviar(url, cuerpo) {
        const r = await fetch(url, { method: 'POST', headers: { 'Authorization': 'Bearer ' + _token(), 'Content-Type': 'application/json' }, body: JSON.stringify(cuerpo) });
        const d = await r.json().catch(function () { return {}; });
        if (!r.ok) throw new Error(d.detail || 'No se pudo registrar.');
        return d;
    }
    function _conDeshacer(texto, permiso) {
        if (permiso && window.Avisos && Avisos.conDeshacer) Avisos.conDeshacer(texto, permiso, { alDeshacer: function () { _recargar(); } });
        else _aviso(texto);
    }

    // ── estructura fija (se arma una vez) ──────────────────────
    function _armar() {
        const c = document.getElementById('proveedores-container');
        if (!c || document.getElementById('pv-raiz')) return !!c;
        c.innerHTML = '<div class="pv" id="pv-raiz"><div id="pv-cab"></div><div id="pv-cuerpo"></div></div>';
        c.addEventListener('click', _clic);
        c.addEventListener('input', _entrada);
        return true;
    }

    async function initTab() {
        if (!_armar()) return;
        _vista = 'hoy'; _fecha = _hoy();
        _pintarTodo();
        await Promise.all([_cargarLista(), _cargarDia()]);
        if (_refresco) clearInterval(_refresco);
        _refresco = setInterval(function () {
            const pane = document.getElementById('tab-ingreso-proveedores');
            if (!pane || !pane.classList.contains('active') || document.visibilityState !== 'visible') return;
            if (_vista === 'hoy' && _fecha === _hoy() && !_enviando) _cargarDia();
        }, 60000);
    }

    async function _cargarLista() {
        try {
            const d = await _leer(API + '/lista/');
            _lista = d.proveedores || []; _origen = d.origen || 'nexacol'; _pendiente = !!d.pendiente;
        } catch (e) { _lista = []; _origen = 'sin_conexion'; _pendiente = false; }
        _pintarAviso();
    }
    async function _cargarDia() {
        try { _dia = await _leer(API + '/dia/?fecha=' + _fecha); _error = null; }
        catch (e) { _error = e.message || 'No se pudo leer el día.'; }
        _pintarCuerpo(); _pintarCab();
    }
    async function _cargarHist() {
        try { _hist = await _leer(API + '/historial/?desde=' + _desde + '&hasta=' + _hasta); _errorHist = null; }
        catch (e) { _hist = null; _errorHist = e.message || 'No se pudo leer el historial.'; }
        _pintarCuerpo();
    }
    function _recargar() { return _vista === 'hoy' ? _cargarDia() : _cargarHist(); }

    // ── pintado ────────────────────────────────────────────────
    function _pintarTodo() { _pintarCab(); _pintarCuerpo(); }

    // Banda de color con el título y las acciones (la pantalla ya no es una hoja blanca)
    function _pintarCab() {
        const c = document.getElementById('pv-cab');
        if (!c) return;
        const hist = _vista === 'hist', esHoy = _fecha === _hoy();
        let h = '<header class="pv-banda"><div class="pv-tit"><span class="pv-tit-i" aria-hidden="true">' + _ico(hist ? 'bi-clock-history' : 'bi-truck-front') + '</span><div><h2>' + (hist ? 'Historial de proveedores' : 'Ingreso de proveedores') + '</h2><p>'
            + (hist ? 'Llegadas y salidas por día. Elija el rango y vuelva a hoy cuando termine.' : 'Registre la llegada al entrar y la salida al irse. Abajo se ven los vehículos que están dentro y los de hoy.') + '</p></div></div>'
            + '<div class="pv-acc">';
        if (!hist && !esHoy) h += '<div class="ptB-dia" role="group" aria-label="Día"><button type="button" data-pv-dia="-1" aria-label="Día anterior"><i class="bi bi-chevron-left" aria-hidden="true"></i></button>'
            + '<span>' + DIAS[_fechaDe(_fecha).getDay()] + '</span><input type="date" id="pv-fecha" value="' + _fecha + '" max="' + _hoy() + '" aria-label="Elegir día">'
            + '<button type="button" data-pv-dia="1" aria-label="Día siguiente"><i class="bi bi-chevron-right" aria-hidden="true"></i></button></div>'
            + '<button type="button" class="pv-bt" data-pv-hoy>Hoy</button>';
        h += hist
            ? '<button type="button" class="pv-bt" data-pv-volver>' + _ico('bi-arrow-left') + 'Volver a hoy</button>'
            : '<button type="button" class="pv-bt" data-pv-historial>' + _ico('bi-clock-history') + 'Historial</button>';
        c.innerHTML = h + '</div></header>';
    }

    function _pintarCuerpo() {
        const c = document.getElementById('pv-cuerpo');
        if (!c) return;
        if (_vista === 'hist') { c.innerHTML = _htmlHistorial(); return; }
        const reg = document.getElementById('pv-reg');
        if (!reg) c.innerHTML = '<section class="pv-reg" id="pv-reg" aria-label="Registrar llegada">' + _htmlRegistro() + '</section><div id="pv-dia"></div>';
        document.getElementById('pv-dia').innerHTML = _htmlDia();
        if (!reg) _pintarAviso();
    }

    function _pintarAviso() {
        const a = document.getElementById('pv-aviso');
        if (!a) return;
        const t = _textoAviso();
        a.innerHTML = t ? _ico('bi-info-circle') + '<span>' + _esc(t) + '</span>' : ''; a.hidden = !t;
    }

    // ── proveedores recientes y búsqueda ──
    function _recientes() {
        const vistos = {}, out = [];
        ((_dia && _dia.llegadas) || []).forEach(function (g) {
            const k = g.proveedor_id || g.nombre;
            if (vistos[k]) return; vistos[k] = 1;
            out.push({ id: g.proveedor_id || '', nombre: g.nombre, rut: g.rut || '' });
        });
        return out.slice(0, 5);
    }
    function _filtrar(q) {
        const t = _plano(q).trim();
        if (!t) return { recientes: _recientes(), lista: [] };
        const partes = t.split(/\s+/), tr = t.replace(/[^0-9k]/g, '');
        const lista = _lista.filter(function (p) {
            const n = _plano(p.nombre), r = String(p.rut || '').replace(/[^0-9kK]/g, '').toLowerCase();
            return partes.every(function (x) { return n.indexOf(x) >= 0; }) || (tr.length >= 3 && r.indexOf(tr) >= 0);
        }).slice(0, 8);
        return { recientes: [], lista: lista };
    }
    // ── asistente de llegada: una pregunta por pantalla, letra grande, sin jerga ──
    const PASOS = ['proveedor', 'conductor', 'rut', 'patente', 'docs', 'motivo', 'obs', 'resumen'];
    const P_RESUMEN = PASOS.length - 1;
    let _w = null;

    function _htmlRegistro() {
        return '<div class="pw-inicio"><span class="pw-inicio-i" aria-hidden="true">' + _ico('bi-truck-front') + '</span>'
            + '<div class="pw-inicio-t"><h3>¿Llegó un proveedor?</h3><p>Pulse el botón verde. El sistema le preguntará los datos de a uno.</p></div>'
            + '<button type="button" class="pw-grande" data-pv-registrar>' + _ico('bi-box-arrow-in-right') + 'Registrar llegada</button></div>'
            + '<p class="pv-aviso" id="pv-aviso" role="status" hidden></p>';
    }
    function _textoAviso() {
        if (_origen === 'sin_conexion') return 'No se pudo leer la lista de proveedores del ERP. Escriba el nombre y registre igual: queda guardado tal como lo escriba.';
        if (_origen === 'copia') return 'El ERP no respondió: se usa la última lista que se pudo leer.';
        if (_pendiente) return 'La lista de proveedores del ERP aún se está preparando. Mientras tanto, escriba el nombre del proveedor.';
        return '';
    }
    function _wHayDatos() { return !!(_w && (_w.sel || _w.chofer || _w.rut || _w.sinRut || _w.patente || _w.docs.length || _w.obs)); }

    function _abrirAsistente() {
        _w = { paso: 0, sel: null, chofer: '', rut: '', sinRut: false, patente: '', docs: [], tipoDoc: 'Guía', motivo: 'Descarga', obs: '', error: '', volver: false, q: '', activa: -1, opciones: [] };
        const viejo = document.getElementById('pw'); if (viejo) viejo.remove();
        const o = document.createElement('div');
        o.id = 'pw'; o.className = 'pw'; o.setAttribute('role', 'dialog'); o.setAttribute('aria-modal', 'true'); o.setAttribute('aria-labelledby', 'pw-tit');
        o.addEventListener('click', _wClic); o.addEventListener('input', _wEntrada); o.addEventListener('keydown', _wTeclas);
        document.body.appendChild(o); document.body.classList.add('pw-abierto');
        _wPintar();
    }
    function _wCerrar(pregunta) {
        if (pregunta && _wHayDatos() && !window.confirm('¿Cancelar el registro?\nSe perderán los datos que ya escribió.')) return;
        const o = document.getElementById('pw'); if (o) o.remove();
        document.body.classList.remove('pw-abierto'); _w = null;
    }

    function _wFila(titulo, valor, paso) {
        return '<li><span class="pw-r-t">' + titulo + '</span><b class="pw-r-v' + (valor ? '' : ' vacio') + '">' + (valor || 'No indicado') + '</b>'
            + '<button type="button" class="pw-cambiar" data-pw-ir="' + paso + '" aria-label="Cambiar ' + titulo + '">' + _ico('bi-pencil-fill') + 'Cambiar</button></li>';
    }
    function _wCuerpo(p) {
        const w = _w;
        if (p === 'proveedor') {
            const av = _textoAviso();
            return (av ? '<p class="pv-aviso pw-aviso">' + _ico('bi-info-circle') + '<span>' + _esc(av) + '</span></p>' : '')
                + (w.sel
                    ? '<div class="pw-sel"><span class="pw-sel-i" aria-hidden="true">' + _ico('bi-building-check') + '</span><div><b>' + _esc(w.sel.nombre) + '</b><span>' + (w.sel.rut ? 'RUT ' + _esc(_rut(w.sel.rut)) : (w.sel.id ? 'Sin RUT en el ERP' : 'Escrito a mano')) + '</span></div>'
                        + '<button type="button" class="pw-sec" data-pw-cambiarprov>Elegir otro</button></div>'
                    : '<div class="pw-buscar">' + _ico('bi-search') + '<input class="pw-in" id="pw-in" role="combobox" aria-expanded="true" aria-controls="pw-lista" autocomplete="off" placeholder="Escriba el nombre o el RUT" value="' + _esc(w.q) + '"></div><ul class="pw-lista" id="pw-lista" role="listbox"></ul>');
        }
        if (p === 'conductor') return '<input class="pw-in" id="pw-in" autocomplete="off" maxlength="80" placeholder="Nombre y apellido" value="' + _esc(w.chofer) + '">';
        if (p === 'rut') return '<input class="pw-in" id="pw-in" autocomplete="off" inputmode="text" maxlength="12" placeholder="12.345.678-9" value="' + _esc(w.rut) + '"' + (w.sinRut ? ' disabled' : '') + '>'
            + '<p class="pw-est" id="pw-est"></p>'
            + '<button type="button" class="pw-opc' + (w.sinRut ? ' on' : '') + '" data-pw-sinrut aria-pressed="' + w.sinRut + '"><span class="pw-caja-ck" aria-hidden="true">' + (w.sinRut ? _ico('bi-check-lg') : '') + '</span>El conductor es extranjero o no tiene RUT</button>';
        if (p === 'patente') return '<input class="pw-in pw-pat-in" id="pw-in" autocomplete="off" autocapitalize="characters" maxlength="8" placeholder="BBBB12" value="' + _esc(w.patente) + '">'
            + '<div class="pw-pat-prev" id="pw-pat-prev"></div><p class="pw-est" id="pw-est"></p>';
        if (p === 'docs') return '<div class="pw-tipos" role="group" aria-label="Tipo de documento">' + ['Guía', 'Factura'].map(function (t) {
            return '<button type="button" data-pw-tipodoc="' + t + '" class="' + (t === w.tipoDoc ? 'on' : '') + '" aria-pressed="' + (t === w.tipoDoc) + '">' + _ico(t === 'Guía' ? 'bi-truck' : 'bi-receipt') + '<span>' + (t === 'Guía' ? 'Guía de despacho' : 'Factura') + '</span></button>'; }).join('') + '</div>'
            + '<div class="pw-doc-fila"><input class="pw-in" id="pw-in" autocomplete="off" inputmode="numeric" maxlength="30" placeholder="Número de la ' + (w.tipoDoc === 'Guía' ? 'guía' : 'factura') + '"><button type="button" class="pw-sec pw-mas" data-pw-agregardoc>' + _ico('bi-plus-lg') + 'Agregar</button></div>'
            + '<ul class="pw-docs" id="pw-docs">' + _wDocs() + '</ul>';
        if (p === 'motivo') return '<div class="pw-motivos" role="group" aria-labelledby="pw-tit">' + MOTIVOS.map(function (m) {
            return '<button type="button" data-pw-motivo="' + _esc(m[0]) + '" class="' + (m[0] === w.motivo ? 'on' : '') + '" aria-pressed="' + (m[0] === w.motivo) + '">' + _ico(m[1]) + '<span>' + _esc(m[0]) + '</span></button>'; }).join('') + '</div>';
        if (p === 'obs') return '<input class="pw-in" id="pw-in" autocomplete="off" maxlength="300" placeholder="Escriba aquí si necesita anotar algo" value="' + _esc(w.obs) + '">';
        return '<ul class="pw-resumen">' + _wFila('Proveedor', w.sel ? _esc(w.sel.nombre) : '', 0) + _wFila('Conductor', _esc(w.chofer), 1)
            + _wFila('RUT del conductor', w.sinRut ? 'Sin RUT (extranjero)' : _esc(_rut(w.rut)), 2) + _wFila('Patente', w.patente ? _patente(w.patente, 'sm') : '', 3)
            + _wFila('Guía o factura', w.docs.map(_esc).join(' · '), 4) + _wFila('Motivo', _esc(w.motivo), 5) + _wFila('Observaciones', _esc(w.obs), 6) + '</ul>';
    }
    const _TEXTOS = {
        proveedor: ['bi-building', '¿De qué empresa viene?', 'Escriba el nombre de la empresa o su RUT y elíjala de la lista.'],
        conductor: ['bi-person-badge', '¿Cómo se llama el conductor?', 'Nombre y apellido, tal como aparece en su cédula.'],
        rut: ['bi-person-vcard', '¿Cuál es el RUT del conductor?', 'Escriba los números; el sistema pone los puntos y el guion.'],
        patente: ['bi-truck-front', '¿Cuál es la patente del vehículo?', 'Está en la placa. Ejemplo: BCDF12. Si no la sabe, pulse «Omitir».'],
        docs: ['bi-file-earmark-text', '¿Trae guía de despacho o factura?', 'Elija si es guía o factura, escriba el número y pulse «Agregar». Si trae más, cambie el tipo y agregue otra. Si no trae, pulse «Omitir».'],
        motivo: ['bi-signpost-2', '¿A qué viene?', 'Elija una opción tocándola.'],
        obs: ['bi-chat-left-text', '¿Quiere anotar algo más?', 'Es opcional. Si no, pulse «Omitir».'],
        resumen: ['bi-clipboard-check', 'Revise los datos', 'Si todo está bien, pulse el botón verde. Para corregir algo, pulse «Cambiar».']
    };
    function _wDocs() {
        return _w.docs.map(function (d, i) { return '<li><span>' + _esc(d) + '</span><button type="button" data-pw-quitardoc="' + i + '" aria-label="Quitar ' + _esc(d) + '">' + _ico('bi-x-lg') + 'Quitar</button></li>'; }).join('');
    }
    function _wPintar() {
        const o = document.getElementById('pw'); if (!o || !_w) return;
        const p = PASOS[_w.paso], t = _TEXTOS[p], total = P_RESUMEN, esRes = p === 'resumen';
        const opcional = p === 'patente' || p === 'docs' || p === 'obs';
        const vacio = (p === 'patente' && !_w.patente) || (p === 'docs' && !_w.docs.length) || (p === 'obs' && !_w.obs);
        const sig = esRes ? '<button type="button" class="pw-ok" data-pw-confirmar>' + _ico('bi-check-lg') + 'Confirmar llegada</button>'
            : '<button type="button" class="pw-sig" data-pw-sig>' + (opcional && vacio ? 'Omitir' : (_w.volver ? 'Listo' : 'Siguiente')) + _ico('bi-arrow-right') + '</button>';
        o.innerHTML = '<div class="pw-caja"><header class="pw-cab"><span class="pw-pasos">' + (esRes ? 'Último paso' : 'Paso ' + (_w.paso + 1) + ' de ' + total) + '</span>'
            + '<button type="button" class="pw-x" data-pw-cerrar>' + _ico('bi-x-lg') + 'Cancelar</button></header>'
            + '<div class="pw-prog" aria-hidden="true"><i style="width:' + Math.round(((_w.paso + 1) / PASOS.length) * 100) + '%"></i></div>'
            + '<div class="pw-cuerpo"><span class="pw-ico" aria-hidden="true">' + _ico(t[0]) + '</span><h2 id="pw-tit">' + t[1] + '</h2><p class="pw-ayuda">' + t[2] + '</p>' + _wCuerpo(p)
            + '<p class="pw-error" id="pw-err" role="alert"' + (_w.error ? '' : ' hidden') + '>' + _ico('bi-exclamation-triangle-fill') + '<span>' + _esc(_w.error) + '</span></p></div>'
            + '<footer class="pw-pie">' + (_w.paso > 0 && !_w.volver && !esRes ? '<button type="button" class="pw-atras" data-pw-atras>' + _ico('bi-arrow-left') + 'Atrás</button>' : (esRes ? '<button type="button" class="pw-atras" data-pw-atras>' + _ico('bi-arrow-left') + 'Atrás</button>' : '<span></span>')) + sig + '</footer></div>';
        if (p === 'proveedor' && !_w.sel) _wLista();
        if (p === 'rut') _wEstadoRut(false);
        if (p === 'patente') _wEstadoPatente();
        const f = o.querySelector('#pw-in:not([disabled])') || o.querySelector('.pw-motivos .on') || o.querySelector('.pw-ok');
        if (f) f.focus({ preventScroll: true });
        o.scrollTop = 0;
    }

    // Guarda lo que hay en el campo del paso actual
    function _wGuardar() {
        const i = document.getElementById('pw-in'); if (!i || !_w) return;
        const p = PASOS[_w.paso], v = i.value.trim();
        if (p === 'conductor') _w.chofer = v.replace(/\s+/g, ' ');
        else if (p === 'rut' && !_w.sinRut) _w.rut = v;
        else if (p === 'patente') _w.patente = v.toUpperCase().replace(/[^A-Z0-9]/g, '');
        else if (p === 'obs') _w.obs = v;
        else if (p === 'proveedor') _w.q = i.value;
    }
    function _wEstadoRut(error) {
        const i = document.getElementById('pw-in'), e = document.getElementById('pw-est'); if (!i || !e) return true;
        if (_w.sinRut) { e.className = 'pw-est'; e.textContent = 'Se registrará sin RUT.'; return true; }
        const v = i.value.trim(), ok = _rutValido(v);
        e.className = 'pw-est ' + (ok ? 'bien' : (error ? 'mal' : ''));
        e.innerHTML = ok ? _ico('bi-check-circle-fill') + 'RUT correcto' : (error ? _ico('bi-exclamation-circle-fill') + (v ? 'El RUT no es válido. Revise los números y el último dígito.' : 'Falta el RUT del conductor.') : '');
        return ok;
    }
    function _wEstadoPatente() {
        const i = document.getElementById('pw-in'), pv = document.getElementById('pw-pat-prev'), e = document.getElementById('pw-est'); if (!i || !pv || !e) return;
        const f = _formatoPatente(i.value);
        pv.innerHTML = f.texto ? _patente(f.texto, '') : '';
        e.className = 'pw-est' + (f.texto && !f.chilena ? ' aviso' : '');
        e.textContent = !f.texto ? '' : (f.chilena ? 'Patente chilena' : 'No parece una patente chilena. Se guarda igual, tal como la escribió.');
    }
    function _wLista() {
        const ul = document.getElementById('pw-lista'); if (!ul || !_w) return;
        const q = (document.getElementById('pw-in') || { value: _w.q }).value, f = _filtrar(q);
        _w.opciones = [];
        let h = '';
        const item = function (p) { _w.opciones.push(p); const i = _w.opciones.length - 1; return '<li class="pw-opt" role="option" id="pw-o' + i + '" data-pw-op="' + i + '"><span class="pw-opt-i" aria-hidden="true">' + _ico('bi-building') + '</span><span class="pw-opt-t"><b>' + _esc(_titulo(p.nombre)) + '</b><small>' + (p.rut ? 'RUT ' + _esc(_rut(p.rut)) : 'Sin RUT en el ERP') + '</small></span></li>'; };
        if (f.recientes.length) { h += '<li class="pw-grupo" role="presentation">' + _ico('bi-clock-history') + 'Llegaron hoy</li>'; f.recientes.forEach(function (p) { h += item(p); }); }
        f.lista.forEach(function (p) { h += item(p); });
        const libre = q.trim();
        if (libre.length >= 2) { _w.opciones.push({ id: '', nombre: libre.replace(/\s+/g, ' '), rut: '', libre: true }); h += '<li class="pw-opt pw-nuevo" role="option" id="pw-o' + (_w.opciones.length - 1) + '" data-pw-op="' + (_w.opciones.length - 1) + '"><span class="pw-opt-i" aria-hidden="true">' + _ico('bi-plus-lg') + '</span><span class="pw-opt-t"><b>Usar «' + _esc(libre) + '»</b><small>Si no está en la lista, use lo que escribió</small></span></li>'; }
        if (!h) h = '<li class="pw-vacio" role="presentation">' + (_lista.length ? 'Escriba el nombre para buscar entre ' + _lista.length + ' proveedores.' : 'Escriba el nombre del proveedor.') + '</li>';
        ul.innerHTML = h; _w.activa = f.lista.length ? _w.opciones.indexOf(f.lista[0]) : -1; _wMarcar();
    }
    function _wMarcar() {
        const ul = document.getElementById('pw-lista'); if (!ul) return;
        ul.querySelectorAll('.pw-opt').forEach(function (li) { const on = parseInt(li.dataset.pwOp, 10) === _w.activa; li.classList.toggle('on', on); li.setAttribute('aria-selected', on ? 'true' : 'false'); if (on) li.scrollIntoView({ block: 'nearest' }); });
    }
    function _wElegir(i) {
        const p = _w.opciones[i]; if (!p) return;
        _w.sel = { id: p.id || '', nombre: p.libre ? p.nombre : _titulo(p.nombre), rut: p.rut || '' }; _w.error = '';
        _wAvanzar();
    }

    function _wFalla(t) { _w.error = t; const e = document.getElementById('pw-err'); if (e) { e.innerHTML = _ico('bi-exclamation-triangle-fill') + '<span>' + _esc(t) + '</span>'; e.hidden = false; } }
    function _wAvanzar() { _w.error = ''; if (_w.volver) { _w.volver = false; _w.paso = P_RESUMEN; } else _w.paso = Math.min(P_RESUMEN, _w.paso + 1); _wPintar(); }
    function _wSiguiente() {
        _wGuardar();
        const p = PASOS[_w.paso];
        if (p === 'proveedor' && !_w.sel) {
            if (_w.activa >= 0 && _w.opciones[_w.activa]) return _wElegir(_w.activa);
            if (_w.q.trim().length >= 2) { _w.opciones.length || _wLista(); const l = _w.opciones[_w.opciones.length - 1]; if (l && l.libre) return _wElegir(_w.opciones.length - 1); }
            return _wFalla('Elija la empresa de la lista, o escriba su nombre.');
        }
        if (p === 'conductor' && _w.chofer.length < 3) return _wFalla('Escriba el nombre y apellido del conductor.');
        if (p === 'rut' && !_w.sinRut && !_wEstadoRut(true)) return _wFalla(_w.rut ? 'El RUT no es válido. Revise los números.' : 'Escriba el RUT del conductor, o marque que no tiene.');
        if (p === 'docs') { const i = document.getElementById('pw-in'); if (i && i.value.trim()) _wAgregarDoc(); }
        _wAvanzar();
    }
    function _wAgregarDoc() {
        const i = document.getElementById('pw-in'); if (!i) return;
        const n = i.value.trim().slice(0, 30), t = n ? _w.tipoDoc + ' ' + n : '';
        if (t && _w.docs.length < 20 && !_w.docs.some(function (d) { return d.toUpperCase() === t.toUpperCase(); })) _w.docs.push(t);
        i.value = ''; _w.error = '';
        const l = document.getElementById('pw-docs'); if (l) l.innerHTML = _wDocs();
        const s = document.querySelector('[data-pw-sig]'); if (s) s.innerHTML = 'Siguiente' + _ico('bi-arrow-right');
        i.focus();
    }
    async function _wConfirmar() {
        if (_enviando || !_w) return;
        const w = _w;
        _enviando = true;
        const b = document.querySelector('[data-pw-confirmar]');
        if (b) { b.disabled = true; b.innerHTML = '<span class="spinner-border spinner-border-sm" aria-hidden="true"></span>Registrando…'; }
        try {
            const d = await _enviar(API + '/llegada/', {
                proveedor_id: w.sel.id, nombre: w.sel.nombre, rut: w.sel.rut, chofer_nombre: w.chofer, chofer_rut: w.sinRut ? '' : w.rut, chofer_sin_rut: w.sinRut,
                patente: w.patente, documento: w.docs, motivo: w.motivo, observaciones: w.obs
            });
            _wCerrar(false);
            _conDeshacer('Llegada de ' + w.sel.nombre + ' registrada a las ' + _hm(d.hora) + '.', d.deshacer);
            _fecha = _hoy(); await _cargarDia();
        } catch (e) {
            _wFalla(e.message);
            if (b) { b.disabled = false; b.innerHTML = _ico('bi-check-lg') + 'Confirmar llegada'; }
        } finally { _enviando = false; }
    }

    function _wClic(ev) {
        const t = ev.target.closest ? ev.target.closest('[data-pw-op],[data-pw-sig],[data-pw-atras],[data-pw-cerrar],[data-pw-confirmar],[data-pw-ir],[data-pw-motivo],[data-pw-sinrut],[data-pw-agregardoc],[data-pw-tipodoc],[data-pw-quitardoc],[data-pw-cambiarprov]') : null;
        if (!t || !_w) return;
        const d = t.dataset;
        if (d.pwOp !== undefined) _wElegir(parseInt(d.pwOp, 10));
        else if (d.pwSig !== undefined) _wSiguiente();
        else if (d.pwAtras !== undefined) { _wGuardar(); _w.error = ''; _w.paso = Math.max(0, _w.paso - 1); _wPintar(); }
        else if (d.pwCerrar !== undefined) _wCerrar(true);
        else if (d.pwConfirmar !== undefined) _wConfirmar();
        else if (d.pwIr !== undefined) { _w.paso = parseInt(d.pwIr, 10); _w.volver = true; _w.error = ''; _wPintar(); }
        else if (d.pwMotivo) { _w.motivo = d.pwMotivo; t.parentNode.querySelectorAll('button').forEach(function (b) { const on = b === t; b.classList.toggle('on', on); b.setAttribute('aria-pressed', on); }); }
        else if (d.pwSinrut !== undefined) { _wGuardar(); _w.sinRut = !_w.sinRut; if (_w.sinRut) _w.rut = ''; _w.error = ''; _wPintar(); }
        else if (d.pwTipodoc) {
            _w.tipoDoc = d.pwTipodoc;
            t.parentNode.querySelectorAll('button').forEach(function (b) { const on = b === t; b.classList.toggle('on', on); b.setAttribute('aria-pressed', on); });
            const i = document.getElementById('pw-in'); if (i) { i.placeholder = 'Número de la ' + (d.pwTipodoc === 'Guía' ? 'guía' : 'factura'); i.focus(); }
        }
        else if (d.pwAgregardoc !== undefined) _wAgregarDoc();
        else if (d.pwQuitardoc !== undefined) { _w.docs.splice(parseInt(d.pwQuitardoc, 10), 1); const l = document.getElementById('pw-docs'); if (l) l.innerHTML = _wDocs(); }
        else if (d.pwCambiarprov !== undefined) { _w.sel = null; _w.q = ''; _wPintar(); }
    }
    function _wEntrada(ev) {
        const t = ev.target; if (t.id !== 'pw-in' || !_w) return;
        const p = PASOS[_w.paso];
        if (_w.error) { _w.error = ''; const e = document.getElementById('pw-err'); if (e) e.hidden = true; }
        if (p === 'proveedor') { _w.q = t.value; _wLista(); }
        else if (p === 'rut') { const s = t.value.replace(/[^0-9kK]/g, ''); t.value = s.length > 1 ? _rut(s) : s; _wEstadoRut(false); }
        else if (p === 'patente') { t.value = t.value.toUpperCase().replace(/[^A-Z0-9]/g, ''); _w.patente = t.value; _wEstadoPatente(); const s = document.querySelector('[data-pw-sig]'); if (s) s.innerHTML = (t.value ? 'Siguiente' : 'Omitir') + _ico('bi-arrow-right'); }
        else if (p === 'obs') { _w.obs = t.value.trim(); const s = document.querySelector('[data-pw-sig]'); if (s) s.innerHTML = (t.value.trim() ? 'Siguiente' : 'Omitir') + _ico('bi-arrow-right'); }
    }
    function _wTeclas(ev) {
        if (!_w) return;
        if (ev.key === 'Escape') { ev.preventDefault(); _wCerrar(true); return; }
        const p = PASOS[_w.paso];
        if (p === 'proveedor' && !_w.sel && (ev.key === 'ArrowDown' || ev.key === 'ArrowUp') && _w.opciones.length) {
            ev.preventDefault(); _w.activa = (_w.activa + (ev.key === 'ArrowDown' ? 1 : -1) + _w.opciones.length) % _w.opciones.length; _wMarcar(); return;
        }
        if (ev.key === 'Enter' && ev.target && ev.target.id === 'pw-in') {
            ev.preventDefault();
            if (p === 'docs' && ev.target.value.trim()) _wAgregarDoc(); else _wSiguiente();
        }
    }

    // ── el día: dentro de planta y salidas ─────────────────────
    function _htmlDia() {
        if (_error && !_dia) return '<div class="fcB"><p class="fcB-vacio">' + _esc(_error) + ' <button type="button" class="fcB-btn" data-pv-recargar>Reintentar</button></p></div>';
        if (!_dia) return '<div class="fcB"><p class="fcB-vacio">Cargando…</p></div>';
        const ll = _dia.llegadas || [], esHoy = _dia.fecha === _dia.hoy;
        const dentro = ll.filter(function (g) { return g.estado === 'en_planta'; }), fuera = ll.filter(function (g) { return g.estado !== 'en_planta'; });
        let h = '<div class="pv-res">'
            + '<div class="dentro">' + _ico('bi-truck-front') + '<b>' + dentro.length + '</b><span>' + (dentro.length === 1 ? 'vehículo dentro' : 'vehículos dentro') + '</span></div>'
            + '<div class="salio">' + _ico('bi-box-arrow-right') + '<b>' + fuera.length + '</b><span>' + (fuera.length === 1 ? 'salió' : 'salieron') + '</span></div>'
            + '<div class="total">' + _ico('bi-clipboard2-check') + '<b>' + ll.length + '</b><span>' + (esHoy ? 'llegadas hoy' : 'llegadas ese día') + '</span></div></div>';
        h += '<h3 class="pv-sec">' + _ico('bi-box-seam') + (esHoy ? 'Dentro de la planta' : 'Sin salida registrada') + '</h3>';
        h += dentro.length ? '<div class="pv-lista">' + dentro.map(function (g) { return _tarjeta(g, esHoy); }).join('') + '</div>'
            : '<p class="pv-vacio-g">' + _ico('bi-check2-circle') + (esHoy ? 'No hay proveedores dentro de la planta.' : 'Todos tienen su salida registrada.') + '</p>';
        if (fuera.length) h += '<h3 class="pv-sec">' + _ico('bi-box-arrow-right') + (esHoy ? 'Ya salieron hoy' : 'Salieron') + '</h3><div class="pv-lista pv-compacta">' + fuera.map(function (g) { return _tarjeta(g, false); }).join('') + '</div>';
        return h;
    }

    function _meta(icono, texto) { return texto ? '<li>' + _ico(icono) + '<span>' + _esc(texto) + '</span></li>' : ''; }

    function _tarjeta(g, puedeSalir) {
        const dentro = g.estado === 'en_planta';
        const docs = g.documento ? (/(Guía|Factura) /.test(g.documento) ? '' : (g.documento.indexOf(',') >= 0 ? 'Guías o facturas ' : 'Guía o factura ')) + g.documento : '';
        const hora = dentro ? 'Llegó ' + _hm(g.hora_llegada) + (g.de_otro_dia ? ' · ' + _fechaDe(g.fecha).getDate() + '/' + (_fechaDe(g.fecha).getMonth() + 1) : '')
            : _hm(g.hora_llegada) + ' → ' + _hm(g.hora_salida) + (g.minutos != null ? ' · ' + _dur(g.minutos) : '');
        return '<article class="pv-card ' + (dentro ? 'dentro' : '') + '"><div class="pv-card-p">' + (g.patente ? _patente(g.patente) : '<span class="pv-sinpat">Sin patente</span>') + '</div>'
            + '<div class="pv-card-i"><div class="pv-card-n"><b>' + _esc(_titulo(g.nombre)) + '</b><span class="pv-est ' + (dentro ? 'si' : '') + '">' + (dentro ? 'Dentro' : 'Salió') + '</span></div>'
            + '<ul class="pv-meta">' + _meta('bi-person-badge', [g.chofer_nombre ? _titulo(g.chofer_nombre) : '', g.chofer_rut ? 'RUT ' + _rut(g.chofer_rut) : ''].filter(Boolean).join(' · '))
            + _meta('bi-file-earmark-text', docs) + _meta('bi-signpost-2', g.motivo) + _meta('bi-chat-left-text', g.observaciones) + '</ul>'
            + '<small class="pv-hora">' + _ico('bi-clock') + _esc(hora) + (g.registrado_por ? ' · Registró ' + _esc(_titulo(g.registrado_por)) : '') + '</small></div>'
            + (dentro && (puedeSalir || g.de_otro_dia) ? '<button type="button" class="fcB-btn pv-sal" data-pv-salida="' + _esc(g.grupo) + '">' + _ico('bi-box-arrow-right') + 'Registrar salida</button>' : '')
            + '</article>';
    }

    // ── historial ──────────────────────────────────────────────
    function _htmlHistorial() {
        let h = '<section class="pv-filtro" aria-label="Rango del historial"><div class="pv-campo">' + _etq('bi-calendar-event', 'Desde', 'pv-desde') + '<input type="date" class="fcB-inp" id="pv-desde" value="' + _desde + '" max="' + _hoy() + '"></div>'
            + '<div class="pv-campo">' + _etq('bi-calendar-event', 'Hasta', 'pv-hasta') + '<input type="date" class="fcB-inp" id="pv-hasta" value="' + _hasta + '" max="' + _hoy() + '"></div>'
            + '<div class="fcB-seg" role="group" aria-label="Rangos rápidos"><button type="button" data-pv-rango="7">7 días</button><button type="button" data-pv-rango="30">30 días</button><button type="button" data-pv-rango="mes">Este mes</button></div></section>';
        if (_errorHist) return h + '<div class="fcB"><p class="fcB-vacio">' + _esc(_errorHist) + '</p></div>';
        if (!_hist) return h + '<div class="fcB"><p class="fcB-vacio">Cargando…</p></div>';
        if (!_hist.total) return h + '<p class="pv-vacio-g">' + _ico('bi-inbox') + 'No hay llegadas entre el ' + _esc(_largo(_hist.desde)) + ' y el ' + _esc(_largo(_hist.hasta)) + '.</p>';
        h += '<p class="pv-total">' + _hist.total + (_hist.total === 1 ? ' llegada' : ' llegadas') + ' en ' + _hist.dias.length + (_hist.dias.length === 1 ? ' día' : ' días') + '</p>';
        _hist.dias.forEach(function (d) {
            h += '<section class="pv-dia"><h3>' + _ico('bi-calendar3') + '<span>' + _esc(_largo(d.fecha)) + '</span><small>' + d.total + (d.total === 1 ? ' llegada' : ' llegadas') + '</small></h3><div class="pv-lista pv-compacta">'
                + d.llegadas.map(function (g) { return _tarjeta(g, false); }).join('') + '</div></section>';
        });
        return h;
    }

    // ── acciones ───────────────────────────────────────────────
    async function _salida(grupo, boton) {
        if (_enviando) return;
        _enviando = true;
        if (boton) { boton.disabled = true; boton.innerHTML = '<span class="spinner-border spinner-border-sm" aria-hidden="true"></span>Registrando…'; }
        try {
            const d = await _enviar(API + '/salida/', { grupo: grupo });
            _conDeshacer('Salida registrada a las ' + _hm(d.hora) + '.', d.deshacer);
            await _cargarDia();
        } catch (e) {
            _aviso(e.message, 'error');
            await _cargarDia();
        } finally { _enviando = false; }
    }

    function _abrirHistorial() {
        _vista = 'hist'; _hasta = _hoy(); _desde = _sumar(_hasta, -6); _hist = null; _errorHist = null;
        _pintarTodo(); _cargarHist();
    }
    function _volver() { _vista = 'hoy'; _fecha = _hoy(); _dia = null; _pintarTodo(); _cargarDia(); }
    function _rango(k) {
        _hasta = _hoy();
        _desde = k === 'mes' ? _hasta.slice(0, 8) + '01' : _sumar(_hasta, -(parseInt(k, 10) - 1));
        _pintarCuerpo(); _cargarHist();
    }

    // ── eventos ────────────────────────────────────────────────
    function _clic(ev) {
        const t = ev.target.closest ? ev.target.closest('[data-pv-registrar],[data-pv-salida],[data-pv-historial],[data-pv-volver],[data-pv-dia],[data-pv-hoy],[data-pv-rango],[data-pv-recargar]') : null;
        if (!t) return;
        const d = t.dataset;
        if (d.pvRegistrar !== undefined) _abrirAsistente();
        else if (d.pvSalida) _salida(d.pvSalida, t);
        else if (d.pvHistorial !== undefined) _abrirHistorial();
        else if (d.pvVolver !== undefined || d.pvHoy !== undefined) _volver();
        else if (d.pvDia) { const n = _sumar(_fecha, parseInt(d.pvDia, 10)); if (n <= _hoy()) { _fecha = n; _dia = null; _pintarCab(); _pintarCuerpo(); _cargarDia(); } }
        else if (d.pvRango) _rango(d.pvRango);
        else if (d.pvRecargar !== undefined) _cargarDia();
    }
    function _entrada(ev) {
        const t = ev.target;
        if (t.id === 'pv-fecha' && t.value && t.value <= _hoy()) { _fecha = t.value; _dia = null; _pintarCab(); _pintarCuerpo(); _cargarDia(); }
        else if ((t.id === 'pv-desde' || t.id === 'pv-hasta') && document.getElementById('pv-desde').value && document.getElementById('pv-hasta').value) {
            _desde = document.getElementById('pv-desde').value; _hasta = document.getElementById('pv-hasta').value;
            if (_desde <= _hasta) _cargarHist(); else { _errorHist = 'La fecha «desde» es posterior a «hasta».'; _pintarCuerpo(); }
        }
    }

    return { initTab: initTab, resumen: function () { return _dia; }, _rutValido: _rutValido, _formatoPatente: _formatoPatente };
})();
window.ProveedoresModule = ProveedoresModule;

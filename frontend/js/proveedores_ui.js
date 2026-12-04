/**
 * Ingreso de proveedores — Portería
 * Registro de llegada y salida de proveedores (lista tomada del ERP vía Nexacol) con la vista del día;
 * el historial por día se abre solo con el botón «Historial».
 * Las cadenas se arman con «+» (el minificador del servidor junta las plantillas anidadas).
 */
const ProveedoresModule = (() => {
    'use strict';
    const API = '/api/porteria-proveedores';
    const MOTIVOS = ['Descarga', 'Retiro', 'Servicio', 'Reunión', 'Otro'];
    const DIAS = ['Domingo', 'Lunes', 'Martes', 'Miércoles', 'Jueves', 'Viernes', 'Sábado'];
    const MESES = ['enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio', 'julio', 'agosto', 'septiembre', 'octubre', 'noviembre', 'diciembre'];

    let _dia = null, _hist = null, _vista = 'hoy', _fecha = null;
    let _lista = [], _origen = 'nexacol', _pendiente = false;
    let _docs = [], _repintando = false, _sel = null, _motivo = 'Descarga', _opciones = [], _activa = -1, _enviando = false, _error = null, _refresco = null;
    let _desde = '', _hasta = '', _errorHist = null;

    // ── utilidades ─────────────────────────────────────────────
    function _pad(n) { return (n < 10 ? '0' : '') + n; }
    function _iso(d) { return d.getFullYear() + '-' + _pad(d.getMonth() + 1) + '-' + _pad(d.getDate()); }
    function _hoy() { return _iso(new Date()); }
    function _fechaDe(x) { return new Date(x + 'T12:00:00'); }
    function _sumar(x, n) { const d = _fechaDe(x); d.setDate(d.getDate() + n); return _iso(d); }
    function _esc(t) { return window.Ayuda.esc(t); }
    function _hm(h) { return h ? String(h).slice(0, 5) : ''; }
    // Nombres de empresa: mayúscula inicial, con «de/del/la/y» en minúscula y las siglas legales como se escriben (SpA, S.A., Ltda.)
    function _titulo(t) {
        return String(t || '').toLowerCase().replace(/(^|[\s\-'.])([a-záéíóúñü])/g, function (m, a, b) { return a + b.toUpperCase(); })
            .replace(/(.)\s(De|Del|La|Las|Los|Y|E)(?=\s)/g, function (m, a, w) { return a + ' ' + w.toLowerCase(); })
            .replace(/Spa/g, 'SpA').replace(/Eirl/g, 'EIRL').replace(/S\.a\./g, 'S.A.').replace(/Sa/g, 'S.A.');
    }
    function _plano(t) { return String(t || '').normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase(); }
    function _rut(r) {
        const t = String(r || '').replace(/[^0-9kK]/g, '');
        if (t.length < 2) return String(r || '');
        return t.slice(0, -1).replace(/\B(?=(\d{3})+(?!\d))/g, '.') + '-' + t.slice(-1).toUpperCase();
    }
    function _patente(p) { const t = String(p || '').toUpperCase(); return /^[A-Z]{4}\d{2}$/.test(t) ? t.slice(0, 2) + '·' + t.slice(2, 4) + '·' + t.slice(4) : /^[A-Z]{2}\d{4}$/.test(t) ? t.slice(0, 2) + '·' + t.slice(2) : t; }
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
        c.addEventListener('keydown', _teclas);
        c.addEventListener('focusin', function (ev) { if (ev.target && ev.target.id === 'pv-prov') _abrirLista(); });
        document.addEventListener('click', function (ev) { if (!ev.target.closest || !ev.target.closest('.pv-combo')) _cerrarLista(); });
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

    function _pintarCab() {
        const c = document.getElementById('pv-cab');
        if (!c) return;
        const hist = _vista === 'hist', esHoy = _fecha === _hoy();
        let h = '<div class="fcB"><div class="fcB-h"><div><h2>' + (hist ? 'Historial de proveedores' : 'Proveedores') + '</h2><p>'
            + (hist ? 'Llegadas y salidas por día. Elija el rango y vuelva a hoy cuando termine.' : 'Registre la llegada al entrar y la salida al irse. Abajo se ven los vehículos que están dentro y los de hoy.') + '</p></div>'
            + '<div class="fcB-acc">';
        if (!hist && !esHoy) h += '<div class="ptB-dia" role="group" aria-label="Día"><button type="button" data-pv-dia="-1" aria-label="Día anterior"><i class="bi bi-chevron-left" aria-hidden="true"></i></button>'
            + '<span>' + DIAS[_fechaDe(_fecha).getDay()] + '</span><input type="date" id="pv-fecha" value="' + _fecha + '" max="' + _hoy() + '" aria-label="Elegir día">'
            + '<button type="button" data-pv-dia="1" aria-label="Día siguiente"><i class="bi bi-chevron-right" aria-hidden="true"></i></button></div>'
            + '<button type="button" class="fcB-btn" data-pv-hoy>Hoy</button>';
        h += hist
            ? '<button type="button" class="fcB-btn pri" data-pv-volver><i class="bi bi-arrow-left" aria-hidden="true"></i>Volver a hoy</button>'
            : '<button type="button" class="fcB-btn" data-pv-historial><i class="bi bi-clock-history" aria-hidden="true"></i>Historial</button>';
        c.innerHTML = h + '</div></div></div>';
    }

    function _pintarCuerpo() {
        const c = document.getElementById('pv-cuerpo');
        if (!c) return;
        const hold = document.activeElement && document.activeElement.id === 'pv-prov';
        if (_vista === 'hist') { c.innerHTML = _htmlHistorial(); return; }
        const reg = document.getElementById('pv-reg');
        if (!reg) c.innerHTML = '<section class="pv-reg" id="pv-reg" aria-label="Registrar llegada">' + _htmlRegistro() + '</section><div id="pv-dia"></div>';
        document.getElementById('pv-dia').innerHTML = _htmlDia();
        if (!reg) _pintarAviso();
        if (hold) document.getElementById('pv-prov')?.focus();
    }

    function _pintarAviso() {
        const a = document.getElementById('pv-aviso');
        if (!a) return;
        let t = '';
        if (_origen === 'sin_conexion') t = 'No se pudo leer la lista de proveedores del ERP. Escriba el nombre y registre igual: queda guardado tal como lo escriba.';
        else if (_origen === 'copia') t = 'El ERP no respondió: se usa la última lista que se pudo leer.';
        else if (_pendiente) t = 'La lista de proveedores del ERP aún se está preparando. Mientras tanto, escriba el nombre del proveedor.';
        a.textContent = t; a.hidden = !t;
    }

    function _htmlRegistro() {
        const h = '<div class="pv-reg-h"><h3>Llegada de proveedor</h3><span>Los campos con * son obligatorios</span></div>'
            + '<p class="fcB-nota" id="pv-aviso" role="status" hidden></p>'
            + '<div class="pv-grid">'
            + '<div class="pv-campo pv-c3 pv-prov-campo"><label for="pv-prov">Proveedor *</label>' + _htmlProveedor() + '</div>'
            + '<div class="pv-campo pv-c3"><label for="pv-chofer">Conductor *</label><input class="fcB-inp" id="pv-chofer" autocomplete="off" placeholder="Nombre y apellido" maxlength="80"></div>'
            + '<div class="pv-campo"><label for="pv-chofer-rut">RUT del conductor</label><input class="fcB-inp" id="pv-chofer-rut" autocomplete="off" inputmode="text" placeholder="12.345.678-9" maxlength="14"></div>'
            + '<div class="pv-campo"><label for="pv-patente">Patente</label><input class="fcB-inp pv-pat" id="pv-patente" autocomplete="off" autocapitalize="characters" placeholder="ABCD12" maxlength="8"></div>'
            + '<div class="pv-campo"><label for="pv-doc">Guía o factura</label><div class="pv-docs" id="pv-docs-w">' + _htmlDocs('') + '</div><span class="pv-ayuda">Si son varias, escriba cada número y presione Enter.</span></div>'
            + '<div class="pv-campo pv-c6"><span class="pv-lb" id="pv-motivo-lb">Motivo</span><div class="fcB-seg" role="group" aria-labelledby="pv-motivo-lb">'
            + MOTIVOS.map(function (m) { return '<button type="button" data-pv-motivo="' + m + '" class="' + (m === _motivo ? 'on' : '') + '" aria-pressed="' + (m === _motivo) + '">' + m + '</button>'; }).join('')
            + '</div></div>'
            + '<div class="pv-campo pv-c6"><label for="pv-obs">Observaciones</label><input class="fcB-inp" id="pv-obs" autocomplete="off" placeholder="Opcional" maxlength="300"></div>'
            + '</div>'
            + '<div class="pv-reg-pie"><p class="pv-error" id="pv-err" role="alert" hidden></p><button type="button" class="fcB-btn pri pv-ok" data-pv-registrar><i class="bi bi-box-arrow-in-right" aria-hidden="true"></i>Registrar llegada</button></div>';
        return h;
    }

    function _htmlDocs(pendiente) {
        return _docs.map(function (d, i) { return '<span class="pv-doc">' + _esc(d) + '<button type="button" data-pv-quitardoc="' + i + '" aria-label="Quitar ' + _esc(d) + '"><i class="bi bi-x" aria-hidden="true"></i></button></span>'; }).join('')
            + '<input id="pv-doc" class="pv-doc-inp" autocomplete="off" placeholder="' + (_docs.length ? 'Otra guía o factura' : 'N.º de documento') + '" maxlength="40" value="' + _esc(pendiente) + '">';
    }
    // Pasa lo escrito (uno o varios separados por coma o punto y coma) a la lista, sin repetir ni pasar de 20
    function _agregarDocs(texto) {
        String(texto || '').split(/[,;\n]+/).forEach(function (x) {
            const t = x.trim().slice(0, 40);
            if (t && _docs.length < 20 && !_docs.some(function (d) { return d.toUpperCase() === t.toUpperCase(); })) _docs.push(t);
        });
    }
    function _pintarDocs(pendiente, enfocar) {
        const w = document.getElementById('pv-docs-w');
        if (!w || _repintando) return;
        _repintando = true;   // quitar el campo enfocado dispara «blur»: sin esta guarda el repintado se llamaría a sí mismo
        try { w.innerHTML = _htmlDocs(pendiente || ''); } finally { _repintando = false; }
        if (enfocar) { const i = document.getElementById('pv-doc'); if (i) { i.focus(); i.setSelectionRange(i.value.length, i.value.length); } }
    }

    function _htmlProveedor() {
        if (_sel) {
            return '<div class="pv-sel"><div><b>' + _esc(_sel.nombre) + '</b><span>' + (_sel.rut ? 'RUT ' + _esc(_rut(_sel.rut)) : (_sel.id ? 'Proveedor del ERP' : 'Proveedor escrito a mano')) + '</span></div>'
                + '<button type="button" class="fcB-btn" data-pv-cambiar>Cambiar</button></div>';
        }
        return '<div class="pv-combo"><i class="bi bi-search" aria-hidden="true"></i>'
            + '<input class="fcB-inp" id="pv-prov" role="combobox" aria-expanded="false" aria-controls="pv-opciones" aria-autocomplete="list" autocomplete="off" placeholder="Escriba el nombre o el RUT del proveedor">'
            + '<ul class="pv-opc" id="pv-opciones" role="listbox" hidden></ul></div>';
    }

    // ── lista desplegable de proveedores ───────────────────────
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
    function _abrirLista() {
        const inp = document.getElementById('pv-prov'), ul = document.getElementById('pv-opciones');
        if (!inp || !ul) return;
        const q = inp.value, f = _filtrar(q);
        _opciones = [];
        let h = '';
        if (f.recientes.length) { h += '<li class="pv-grupo" role="presentation">Recientes de hoy</li>'; f.recientes.forEach(function (p) { _opciones.push(p); h += _htmlOpcion(p, _opciones.length - 1); }); }
        f.lista.forEach(function (p) { _opciones.push(p); h += _htmlOpcion(p, _opciones.length - 1); });
        const libre = q.trim();
        if (libre.length >= 2) { _opciones.push({ id: '', nombre: libre.replace(/\s+/g, ' '), rut: '', libre: true }); h += '<li class="pv-opt pv-nuevo" role="option" id="pv-o' + (_opciones.length - 1) + '" data-pv-op="' + (_opciones.length - 1) + '"><i class="bi bi-plus-circle" aria-hidden="true"></i><span>Usar «<b>' + _esc(libre) + '</b>» como proveedor</span></li>'; }
        if (!h) h = '<li class="pv-vacio" role="presentation">' + (_lista.length ? 'Escriba para buscar entre ' + _lista.length + ' proveedores.' : 'Escriba el nombre del proveedor.') + '</li>';
        ul.innerHTML = h; ul.hidden = false; inp.setAttribute('aria-expanded', 'true');
        _activa = _opciones.length && f.lista.length ? 0 : -1; _marcar();
    }
    function _htmlOpcion(p, i) {
        return '<li class="pv-opt" role="option" id="pv-o' + i + '" data-pv-op="' + i + '"><span>' + _esc(_titulo(p.nombre)) + '</span>' + (p.rut ? '<small>' + _esc(_rut(p.rut)) + '</small>' : '') + '</li>';
    }
    function _cerrarLista() { const ul = document.getElementById('pv-opciones'), inp = document.getElementById('pv-prov'); if (ul) ul.hidden = true; if (inp) { inp.setAttribute('aria-expanded', 'false'); inp.removeAttribute('aria-activedescendant'); } _activa = -1; }
    function _marcar() {
        const ul = document.getElementById('pv-opciones'), inp = document.getElementById('pv-prov');
        if (!ul) return;
        ul.querySelectorAll('.pv-opt').forEach(function (li) { const on = parseInt(li.dataset.pvOp, 10) === _activa; li.classList.toggle('on', on); li.setAttribute('aria-selected', on ? 'true' : 'false'); if (on) { li.scrollIntoView({ block: 'nearest' }); if (inp) inp.setAttribute('aria-activedescendant', li.id); } });
    }
    function _elegir(i) {
        const p = _opciones[i];
        if (!p) return;
        _sel = { id: p.id || '', nombre: p.libre ? p.nombre : _titulo(p.nombre), rut: p.rut || '' };
        const w = document.querySelector('#pv-reg .pv-prov-campo');
        if (w) w.innerHTML = '<label for="pv-prov">Proveedor *</label>' + _htmlProveedor();
        document.getElementById('pv-chofer')?.focus();
    }

    // ── el día: dentro de planta y salidas ─────────────────────
    function _htmlDia() {
        if (_error && !_dia) return '<div class="fcB"><p class="fcB-vacio">' + _esc(_error) + ' <button type="button" class="fcB-btn" data-pv-recargar>Reintentar</button></p></div>';
        if (!_dia) return '<div class="fcB"><p class="fcB-vacio">Cargando…</p></div>';
        const ll = _dia.llegadas || [], esHoy = _dia.fecha === _dia.hoy;
        const dentro = ll.filter(function (g) { return g.estado === 'en_planta'; }), fuera = ll.filter(function (g) { return g.estado !== 'en_planta'; });
        let h = '<div class="pv-res"><div><b>' + dentro.length + '</b><span>' + (dentro.length === 1 ? 'vehículo dentro' : 'vehículos dentro') + '</span></div>'
            + '<div><b>' + fuera.length + '</b><span>' + (fuera.length === 1 ? 'salió' : 'salieron') + '</span></div>'
            + '<div><b>' + ll.length + '</b><span>' + (esHoy ? 'llegadas hoy' : 'llegadas ese día') + '</span></div></div>';
        h += '<h3 class="pv-sec">' + (esHoy ? 'Dentro de la planta' : 'Sin salida registrada') + '</h3>';
        h += dentro.length ? '<div class="pv-lista">' + dentro.map(function (g) { return _tarjeta(g, esHoy); }).join('') + '</div>'
            : '<p class="pv-vacio-g">' + (esHoy ? 'No hay proveedores dentro de la planta.' : 'Todos tienen su salida registrada.') + '</p>';
        if (fuera.length) h += '<h3 class="pv-sec">' + (esHoy ? 'Ya salieron hoy' : 'Salieron') + '</h3><div class="pv-lista pv-compacta">' + fuera.map(function (g) { return _tarjeta(g, false); }).join('') + '</div>';
        return h;
    }

    function _tarjeta(g, puedeSalir) {
        const dentro = g.estado === 'en_planta';
        const datos = [g.chofer_nombre ? _titulo(g.chofer_nombre) : '', g.patente ? _patente(g.patente) : '', g.documento ? (g.documento.indexOf(',') >= 0 ? 'Docs. ' : 'Doc. ') + g.documento : '', g.motivo].filter(Boolean).map(_esc).join(' · ');
        const hora = dentro ? 'Llegó ' + _hm(g.hora_llegada) + (g.de_otro_dia ? ' · ' + _fechaDe(g.fecha).getDate() + '/' + (_fechaDe(g.fecha).getMonth() + 1) : '')
            : _hm(g.hora_llegada) + ' → ' + _hm(g.hora_salida) + (g.minutos != null ? ' · ' + _dur(g.minutos) : '');
        return '<article class="pv-card ' + (dentro ? 'dentro' : '') + '"><div class="pv-card-i"><div class="pv-card-n"><b>' + _esc(_titulo(g.nombre)) + '</b>'
            + '<span class="pv-est ' + (dentro ? 'si' : '') + '">' + (dentro ? 'Dentro' : 'Salió') + '</span></div>'
            + '<p>' + (datos || 'Sin más datos') + '</p>' + (g.observaciones ? '<p class="pv-obs">' + _esc(g.observaciones) + '</p>' : '')
            + '<small>' + _esc(hora) + (g.registrado_por ? ' · Registró ' + _esc(_titulo(g.registrado_por)) : '') + '</small></div>'
            + (dentro && (puedeSalir || g.de_otro_dia) ? '<button type="button" class="fcB-btn pv-sal" data-pv-salida="' + _esc(g.grupo) + '"><i class="bi bi-box-arrow-right" aria-hidden="true"></i>Registrar salida</button>' : '')
            + '</article>';
    }

    // ── historial ──────────────────────────────────────────────
    function _htmlHistorial() {
        let h = '<section class="pv-filtro" aria-label="Rango del historial"><div class="pv-campo"><label for="pv-desde">Desde</label><input type="date" class="fcB-inp" id="pv-desde" value="' + _desde + '" max="' + _hoy() + '"></div>'
            + '<div class="pv-campo"><label for="pv-hasta">Hasta</label><input type="date" class="fcB-inp" id="pv-hasta" value="' + _hasta + '" max="' + _hoy() + '"></div>'
            + '<div class="fcB-seg" role="group" aria-label="Rangos rápidos"><button type="button" data-pv-rango="7">7 días</button><button type="button" data-pv-rango="30">30 días</button><button type="button" data-pv-rango="mes">Este mes</button></div></section>';
        if (_errorHist) return h + '<div class="fcB"><p class="fcB-vacio">' + _esc(_errorHist) + '</p></div>';
        if (!_hist) return h + '<div class="fcB"><p class="fcB-vacio">Cargando…</p></div>';
        if (!_hist.total) return h + '<p class="pv-vacio-g">No hay llegadas entre el ' + _esc(_largo(_hist.desde)) + ' y el ' + _esc(_largo(_hist.hasta)) + '.</p>';
        h += '<p class="pv-total">' + _hist.total + (_hist.total === 1 ? ' llegada' : ' llegadas') + ' en ' + _hist.dias.length + (_hist.dias.length === 1 ? ' día' : ' días') + '</p>';
        _hist.dias.forEach(function (d) {
            h += '<section class="pv-dia"><h3><span>' + _esc(_largo(d.fecha)) + '</span><small>' + d.total + (d.total === 1 ? ' llegada' : ' llegadas') + '</small></h3><div class="pv-lista pv-compacta">'
                + d.llegadas.map(function (g) { return _tarjeta(g, false); }).join('') + '</div></section>';
        });
        return h;
    }

    // ── acciones ───────────────────────────────────────────────
    async function _registrar() {
        if (_enviando) return;
        const v = function (id) { const e = document.getElementById(id); return e ? e.value.trim() : ''; };
        const err = document.getElementById('pv-err');
        const falla = function (t, foco) { if (err) { err.textContent = t; err.hidden = false; } if (foco) document.getElementById(foco)?.focus(); };
        if (!_sel) return falla('Indique el proveedor.', 'pv-prov');
        if (!v('pv-chofer')) return falla('Indique el nombre del conductor.', 'pv-chofer');
        _agregarDocs(v('pv-doc'));
        if (err) err.hidden = true;
        _enviando = true;
        const b = document.querySelector('[data-pv-registrar]');
        if (b) { b.disabled = true; b.innerHTML = '<span class="spinner-border spinner-border-sm" aria-hidden="true"></span>Registrando…'; }
        try {
            const d = await _enviar(API + '/llegada/', {
                proveedor_id: _sel.id, nombre: _sel.nombre, rut: _sel.rut, chofer_nombre: v('pv-chofer'), chofer_rut: v('pv-chofer-rut'),
                patente: v('pv-patente'), documento: _docs, motivo: _motivo, observaciones: v('pv-obs')
            });
            const nombre = _sel.nombre;
            _sel = null; _motivo = 'Descarga'; _docs = [];
            const reg = document.getElementById('pv-reg'); if (reg) reg.innerHTML = _htmlRegistro();
            _pintarAviso();
            _conDeshacer('Llegada de ' + nombre + ' registrada a las ' + _hm(d.hora) + '.', d.deshacer);
            _fecha = _hoy(); await _cargarDia();
            document.getElementById('pv-prov')?.focus();
        } catch (e) {
            falla(e.message);
            if (b) { b.disabled = false; b.innerHTML = '<i class="bi bi-box-arrow-in-right" aria-hidden="true"></i>Registrar llegada'; }
        } finally { _enviando = false; }
    }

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
        const t = ev.target.closest ? ev.target.closest('[data-pv-op],[data-pv-motivo],[data-pv-registrar],[data-pv-salida],[data-pv-historial],[data-pv-volver],[data-pv-dia],[data-pv-hoy],[data-pv-cambiar],[data-pv-rango],[data-pv-recargar],[data-pv-quitardoc]') : null;
        if (!t) return;
        const d = t.dataset;
        if (d.pvOp !== undefined) _elegir(parseInt(d.pvOp, 10));
        else if (d.pvMotivo) { _motivo = d.pvMotivo; t.parentNode.querySelectorAll('button').forEach(function (b) { const on = b === t; b.classList.toggle('on', on); b.setAttribute('aria-pressed', on); }); }
        else if (d.pvRegistrar !== undefined) _registrar();
        else if (d.pvSalida) _salida(d.pvSalida, t);
        else if (d.pvHistorial !== undefined) _abrirHistorial();
        else if (d.pvVolver !== undefined || d.pvHoy !== undefined) _volver();
        else if (d.pvDia) { const n = _sumar(_fecha, parseInt(d.pvDia, 10)); if (n <= _hoy()) { _fecha = n; _dia = null; _pintarCab(); _pintarCuerpo(); _cargarDia(); } }
        else if (d.pvCambiar !== undefined) { _sel = null; const w = document.querySelector('#pv-reg .pv-prov-campo'); if (w) w.innerHTML = '<label for="pv-prov">Proveedor *</label>' + _htmlProveedor(); document.getElementById('pv-prov')?.focus(); }
        else if (d.pvRango) _rango(d.pvRango);
        else if (d.pvQuitardoc !== undefined) { _docs.splice(parseInt(d.pvQuitardoc, 10), 1); const i = document.getElementById('pv-doc'); _pintarDocs(i ? i.value : '', true); }
        else if (d.pvRecargar !== undefined) _cargarDia();
    }
    function _entrada(ev) {
        const t = ev.target;
        if (t.id === 'pv-prov') _abrirLista();
        else if (t.id === 'pv-doc' && /[,;]/.test(t.value)) { const resto = /[,;]\s*$/.test(t.value) ? '' : t.value.split(/[,;]/).pop(); const lista = /[,;]\s*$/.test(t.value) ? t.value : t.value.slice(0, t.value.length - resto.length); _agregarDocs(lista); _pintarDocs(resto, true); }
        else if (t.id === 'pv-patente') t.value = t.value.toUpperCase().replace(/[^A-Z0-9]/g, '');
        else if (t.id === 'pv-chofer-rut') { const s = t.value.replace(/[^0-9kK]/g, ''); t.value = s.length > 1 ? _rut(s) : s; }
        else if (t.id === 'pv-fecha' && t.value && t.value <= _hoy()) { _fecha = t.value; _dia = null; _pintarCab(); _pintarCuerpo(); _cargarDia(); }
        else if ((t.id === 'pv-desde' || t.id === 'pv-hasta') && document.getElementById('pv-desde').value && document.getElementById('pv-hasta').value) {
            _desde = document.getElementById('pv-desde').value; _hasta = document.getElementById('pv-hasta').value;
            if (_desde <= _hasta) _cargarHist(); else { _errorHist = 'La fecha «desde» es posterior a «hasta».'; _pintarCuerpo(); }
        }
    }
    function _teclas(ev) {
        if (ev.target && ev.target.id === 'pv-doc') {
            if (ev.key === 'Enter') { ev.preventDefault(); if (ev.target.value.trim()) { _agregarDocs(ev.target.value); _pintarDocs('', true); } }
            else if (ev.key === 'Backspace' && !ev.target.value && _docs.length) { _docs.pop(); _pintarDocs('', true); }
            return;
        }
        if (!ev.target || ev.target.id !== 'pv-prov') return;
        const ul = document.getElementById('pv-opciones');
        if (ev.key === 'ArrowDown' || ev.key === 'ArrowUp') {
            ev.preventDefault();
            if (ul.hidden) _abrirLista();
            if (!_opciones.length) return;
            _activa = (_activa + (ev.key === 'ArrowDown' ? 1 : -1) + _opciones.length) % _opciones.length; _marcar();
        } else if (ev.key === 'Enter') {
            if (!ul.hidden && _activa >= 0) { ev.preventDefault(); _elegir(_activa); }
        } else if (ev.key === 'Escape') { _cerrarLista(); }
    }

    return { initTab: initTab, resumen: function () { return _dia; } };
})();
window.ProveedoresModule = ProveedoresModule;

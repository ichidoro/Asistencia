// Organigrama (03-12-2026): el diseño y la forma de operar del ejemplo de la persona dueña
// (organigrama_logistica_aguacol.html), alimentados con los datos de la aplicación.
// - Lienzo: cuadros del mismo tamaño que se arrastran desde su cabecera («Mover») y quedan donde se sueltan; líneas
//   curvas del centro de abajo del jefe al centro de arriba de cada subordinado; zoom, «Ver todo» y «Auto-alinear».
// - En cada cuadro: renombrar con un clic, elegir de quién depende, subir o bajar la dotación planificada, «Editar
//   Todo» (ventana con la ficha completa) y «Ver Ficha». «Agregar Nuevo Cargo» elige un cargo del sistema y su área;
//   «Eliminar» deja a sus subordinados con su jefe.
// - Pestañas «Simulador & Editor de Datos» (tabla) y «Descriptores de Cargo Editables» (fichas que se editan con un clic).
// Las personas, su horario y la dotación real salen de las fichas de los trabajadores; cada usuario ve los nombres solo
// de sus áreas. Sin el permiso «organigrama.editar» todo se ve igual, pero sin controles para cambiar.
const OrganigramaModule = (function () {
    'use strict';
    const API = '/api/organigrama';
    const W = 226, H = 196;                       // los mismos del servidor (organigrama_arbol.py) y del ejemplo
    const TONO_BASE = 'azul';
    const NOMBRE_TONO = { azul: 'Azul', verde: 'Verde', indigo: 'Índigo', ambar: 'Ámbar', celeste: 'Celeste', naranjo: 'Naranjo',
        violeta: 'Violeta', marino: 'Azul marino', turquesa: 'Turquesa', rosa: 'Rosa', lima: 'Verde lima', gris: 'Gris' };
    const BORDES = ['#059669', '#0369a1', '#0d9488', '#0284c7', '#d97706', '#4f46e5'];
    const LINEA = '#0284c7';
    const ICONO_MOVER = '<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true">'
        + '<circle cx="9" cy="5" r="1"/><circle cx="9" cy="12" r="1"/><circle cx="9" cy="19" r="1"/><circle cx="15" cy="5" r="1"/>'
        + '<circle cx="15" cy="12" r="1"/><circle cx="15" cy="19" r="1"/></svg>';

    let D = null, N = {}, zoom = 1, activo = null, recien = null, iniciado = false, primera = true;
    let arrastre = null, temporizadorAviso = null, pendienteFuera = false;
    const esperaDot = {};
    const $ = id => document.getElementById(id);
    const E = s => window.Ayuda.esc(s);
    const puedeEditar = () => typeof AuthService !== 'undefined' && AuthService.hasPermission('organigrama.editar');

    // ---------- Datos ----------
    async function api(url, opciones) {
        const o = Object.assign({ headers: {} }, opciones || {});
        o.headers = Object.assign({ 'Authorization': 'Bearer ' + localStorage.getItem('access_token') }, o.headers);
        if (o.body !== undefined && typeof o.body !== 'string') { o.body = JSON.stringify(o.body); o.headers['Content-Type'] = 'application/json'; }
        const r = await fetch(API + url, o);
        let cuerpo = null;
        try { cuerpo = await r.json(); } catch (e) { cuerpo = null; }
        if (!r.ok) {
            const d = cuerpo && cuerpo.detail;
            throw new Error(typeof d === 'string' ? d : 'No se pudo completar (error ' + r.status + ').');
        }
        return cuerpo;
    }
    async function cargar() {
        D = await api('/');
        N = {};
        D.cuadros.forEach(c => { N[c.id] = c; });
        if (activo == null || !N[activo]) activo = ordenArbol()[0] || null;
        // La campana se pone al día con cada cambio (al ubicar un cargo baja; al eliminar uno, sube)
        if (typeof window.ponerAvisoOrganigrama === 'function') window.ponerAvisoOrganigrama({ cargos: D.fuera.length, personas: personasFuera() });
    }
    const hijos = id => D.cuadros.filter(c => c.padre_id === id).sort((a, b) => (a.x - b.x) || (a.orden - b.orden) || (a.id - b.id));
    const raices = () => D.cuadros.filter(c => c.padre_id == null || !N[c.padre_id]).sort((a, b) => (a.x - b.x) || (a.id - b.id));
    function ordenArbol() {
        const out = [], visto = {};
        const ir = c => { if (visto[c.id]) return; visto[c.id] = 1; out.push(c.id); hijos(c.id).forEach(ir); };
        raices().forEach(ir);
        D.cuadros.forEach(c => { if (!visto[c.id]) out.push(c.id); });
        return out;
    }
    function nivel(c) { let n = 0, x = c; while (x && x.padre_id != null && N[x.padre_id] && n < 200) { x = N[x.padre_id]; n++; } return n; }
    const desciende = (a, b) => { let c = N[a], n = 0; while (c && c.padre_id != null && n++ < 500) { if (c.padre_id === b) return true; c = N[c.padre_id]; } return false; };
    const real = c => c.personas.length;
    const plan = c => c.dotacion_planificada;
    const tono = c => (D.tonos || []).indexOf(c.tono) >= 0 ? c.tono : TONO_BASE;
    const nombreComp = () => D.empresas.length === 2 ? 'Ambas' : 'Todas';
    const nombreEmp = c => c.compartido ? nombreComp() : ((D.empresas.find(e => e.id === c.empresa_id) || {}).nombre || 'Sin empresa');
    const claveEmp = c => c.compartido ? 'comp' : (c.empresa_id != null ? 'e' + c.empresa_id : '');
    function titular(t) {
        const menores = { y: 1, de: 1, del: 1, la: 1, las: 1, el: 1, los: 1, a: 1, en: 1 };
        return String(t || '').toLowerCase().split(/\s+/).map((w, i) => (i > 0 && menores[w]) ? w : w.charAt(0).toUpperCase() + w.slice(1)).join(' ');
    }
    const area = c => c.area ? titular(c.area) : 'Sin área';
    function fechaHora(f) {
        const m = /^(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2})/.exec(String(f || ''));
        return m ? m[3] + '-' + m[2] + '-' + m[1] + ' ' + m[4] + ':' + m[5] : String(f || '');
    }
    function jornadas(c) {
        const vistas = [];
        c.personas.forEach(p => { if (p.horario && vistas.indexOf(p.horario) < 0) vistas.push(p.horario); });
        return vistas;
    }
    const totalGente = () => D.cuadros.reduce((a, c) => a + real(c), 0);
    const personasFuera = () => D.fuera.reduce((a, f) => a + f.personas.length, 0);
    const porCubrir = () => D.cuadros.reduce((a, c) => a + (plan(c) == null ? 0 : Math.max(0, plan(c) - real(c))), 0);

    // ---------- Aviso abajo a la derecha (como el ejemplo) ----------
    function aviso(texto, mal) {
        const t = $('og-toast');
        t.textContent = texto;
        t.classList.toggle('og-mal', !!mal);
        t.hidden = false;
        clearTimeout(temporizadorAviso);
        temporizadorAviso = setTimeout(() => { t.hidden = true; }, mal ? 6000 : 3000);
    }
    async function hacer(promesa, textoOk) {
        try {
            const r = await promesa;
            if (textoOk) aviso(textoOk);
            await cargar(); todo();
            return r;
        } catch (e) {
            aviso(e.message, true);
            try { await cargar(); todo(); } catch (e2) { /* se queda como estaba */ }
            return null;
        }
    }

    // ---------- Cabecera, números y leyenda ----------
    function cabecera() {
        const empresas = D.empresas.map(e => e.nombre);
        const unir = l => l.length > 1 ? l.slice(0, -1).join(', ') + ' y ' + l[l.length - 1] : (l[0] || '');
        const titulo = raices().map(r => r.titulo).join(' · ') || 'Organigrama';
        $('og-titulo').textContent = empresas.length ? titulo + ': ' + unir(empresas) : titulo;
        $('og-subtitulo').textContent = 'Organigrama jerárquico interactivo | ' + totalGente() + ' personas activas al ' + D.fecha;
        const stat = (n, l) => '<div class="og-stat"><div class="og-num">' + E(n) + '</div><div class="og-lbl">' + E(l) + '</div></div>';
        $('og-stats').innerHTML = stat(totalGente(), 'Dotación Total') + stat(D.cuadros.length, 'Cargos') + stat(porCubrir(), 'Por Cubrir');
        $('og-nav-der').textContent = puedeEditar() ? 'Cada cambio se guarda solo' : 'Solo para ver: cambiarlo pide el permiso de editar el organigrama';
    }
    function metricas() {
        const grupos = {};
        D.cuadros.forEach(c => {
            const k = c.area || '';
            const g = grupos[k] = grupos[k] || { nombre: area(c), gente: 0, cargos: 0, falta: 0 };
            g.gente += real(c); g.cargos += 1; g.falta += plan(c) == null ? 0 : Math.max(0, plan(c) - real(c));
        });
        const tarjeta = (tit, val, sub, i) => '<div class="og-metrica" style="border-left-color:' + BORDES[i % BORDES.length] + '">'
            + '<h3>' + E(tit) + '</h3><div class="og-val">' + E(val) + '</div><div class="og-sub" title="' + E(sub) + '">' + E(sub) + '</div></div>';
        const partes = [tarjeta('Dotación Total Activa', totalGente(), D.cuadros.length + ' cargos en la jerarquía', 0)];
        Object.values(grupos).sort((a, b) => b.gente - a.gente).forEach((g, i) => {
            const sub = g.cargos + (g.cargos === 1 ? ' cargo' : ' cargos') + (g.falta ? ' · por cubrir ' + g.falta : '');
            partes.push(tarjeta(g.nombre, g.gente + ' Pers.', sub, i + 1));
        });
        const fuera = personasFuera();
        if (fuera) {
            // Esta tarjeta es un botón: abre la lista de los cargos que faltan, cada uno con «Ubicar»
            const sub = 'En ' + D.fuera.length + (D.fuera.length === 1 ? ' cargo' : ' cargos') + (puedeEditar() ? ' · Ver y ubicar' : ' sin cuadro · Ver');
            partes.push('<button type="button" class="og-metrica og-metrica-btn" data-ver-fuera style="border-left-color:' + BORDES[4 % BORDES.length] + '"'
                + ' aria-haspopup="dialog" title="Ver los cargos que están fuera del organigrama">'
                + '<span class="og-mt">Fuera del organigrama</span><span class="og-val">' + fuera + ' Pers.</span>'
                + '<span class="og-sub">' + E(sub) + ' <span aria-hidden="true">›</span></span></button>');
        }
        $('og-metricas').innerHTML = partes.join('');
    }
    function leyenda() {
        const porArea = {};
        D.cuadros.forEach(c => {
            const k = c.area || '', n = nivel(c);
            if (!porArea[k] || n < porArea[k].n) porArea[k] = { n: n, tono: tono(c), nombre: area(c) };
        });
        $('og-leyenda').innerHTML = Object.values(porArea).sort((a, b) => a.n - b.n || a.nombre.localeCompare(b.nombre, 'es'))
            .map(a => '<span><i class="og-c-' + a.tono + '"></i>' + E(a.nombre) + '</span>').join('');
    }

    // ---------- Lienzo ----------
    // «elegir»: sin nada elegido de partida (al ubicar un cargo que estaba fuera, de quién depende lo dice la persona)
    function opcionesJefe(excluir, actual, elegir) {
        const titulos = {};
        D.cuadros.forEach(c => { titulos[c.titulo] = (titulos[c.titulo] || 0) + 1; });
        const ops = D.cuadros.filter(c => excluir == null || (c.id !== excluir && !desciende(c.id, excluir)))
            .slice().sort((a, b) => a.titulo.localeCompare(b.titulo, 'es'))
            .map(c => '<option value="' + c.id + '"' + (!elegir && c.id === actual ? ' selected' : '') + '>' + E(c.titulo)
                + (titulos[c.titulo] > 1 ? ' · ' + E(area(c)) : '') + '</option>').join('');
        return (elegir ? '<option value="elegir" selected>Elija de quién depende…</option>' : '')
            + '<option value=""' + (!elegir && actual == null ? ' selected' : '') + '>(Nivel Raíz / Sin Jefe)</option>' + ops;
    }
    function chipHoy(c) {
        const r = real(c), p = plan(c);
        let cls = '', ayuda = r + (r === 1 ? ' persona activa' : ' personas activas') + ' hoy en el cargo';
        if (p != null) {
            cls = r < p ? ' og-falta' : (r > p ? ' og-sobra' : ' og-ok');
            ayuda += '; planificadas ' + p + (r < p ? ' (falta ' + (p - r) + ')' : (r > p ? ' (' + (r - p) + ' más)' : ''));
        }
        return '<span class="og-hoy' + cls + '" title="' + E(ayuda) + '">' + r + ' hoy</span>';
    }
    function stepper(c, ed) {
        const p = plan(c);
        if (!ed) return '<span class="og-step-fijo" title="Dotación planificada">' + (p == null ? '—' : p) + '</span>';
        return '<div class="og-stepper">'
            + '<button type="button" class="og-step" data-paso="-1" data-id="' + c.id + '" aria-label="Uno menos en la dotación de ' + E(c.titulo) + '">−</button>'
            + '<input type="number" class="og-step-num" min="0" inputmode="numeric" data-dotnum="' + c.id + '" value="' + (p == null ? '' : p) + '" placeholder="—"'
            + ' aria-label="Dotación planificada de ' + E(c.titulo) + '">'
            + '<button type="button" class="og-step" data-paso="1" data-id="' + c.id + '" aria-label="Uno más en la dotación de ' + E(c.titulo) + '">+</button></div>';
    }
    function tarjeta(c, ed) {
        const jefe = N[c.padre_id];
        const duda = c.dependencia_por_confirmar ? '<span class="og-duda" title="De quién depende está por confirmar">por confirmar</span>' : '';
        const asa = '<div class="og-asa" data-asa="' + c.id + '"><span class="og-nivel" title="Empresa a la que atiende">' + E(nombreEmp(c)) + '</span>'
            + (ed ? '<span class="og-mover">' + ICONO_MOVER + 'Mover</span>' : '') + '</div>';
        const tit = '<div class="og-card-tit"' + (ed ? ' contenteditable="true" spellcheck="false" role="textbox" data-titulo="' + c.id + '" title="Haz clic para renombrar"' : '')
            + '>' + E(c.titulo) + '</div>';
        const areaL = '<div class="og-card-area" title="En el sistema: ' + E(c.cargo || '') + '">' + E(area(c)) + '</div>';
        const selJefe = ed
            ? '<select class="og-jefe-sel" data-jefe="' + c.id + '" title="Cambiar jefatura directa" aria-label="De quién depende ' + E(c.titulo) + '">' + opcionesJefe(c.id, c.padre_id) + '</select>'
            : '<div class="og-jefe-txt">' + E(jefe ? jefe.titulo : '(Nivel Raíz / Sin Jefe)') + '</div>';
        const filaJefe = '<div class="og-jefe"><div class="og-jefe-lbl"><span>🔗 Depende de (Jefe):</span>' + duda + '</div>' + selJefe + '</div>';
        const dot = '<div class="og-dot"><span class="og-dot-lbl">Dotación:</span>' + chipHoy(c) + stepper(c, ed) + '</div>';
        const pie = '<div class="og-pie">' + (ed ? '<button type="button" class="og-b-editar" data-editar="' + c.id + '">✏️ Editar Todo</button>' : '')
            + '<button type="button" class="og-b-ficha" data-ficha="' + c.id + '">Ver Ficha</button></div>';
        const cls = 'og-card og-t-' + tono(c) + (ed ? ' og-editable' : '') + (c.id === recien ? ' og-recien' : '');
        return '<div class="' + cls + '" id="og-card-' + c.id + '" data-id="' + c.id + '" style="left:' + c.x + 'px;top:' + c.y + 'px">'
            + asa + '<div class="og-cuerpo">' + tit + areaL + filaJefe + dot + pie + '</div></div>';
    }
    function lineas() {
        const out = [];
        D.cuadros.forEach(c => {
            const p = N[c.padre_id];
            if (!p) return;
            let sx, sy, ex, ey, d;
            if (c.y - (p.y + H) >= -20) {            // abajo del jefe: del centro de abajo al centro de arriba
                sx = p.x + W / 2; sy = p.y + H; ex = c.x + W / 2; ey = c.y;
                const my = (sy + ey) / 2; d = 'M ' + sx + ' ' + sy + ' C ' + sx + ' ' + my + ', ' + ex + ' ' + my + ', ' + ex + ' ' + ey;
            } else if (p.y - (c.y + H) >= -20) {     // arriba del jefe
                sx = p.x + W / 2; sy = p.y; ex = c.x + W / 2; ey = c.y + H;
                const my = (sy + ey) / 2; d = 'M ' + sx + ' ' + sy + ' C ' + sx + ' ' + my + ', ' + ex + ' ' + my + ', ' + ex + ' ' + ey;
            } else if (c.x >= p.x + W) {             // a la derecha, a la misma altura
                sx = p.x + W; sy = p.y + H / 2; ex = c.x; ey = c.y + H / 2;
                const mx = (sx + ex) / 2; d = 'M ' + sx + ' ' + sy + ' C ' + mx + ' ' + sy + ', ' + mx + ' ' + ey + ', ' + ex + ' ' + ey;
            } else {                                 // a la izquierda, a la misma altura
                sx = p.x; sy = p.y + H / 2; ex = c.x + W; ey = c.y + H / 2;
                const mx = (sx + ex) / 2; d = 'M ' + sx + ' ' + sy + ' C ' + mx + ' ' + sy + ', ' + mx + ' ' + ey + ', ' + ex + ' ' + ey;
            }
            const raya = c.dependencia_por_confirmar ? ' stroke-dasharray="7 5"' : '';
            out.push('<path d="' + d + '" fill="none" stroke="' + LINEA + '" stroke-width="2.5" stroke-opacity="0.7"' + raya + '></path>'
                + '<circle cx="' + sx + '" cy="' + sy + '" r="3.5" fill="' + LINEA + '"></circle>'
                + '<circle cx="' + ex + '" cy="' + ey + '" r="3.5" fill="' + LINEA + '"></circle>');
        });
        $('og-svg').innerHTML = out.join('');
    }
    function extension() {
        let mx = 0, my = 0;
        D.cuadros.forEach(c => { mx = Math.max(mx, c.x + W); my = Math.max(my, c.y + H); });
        return { w: mx + 40, h: my + 40 };
    }
    function tamano() {
        const l = $('og-lienzo'), st = $('og-stage'), sz = $('og-sizer'), svg = $('og-svg');
        if (!D || !l) return;
        const ext = extension();
        const w = Math.max(ext.w, l.clientWidth / zoom), h = Math.max(ext.h, l.clientHeight / zoom);
        st.style.width = w + 'px'; st.style.height = h + 'px'; st.style.transform = 'scale(' + zoom + ')';
        sz.style.width = (w * zoom) + 'px'; sz.style.height = (h * zoom) + 'px';
        svg.setAttribute('width', w); svg.setAttribute('height', h);
        svg.style.width = w + 'px'; svg.style.height = h + 'px';
        $('og-z-val').textContent = Math.round(zoom * 100) + '%';
    }
    // Del 30 % al 150 %, como el ejemplo
    function ponerZoom(z) { zoom = Math.min(1.5, Math.max(0.3, Math.round(z * 100) / 100)); tamano(); }
    function verTodo() {
        const l = $('og-lienzo'), ext = extension();
        if (!l.clientWidth) return;
        ponerZoom(Math.min(1, (l.clientWidth - 10) / ext.w, (l.clientHeight - 10) / ext.h));
        l.scrollLeft = 0; l.scrollTop = 0;
    }
    function altoLienzo() {
        const l = $('og-lienzo');
        if (!l || !l.offsetParent) return;
        const libre = window.innerHeight - l.getBoundingClientRect().top - 12;
        // Como el ejemplo: el lienzo llena lo que queda de la ventana (720 px como mínimo) y se desplaza por dentro
        l.style.height = Math.max(720, libre) + 'px';
        tamano(); lineas();
    }
    function dibujarLienzo() {
        const ed = puedeEditar();
        $('og-nodos').innerHTML = D.cuadros.map(c => tarjeta(c, ed)).join('');
        $('og-ayuda-lienzo').textContent = (ed ? 'Arrastra los cuadros desde su cabecera. ' : '') + 'Desplázate por el lienzo o usa el zoom para ver toda la estructura.';
        tamano(); lineas();
    }
    function irACuadro(id) {
        const c = N[id], l = $('og-lienzo');
        if (!c || !l) return;
        l.scrollTo({ left: Math.max(0, (c.x + W / 2) * zoom - l.clientWidth / 2), top: Math.max(0, c.y * zoom - 60), behavior: 'smooth' });
    }

    // ---------- Simulador (tabla) ----------
    function opcionesArea(actual) {
        return '<option value=""' + (actual == null ? ' selected' : '') + '>(Sin área)</option>'
            + D.areas.map(a => '<option value="' + a.id + '"' + (a.id === actual ? ' selected' : '') + '>' + E(titular(a.nombre)) + '</option>').join('');
    }
    function tabla() {
        const ed = puedeEditar();
        $('og-ayuda-tabla').textContent = ed ? 'Modifica dotaciones, dependencias, nombres o áreas. Todos los cambios se reflejan inmediatamente en el organigrama y en los cálculos.'
            : 'Dotaciones, dependencias, nombres y áreas de cada cargo.';
        $('og-tabla').innerHTML = ordenArbol().map(id => {
            const c = N[id], jefe = N[c.padre_id];
            const nombre = ed ? '<input type="text" class="og-ti" data-tit-tabla="' + c.id + '" value="' + E(c.titulo) + '" aria-label="Nombre del cargo">' : '<b>' + E(c.titulo) + '</b>';
            const selJefe = ed ? '<select class="og-ti og-sel-jefe" data-jefe="' + c.id + '" aria-label="De quién depende ' + E(c.titulo) + '">' + opcionesJefe(c.id, c.padre_id) + '</select>'
                : E(jefe ? jefe.titulo : '(Nivel Raíz)');
            const selArea = ed ? '<select class="og-ti" data-area="' + c.id + '" aria-label="Área de ' + E(c.titulo) + '">' + opcionesArea(c.area_id) + '</select>' : E(area(c));
            const accion = ed ? '<button type="button" class="og-btn og-btn-outline og-btn-sm" data-editar="' + c.id + '">Editar Ficha</button>'
                : '<button type="button" class="og-btn og-btn-outline og-btn-sm" data-ficha="' + c.id + '">Ver Ficha</button>';
            return '<tr><td>' + nombre + '<span class="og-sistema">En el sistema: ' + E(c.cargo || '') + '</span></td><td>' + selJefe + '</td><td>' + selArea + '</td>'
                + '<td><div class="og-dot-celda">' + chipHoy(c) + stepper(c, ed) + '</div></td><td style="text-align:right;">' + accion + '</td></tr>';
        }).join('');
    }

    // ---------- Descriptores (fichas) ----------
    // Para buscar: sin mayúsculas ni tildes («grua» encuentra «Grúa»)
    function plano(t) { return String(t || '').normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase(); }
    function jdLista() {
        const q = plano($('og-jd-filtro').value).trim();
        $('og-jd-lista').innerHTML = ordenArbol().map(id => {
            const c = N[id];
            if (q && plano(c.titulo + ' ' + area(c)).indexOf(q) < 0) return '';
            return '<button type="button" class="og-jd-item' + (c.id === activo ? ' og-activa' : '') + '" data-jd="' + c.id + '"><span><b>' + E(c.titulo) + '</b><small>'
                + E(area(c)) + '</small></span><span class="og-jd-n">' + real(c) + ' pers.</span></button>';
        }).join('') || '<p class="og-jd-vacio">Ningún cargo con ese nombre.</p>';
    }
    function caja(c, campo, ed) {
        const lista = campo === 'funciones' || campo === 'indicadores';
        const valor = lista ? (c[campo] || []).map(x => '• ' + x).join('\n') : (c[campo] || '');
        const vacio = { mision: 'Haga clic aquí para ingresar la misión del puesto...', funciones: 'Sin funciones registradas', requisitos: 'Sin requisitos registrados',
            seguridad: 'Sin protocolos registrados', indicadores: 'Sin KPIs registrados' }[campo];
        const texto = valor || (ed ? vacio : 'Sin información todavía.');
        return '<div class="og-caja' + (valor ? '' : ' og-vacia') + '"' + (ed ? ' contenteditable="true" role="textbox" aria-multiline="true" data-caja="' + campo + '" data-id="' + c.id + '"' : '')
            + '>' + E(texto) + '</div>';
    }
    function jdDetalle() {
        const c = N[activo], box = $('og-jd-det'), ed = puedeEditar();
        if (!c) { box.innerHTML = '<p>No hay cargos en el organigrama.</p>'; return; }
        const jefe = N[c.padre_id], r = real(c), p = plan(c), js = jornadas(c);
        const grupos = {};
        c.personas.forEach(x => { (grupos[x.horario] = grupos[x.horario] || []).push(x); });
        const vac = p == null ? 0 : Math.max(0, p - r);
        const gente = c.personas.map(x => '<li><span>' + (x.nombre ? E(x.nombre) : '<i>Persona de un área que usted no ve</i>') + (x.art22 ? '<span class="og-a22">Art. 22</span>' : '')
            + '</span><span class="og-hor">' + E(x.horario || '') + '</span></li>').join('')
            + Array.from({ length: vac }, () => '<li><span class="og-vac">Vacante</span><span class="og-hor">por cubrir</span></li>').join('');
        const dudas = (c.dependencia_por_confirmar ? '<p class="og-fnota"><span class="og-duda">por confirmar</span> De quién depende.</p>' : '')
            + (c.empresa_por_confirmar ? '<p class="og-fnota"><span class="og-duda">por confirmar</span> A qué empresa atiende.</p>' : '');
        const sub = nombreEmp(c) + ' | ' + area(c) + ' | Cargo en el sistema: ' + (c.cargo || '—');
        box.innerHTML = '<div class="og-jd-cab"><div><span class="og-jd-ceja">Ficha Técnica de Cargo</span><h2>' + E(c.titulo) + '</h2><p>' + E(sub) + '</p>' + dudas + '</div>'
            + (ed ? '<button type="button" class="og-btn og-btn-primary og-btn-sm" data-editar="' + c.id + '">✏️ Editar Campos</button>' : '') + '</div>'
            + '<div class="og-jd-grid">'
            + '<div><small>Depende Directamente de</small><b>' + E(jefe ? jefe.titulo : '— (Nivel Raíz)') + '</b></div>'
            + '<div><small>Dotación Asignada</small><b class="og-verde">' + r + (r === 1 ? ' persona' : ' personas') + (p != null ? ' de ' + p + ' planificadas' : '') + '</b></div>'
            + '<div><small>Área Operacional</small><b>' + E(area(c)) + '</b></div>'
            + '<div><small>Jornada Legal</small><b>' + E(js.length ? js.join(' · ') : 'Sale del horario de cada persona') + '</b></div></div>'
            + '<h4>1. Misión y Propósito del Cargo' + (ed ? ' (Haz clic para editar texto)' : '') + '</h4>' + caja(c, 'mision', ed)
            + '<h4>2. Funciones y Responsabilidades Principales</h4>' + caja(c, 'funciones', ed)
            + '<h4>3. Requisitos, Formación y Competencias</h4>' + caja(c, 'requisitos', ed)
            + '<h4>' + E('4. Prevención de Riesgos, EPP y Manejo Químico (D.S. 594 & Ley 20.949)') + '</h4>' + caja(c, 'seguridad', ed)
            + '<h4>5. Indicadores Clave de Desempeño (KPIs)</h4>' + caja(c, 'indicadores', ed)
            + '<h4>6. Quiénes están y con qué horario</h4>'
            + (gente ? '<ul class="og-gente">' + gente + '</ul>' : '<p class="og-caja og-vacia">Nadie en el cargo hoy.</p>')
            + '<h4>Cambios</h4><ul class="og-cambios" id="og-cambios"><li><small>Cargando…</small></li></ul>';
        const id = c.id;
        api('/cuadros/' + id + '/cambios/').then(cs => {
            const ul = $('og-cambios');
            if (!ul || activo !== id) return;
            ul.innerHTML = cs.length ? cs.map(x => '<li>' + E(x.detalle) + '<small>' + E(x.usuario || '') + ' · ' + E(fechaHora(x.fecha)) + '</small></li>').join('')
                : '<li><small>Sin cambios desde la carga inicial.</small></li>';
        }).catch(() => { const ul = $('og-cambios'); if (ul) ul.innerHTML = '<li><small>No se pudieron leer los cambios.</small></li>'; });
    }
    function verFicha(id) { activo = id; cambiarTab('descriptores'); jdLista(); jdDetalle(); }

    // ---------- Todo junto ----------
    function todo() {
        if (!D) return;
        const ed = puedeEditar();
        document.querySelectorAll('#og-raiz .og-agregar').forEach(b => { b.hidden = !ed; });
        $('og-alinear').hidden = !ed;
        cabecera(); metricas(); leyenda(); dibujarLienzo(); tabla(); jdLista(); jdDetalle();
        recien = null;
    }
    function cambiarTab(t) {
        document.querySelectorAll('#og-raiz .og-tab-btn').forEach(b => { const si = b.dataset.tab === t; b.classList.toggle('og-activa', si); b.setAttribute('aria-selected', String(si)); });
        document.querySelectorAll('#og-raiz .og-panel-tab').forEach(p => p.classList.toggle('og-activa', p.dataset.panel === t));
        if (t === 'lienzo') setTimeout(altoLienzo, 30);
    }

    // ---------- Ventana: editar o agregar un cargo ----------
    function campo(etiqueta, control, idFor) {
        return '<div class="og-fg"><label class="og-fl"' + (idFor ? ' for="' + idFor + '"' : '') + '>' + etiqueta + '</label>' + control + '</div>';
    }
    // Lista de los cargos (con su área) que tienen personas activas y todavía no tienen cuadro. Con permiso de editar,
    // cada uno trae «Ubicar», que abre «Agregar» con el cargo y el área ya puestos.
    function abrirFuera() {
        const ed = puedeEditar(), total = personasFuera();
        const fila = f => {
            const n = f.personas.length, vistos = f.personas.filter(p => p.nombre), otros = n - vistos.length;
            const quienes = vistos.map(p => E(p.nombre) + (p.art22 ? ' <span class="og-a22">Art. 22</span>' : '')).join(' · ')
                + (otros ? (vistos.length ? ' · ' : '') + otros + (otros === 1 ? ' persona de un área que usted no ve' : ' personas de áreas que usted no ve') : '');
            return '<li><div class="og-fuera-txt"><b>' + E(titular(f.cargo)) + '</b>'
                + '<span>' + E(f.area ? titular(f.area) : 'Sin área') + ' · ' + n + (n === 1 ? ' persona' : ' personas') + '</span>'
                + '<small>' + quienes + '</small></div>'
                + (ed ? '<button type="button" class="og-btn og-btn-primary og-btn-sm" data-ubicar-cargo="' + f.cargo_id + '" data-ubicar-area="' + (f.area_id == null ? '' : f.area_id) + '"'
                    + ' aria-label="Ubicar ' + E(titular(f.cargo)) + ' en el organigrama">Ubicar</button>' : '')
                + '</li>';
        };
        const intro = D.fuera.length
            ? total + (total === 1 ? ' persona activa tiene' : ' personas activas tienen') + ' un cargo y un área que todavía no están en el organigrama.'
                + (ed ? ' Al ubicar un cargo se elige de quién depende, y sus personas aparecen solas en el cuadro.' : ' Ubicarlos pide el permiso de editar el organigrama.')
            : 'Todos los cargos con personas activas ya están en el organigrama.';
        $('og-modal-card').innerHTML = '<button type="button" class="og-modal-x" data-cerrar aria-label="Cerrar">×</button>'
            + '<h3 id="og-modal-tit">Cargos fuera del organigrama</h3>'
            + '<p class="og-fuera-intro">' + E(intro) + '</p>'
            + (D.fuera.length ? '<ul class="og-fuera">' + D.fuera.map(fila).join('') + '</ul>' : '')
            + '<div class="og-modal-pie"><span></span><div><button type="button" class="og-btn og-btn-outline" data-cerrar>Cerrar</button></div></div>';
        $('og-modal').hidden = false;
        const primero = $('og-modal-card').querySelector('[data-ubicar-cargo]') || $('og-modal-card').querySelector('[data-cerrar]');
        if (primero) primero.focus();
    }
    // «pre» (al venir de «Ubicar»): { cargo_id, area_id }. De quién depende y la empresa quedan sin elegir.
    function abrirVentana(id, pre) {
        const c = id != null ? N[id] : null, ed = puedeEditar();
        if (!ed) return;
        const fuera = {};
        D.fuera.forEach(f => { fuera[f.cargo_id] = (fuera[f.cargo_id] || 0) + f.personas.length; });
        const empOps = D.empresas.map(e => ({ v: 'e' + e.id, t: e.nombre })).concat([{ v: 'comp', t: nombreComp() }]);
        const empAct = c ? claveEmp(c) : (pre ? '' : (empOps[0] || {}).v);
        const selEmp = '<select id="og-m-emp" class="og-fi">' + (pre ? '<option value="" selected>Elija la empresa…</option>' : '') + empOps.map(o => '<option value="' + o.v + '"' + (o.v === empAct ? ' selected' : '') + '>' + E(o.t) + '</option>').join('') + '</select>';
        const tonoAct = c ? tono(c) : TONO_BASE;
        const selTono = '<select id="og-m-tono" class="og-fi">' + (D.tonos || []).map(t => '<option value="' + t + '"' + (t === tonoAct ? ' selected' : '') + '>' + E(NOMBRE_TONO[t] || t) + '</option>').join('') + '</select>';
        const cargoSistema = c
            ? campo('Cargo en el sistema', '<input class="og-fi" readonly value="' + E(c.cargo || '') + '">')
            : campo('Cargo en el sistema', '<select id="og-m-cargo" class="og-fi"><option value="">Elija el cargo…</option>'
                + D.cargos.map(k => '<option value="' + k.id + '">' + E(k.nombre) + (fuera[k.id] ? ' · ' + fuera[k.id] + ' fuera del organigrama' : '') + '</option>').join('')
                + '</select><p class="og-fnota">Las personas con ese cargo y esa área aparecen solas en el cuadro.</p>', 'og-m-cargo');
        const dudaJefe = c && c.dependencia_por_confirmar ? '<p class="og-fnota" id="og-m-duda-dep"><span class="og-duda">por confirmar</span><button type="button" class="og-btn og-btn-outline og-btn-sm" data-confirmar="dependencia">Confirmar</button></p>' : '';
        const dudaEmp = c && c.empresa_por_confirmar ? '<p class="og-fnota" id="og-m-duda-emp"><span class="og-duda">por confirmar</span><button type="button" class="og-btn og-btn-outline og-btn-sm" data-confirmar="empresa">Confirmar</button></p>' : '';
        const js = c ? jornadas(c) : [];
        const jornada = campo('Jornada Laboral Legal', '<input class="og-fi" readonly value="' + E(c ? (js.length ? js.join(' · ') : 'Sin personas en el cargo') : 'Sale del horario de cada persona') + '">'
            + '<p class="og-fnota">Sale del horario de cada persona en su ficha.</p>');
        const texto = (idc, etiqueta, valor, extra) => campo(etiqueta, '<textarea id="' + idc + '" class="og-fi"' + (extra || '') + '>' + E(valor) + '</textarea>', idc);
        const lista = v => (v || []).join('\n');
        const subs = c ? hijos(c.id).length : 0;
        $('og-modal-card').innerHTML = '<button type="button" class="og-modal-x" data-cerrar aria-label="Cerrar">×</button>'
            + '<h3 id="og-modal-tit">' + (c ? 'Editar Cargo: ' + E(c.titulo) : (pre ? 'Ubicar Cargo en la Estructura' : 'Agregar Nuevo Cargo a la Estructura')) + '</h3>'
            + '<div id="og-m-error"></div>'
            + cargoSistema
            + '<div class="og-f2">' + campo('Nombre del Cargo', '<input type="text" id="og-m-titulo" class="og-fi" value="' + E(c ? c.titulo : '') + '">', 'og-m-titulo')
            + campo('Depende Directamente De (Superior Jerárquico)', '<select id="og-m-jefe" class="og-fi">' + opcionesJefe(c ? c.id : null, c ? c.padre_id : (raices()[0] || {}).id, !!pre) + '</select>' + dudaJefe, 'og-m-jefe') + '</div>'
            + '<div class="og-f2">' + campo('Cantidad de Empleados (planificada)', '<input type="number" id="og-m-dot" class="og-fi" min="0" value="' + (c && plan(c) != null ? plan(c) : (c || pre ? '' : 1)) + '">'
                + (c ? '<p class="og-fnota">Hoy hay ' + real(c) + (real(c) === 1 ? ' persona' : ' personas') + ' en el cargo.</p>' : ''), 'og-m-dot')
            + campo('Área / Proceso', '<select id="og-m-area" class="og-fi">' + opcionesArea(c ? c.area_id : null) + '</select>', 'og-m-area') + '</div>'
            + '<div class="og-f2">' + campo('Empresa a la que atiende', selEmp + dudaEmp, 'og-m-emp') + campo('Color del cuadro', selTono, 'og-m-tono') + '</div>'
            + jornada
            + texto('og-m-mision', 'Misión y Propósito del Cargo', c ? c.mision : '')
            + texto('og-m-funciones', 'Funciones y Responsabilidades Principales del Cargo', c ? lista(c.funciones) : '', ' style="min-height:120px;" placeholder="Una función por línea..."')
            + texto('og-m-requisitos', 'Requisitos, Educación y Licencias Críticas', c ? c.requisitos : '')
            + texto('og-m-seguridad', E('Seguridad, EPP y Prevención de Riesgos (D.S. 594 & Ley 20.949)'), c ? c.seguridad : '')
            + texto('og-m-indicadores', 'Indicadores Clave de Desempeño (KPIs)', c ? lista(c.indicadores) : '', ' placeholder="Un KPI por línea..."')
            + '<div class="og-modal-pie" id="og-m-pie">'
            + (c ? '<button type="button" class="og-btn og-btn-danger og-btn-sm" data-eliminar="' + c.id + '" data-subs="' + subs + '">🗑️ Eliminar Este Cargo</button>'
                : (pre ? '<button type="button" class="og-btn og-btn-outline og-btn-sm" data-ver-fuera>‹ Volver a la lista</button>' : '<span></span>'))
            + '<div><button type="button" class="og-btn og-btn-outline" data-cerrar>Cancelar</button><button type="button" class="og-btn og-btn-primary" id="og-m-guardar" data-guardar="' + (c ? c.id : '') + '">Guardar Cambios</button></div></div>';
        $('og-modal').hidden = false;
        if (pre) {
            // El cargo y el área exactos de esa fila (un cargo puede estar fuera en más de un área)
            const k = D.cargos.find(x => x.id === pre.cargo_id), tit = $('og-m-titulo');
            $('og-m-cargo').value = String(pre.cargo_id);
            $('og-m-area').value = pre.area_id == null ? '' : String(pre.area_id);
            if (k) { tit.value = titular(k.nombre); tit.dataset.auto = '1'; }
        }
        const primero = $(c ? 'og-m-titulo' : (pre ? 'og-m-jefe' : 'og-m-cargo'));
        if (primero) primero.focus();
    }
    function cerrarVentana() { $('og-modal').hidden = true; $('og-modal-card').innerHTML = ''; }
    function errorVentana(texto) { const b = $('og-m-error'); if (b) { b.innerHTML = '<p class="og-error-modal">' + E(texto) + '</p>'; b.scrollIntoView({ block: 'nearest' }); } }
    function datosVentana() {
        const v = idc => ($(idc) || {}).value;
        const emp = v('og-m-emp') || '', dot = (v('og-m-dot') || '').trim(), ar = v('og-m-area'), jefe = v('og-m-jefe');
        return {
            titulo: (v('og-m-titulo') || '').trim(), padre_id: jefe && jefe !== 'elegir' ? +jefe : null, dotacion_planificada: dot === '' ? null : +dot,
            area_id: ar ? +ar : null, compartido: emp === 'comp', empresa_id: emp && emp !== 'comp' ? +emp.slice(1) : null, tono: v('og-m-tono') || null,
            mision: v('og-m-mision') || '', funciones: v('og-m-funciones') || '', requisitos: v('og-m-requisitos') || '',
            seguridad: v('og-m-seguridad') || '', indicadores: v('og-m-indicadores') || ''
        };
    }
    async function guardarVentana(id) {
        const datos = datosVentana(), boton = $('og-m-guardar');
        if (!datos.titulo) { errorVentana('El nombre del cargo es obligatorio.'); return; }
        if (($('og-m-jefe') || {}).value === 'elegir') { errorVentana('Elija de quién depende el cargo (o «Nivel Raíz / Sin Jefe»).'); return; }
        if (($('og-m-emp') || {}).value === '') { errorVentana('Elija a qué empresa atiende el cargo, o «' + nombreComp() + '».'); return; }
        if (datos.dotacion_planificada != null && (isNaN(datos.dotacion_planificada) || datos.dotacion_planificada < 0)) { errorVentana('La cantidad no puede ser negativa.'); return; }
        boton.disabled = true;
        try {
            if (id) {
                await api('/cuadros/' + id + '/', { method: 'PUT', body: datos });
                recien = id;
            } else {
                const cargo = ($('og-m-cargo') || {}).value;
                if (!cargo) { errorVentana('Elija el cargo del sistema.'); boton.disabled = false; return; }
                const r = await api('/cuadros/', { method: 'POST', body: Object.assign({ cargo_id: +cargo }, datos) });
                recien = r.id; activo = r.id;
            }
        } catch (e) { errorVentana(e.message); boton.disabled = false; return; }
        const nuevo = recien;
        cerrarVentana();
        aviso('Cargo guardado exitosamente');
        await cargar(); todo();
        if (nuevo) setTimeout(() => irACuadro(nuevo), 60);
    }
    function pedirEliminar(id, subs) {
        const c = N[id], jefe = N[c.padre_id];
        const pase = subs ? 'Los ' + subs + ' cargos que dependen de él pasan a depender de «' + (jefe ? jefe.titulo : 'nadie') + '». ' : '';
        $('og-m-pie').innerHTML = '<div class="og-confirmar">¿Seguro que quiere eliminar el cargo «' + E(c.titulo) + '» del organigrama? ' + E(pase)
            + 'Sus personas quedan fuera del organigrama y se pueden volver a agregar.'
            + '<div><button type="button" class="og-btn og-btn-danger og-btn-sm" data-eliminar-si="' + id + '">Sí, eliminar</button>'
            + '<button type="button" class="og-btn og-btn-outline og-btn-sm" data-cerrar>Cancelar</button></div></div>';
    }

    // ---------- Cambios rápidos (en el cuadro y en la tabla) ----------
    function guardarDotacion(id, valor) {
        clearTimeout(esperaDot[id]);
        esperaDot[id] = setTimeout(() => {
            delete esperaDot[id];
            hacer(api('/cuadros/' + id + '/', { method: 'PUT', body: { dotacion_planificada: valor } }), 'Dotación de «' + N[id].titulo + '»: ' + (valor == null ? 'sin planificar' : valor));
        }, 600);
    }
    function pasoDotacion(id, paso) {
        const c = N[id];
        const base = plan(c) == null ? real(c) : plan(c);
        c.dotacion_planificada = Math.max(0, base + paso);
        document.querySelectorAll('[data-dotnum="' + id + '"]').forEach(i => { i.value = c.dotacion_planificada; });
        guardarDotacion(id, c.dotacion_planificada);
    }
    function cambiarJefe(id, valor) {
        const c = N[id], nuevo = valor === '' ? null : +valor;
        if (nuevo === c.padre_id) return;
        if (nuevo != null && (nuevo === id || desciende(nuevo, id))) { aviso('No puedes asignar esta dependencia porque generaría una referencia circular.', true); todo(); return; }
        const jefe = nuevo != null ? N[nuevo].titulo : 'Nivel Raíz';
        hacer(api('/cuadros/' + id + '/', { method: 'PUT', body: { padre_id: nuevo } }), 'Dependencia actualizada: «' + c.titulo + '» ahora reporta a «' + jefe + '»');
    }
    function renombrar(id, texto) {
        const c = N[id], t = String(texto || '').replace(/\s+/g, ' ').trim();
        if (!c || t === c.titulo) return;
        if (!t) { aviso('El nombre del cargo no puede quedar vacío.', true); todo(); return; }
        hacer(api('/cuadros/' + id + '/', { method: 'PUT', body: { titulo: t } }), 'Nombre actualizado: «' + t + '»');
    }
    function guardarCaja(el) {
        const id = +el.dataset.id, nombre = el.dataset.caja, c = N[id];
        if (!c || el.classList.contains('og-vacia')) return;
        const lista = nombre === 'funciones' || nombre === 'indicadores';
        const texto = el.innerText.replace(/ /g, ' ');
        const valor = lista ? texto.split('\n').map(l => l.replace(/^\s*•\s*/, '').trim()).filter(Boolean) : texto.trim();
        const antes = lista ? (c[nombre] || []) : (c[nombre] || '');
        if (JSON.stringify(valor) === JSON.stringify(antes)) return;
        const dicho = { mision: 'Misión actualizada', funciones: 'Funciones actualizadas', requisitos: 'Requisitos actualizados', seguridad: 'Protocolos de seguridad actualizados', indicadores: 'Indicadores actualizados' }[nombre];
        const cuerpo = {}; cuerpo[nombre] = valor;
        hacer(api('/cuadros/' + id + '/', { method: 'PUT', body: cuerpo }), dicho);
    }

    // ---------- Arrastrar un cuadro desde su cabecera ----------
    function alBajar(e) {
        const asa = e.target.closest('[data-asa]');
        if (!asa || !puedeEditar() || (e.pointerType === 'mouse' && e.button !== 0)) return;
        const c = N[+asa.dataset.asa], card = $('og-card-' + c.id);
        e.preventDefault();
        arrastre = { id: c.id, card: card, x0: e.clientX, y0: e.clientY, cx: c.x, cy: c.y, movio: false, raf: 0 };
        card.classList.add('og-arrastrando');
        try { asa.setPointerCapture(e.pointerId); } catch (err) { /* sin captura igual funciona */ }
    }
    function alMover(e) {
        if (!arrastre) return;
        e.preventDefault();
        const dx = (e.clientX - arrastre.x0) / zoom, dy = (e.clientY - arrastre.y0) / zoom;
        if (Math.abs(dx) + Math.abs(dy) > 2) arrastre.movio = true;
        const c = N[arrastre.id];
        c.x = Math.max(5, arrastre.cx + dx); c.y = Math.max(5, arrastre.cy + dy);
        arrastre.card.style.left = c.x + 'px'; arrastre.card.style.top = c.y + 'px';
        if (!arrastre.raf) arrastre.raf = requestAnimationFrame(() => { if (arrastre) arrastre.raf = 0; tamano(); lineas(); });
    }
    async function alSoltar() {
        if (!arrastre) return;
        const a = arrastre;
        arrastre = null;
        a.card.classList.remove('og-arrastrando');
        tamano(); lineas();
        if (!a.movio) return;
        const c = N[a.id];
        c.x = Math.round(c.x); c.y = Math.round(c.y);
        try { await api('/lugares/', { method: 'PUT', body: [{ id: c.id, x: c.x, y: c.y }] }); }
        catch (err) { aviso(err.message, true); await cargar(); todo(); }
    }

    // ---------- Descargar una copia del organigrama como está ----------
    function estilosDelModulo() {
        const out = [];
        Array.from(document.styleSheets).forEach(h => {
            let reglas = null;
            try { reglas = h.cssRules; } catch (e) { reglas = null; }
            if (!reglas) return;
            Array.from(reglas).forEach(r => { const t = r.cssText || ''; if (t.indexOf('og-') >= 0 || t.indexOf('#page-organigrama') >= 0) out.push(t); });
        });
        return out.join('\n');
    }
    function descargar() {
        if (!D) return;
        const escena = $('og-stage').cloneNode(true);
        escena.style.transform = 'none'; escena.style.position = 'relative';
        escena.querySelectorAll('select').forEach(s => {
            const t = document.createElement('div');
            t.className = 'og-jefe-txt';
            t.textContent = s.options[s.selectedIndex] ? s.options[s.selectedIndex].text : '';
            s.replaceWith(t);
        });
        escena.querySelectorAll('.og-stepper').forEach(s => {
            const i = s.querySelector('input'), t = document.createElement('span');
            t.className = 'og-step-fijo'; t.textContent = i && i.value !== '' ? i.value : '—';
            s.replaceWith(t);
        });
        escena.querySelectorAll('.og-mover, .og-b-editar').forEach(x => x.remove());
        escena.querySelectorAll('.og-b-ficha').forEach(x => x.remove());
        escena.querySelectorAll('[contenteditable]').forEach(x => x.removeAttribute('contenteditable'));
        escena.querySelectorAll('.og-card').forEach(x => x.classList.remove('og-editable', 'og-recien', 'og-arrastrando'));
        const cab = document.querySelector('#og-raiz .og-cab').cloneNode(true);
        const boton = cab.querySelector('#og-descargar');
        if (boton) boton.remove();
        const doc = '<!DOCTYPE html>\n<html lang="es"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0">'
            + '<title>' + E($('og-titulo').textContent) + '</title><style>' + estilosDelModulo()
            + '\nbody{margin:0;background:#f1f5f9} .og{border-radius:0;border:0} .og-lienzo{height:auto!important;min-height:0;overflow:auto}</style></head><body>'
            + '<div id="page-organigrama"><div class="og">' + cab.outerHTML + '<div class="og-main">' + $('og-metricas').outerHTML
            + '<div class="og-lienzo-panel"><div class="og-lienzo">' + escena.outerHTML + '</div></div></div></div></div></body></html>';
        const url = URL.createObjectURL(new Blob([doc], { type: 'text/html;charset=utf-8' }));
        const a = document.createElement('a');
        a.href = url; a.download = 'organigrama_' + String(D.fecha || '').replace(/[^0-9-]/g, '') + '.html';
        document.body.appendChild(a); a.click(); document.body.removeChild(a);
        setTimeout(() => URL.revokeObjectURL(url), 1000);
        aviso('Descargado: el organigrama tal como está hoy');
    }

    // ---------- Eventos ----------
    function enlazar() {
        // La ventana y el aviso van colgados del <body>: así ningún contenedor de la página los recorta
        document.body.appendChild($('og-modal'));
        document.body.appendChild($('og-toast'));
        const zonas = [$('og-raiz'), $('og-modal')];
        const en = (tipo, fn) => zonas.forEach(z => z.addEventListener(tipo, fn));
        en('click', e => {
            const t = e.target.closest('button');
            if (!t) return;
            if (t.dataset.tab) { cambiarTab(t.dataset.tab); return; }
            if (t.id === 'og-z-menos') { ponerZoom(zoom - 0.1); return; }
            if (t.id === 'og-z-mas') { ponerZoom(zoom + 0.1); return; }
            if (t.id === 'og-z-todo') { verTodo(); return; }
            if (t.id === 'og-descargar') { descargar(); return; }
            if (t.id === 'og-alinear') {
                t.disabled = true;
                hacer(api('/auto-alinear/', { method: 'POST' }), 'Jerarquía auto-alineada y centrada').then(() => { t.disabled = false; verTodo(); });
                return;
            }
            if (t.dataset.verFuera !== undefined) { abrirFuera(); return; }
            if (t.dataset.ubicarCargo) {
                abrirVentana(null, { cargo_id: +t.dataset.ubicarCargo, area_id: t.dataset.ubicarArea === '' ? null : +t.dataset.ubicarArea });
                return;
            }
            if (t.classList.contains('og-agregar')) { abrirVentana(null); return; }
            if (t.dataset.paso) { pasoDotacion(+t.dataset.id, +t.dataset.paso); return; }
            if (t.dataset.editar) { abrirVentana(+t.dataset.editar); return; }
            if (t.dataset.ficha) { verFicha(+t.dataset.ficha); return; }
            if (t.dataset.jd) { activo = +t.dataset.jd; jdLista(); jdDetalle(); return; }
            if (t.dataset.cerrar !== undefined) { cerrarVentana(); return; }
            if (t.dataset.guardar !== undefined) { guardarVentana(t.dataset.guardar ? +t.dataset.guardar : null); return; }
            if (t.dataset.eliminar) { pedirEliminar(+t.dataset.eliminar, +t.dataset.subs); return; }
            if (t.dataset.eliminarSi) {
                const id = +t.dataset.eliminarSi, tit = N[id].titulo;
                cerrarVentana();
                hacer(api('/cuadros/' + id + '/', { method: 'DELETE' }), 'Cargo eliminado: «' + tit + '»');
                return;
            }
            if (t.dataset.confirmar) {
                const id = +$('og-m-guardar').dataset.guardar, que = t.dataset.confirmar;
                api('/cuadros/' + id + '/confirmar/', { method: 'POST', body: { que: que } }).then(() => {
                    const nota = $(que === 'empresa' ? 'og-m-duda-emp' : 'og-m-duda-dep');
                    if (nota) nota.remove();
                    aviso(que === 'empresa' ? 'Empresa confirmada' : 'Confirmado de quién depende');
                    return cargar().then(todo);
                }).catch(err => errorVentana(err.message));
            }
        });
        en('change', e => {
            const t = e.target;
            if (t.dataset.jefe) { cambiarJefe(+t.dataset.jefe, t.value); return; }
            if (t.dataset.dotnum) {
                const v = t.value.trim(), n = v === '' ? null : Math.max(0, parseInt(v, 10) || 0);
                N[+t.dataset.dotnum].dotacion_planificada = n;
                guardarDotacion(+t.dataset.dotnum, n);
                return;
            }
            if (t.dataset.titTabla) { renombrar(+t.dataset.titTabla, t.value); return; }
            if (t.dataset.area) {
                const id = +t.dataset.area, v = t.value === '' ? null : +t.value;
                hacer(api('/cuadros/' + id + '/', { method: 'PUT', body: { area_id: v } }), 'Área actualizada');
                return;
            }
            if (t.id === 'og-m-cargo') {
                const f = D.fuera.find(x => x.cargo_id === +t.value), k = D.cargos.find(x => x.id === +t.value);
                if (f && $('og-m-area')) $('og-m-area').value = f.area_id == null ? '' : String(f.area_id);
                const tit = $('og-m-titulo');
                if (k && tit && (!tit.value || tit.dataset.auto === '1')) { tit.value = titular(k.nombre); tit.dataset.auto = '1'; }
            }
        });
        en('input', e => {
            if (e.target.id === 'og-jd-filtro') jdLista();
            if (e.target.id === 'og-m-titulo') e.target.dataset.auto = '';
        });
        en('keydown', e => {
            const t = e.target;
            if (t.dataset && t.dataset.titulo && e.key === 'Enter') { e.preventDefault(); t.blur(); }
            if (t.dataset && t.dataset.titulo && e.key === 'Escape') { t.textContent = N[+t.dataset.titulo].titulo; t.blur(); }
            if (t.dataset && t.dataset.titTabla && e.key === 'Enter') t.blur();
        });
        en('focusin', e => {
            const t = e.target;
            if (t.dataset && t.dataset.caja && t.classList.contains('og-vacia')) { t.textContent = ''; t.classList.remove('og-vacia'); }
        });
        en('focusout', e => {
            const t = e.target;
            if (t.dataset && t.dataset.titulo) { renombrar(+t.dataset.titulo, t.textContent); return; }
            if (t.dataset && t.dataset.caja) {
                if (!t.innerText.trim()) {
                    const c = N[+t.dataset.id], lista = t.dataset.caja === 'funciones' || t.dataset.caja === 'indicadores';
                    const habia = lista ? (c[t.dataset.caja] || []).length : !!c[t.dataset.caja];
                    if (habia) { guardarCaja(t); return; }
                    jdDetalle(); return;
                }
                guardarCaja(t);
            }
        });
        en('paste', e => {
            const t = e.target.closest && e.target.closest('[contenteditable="true"]');
            if (!t) return;
            e.preventDefault();
            const texto = (e.clipboardData || window.clipboardData).getData('text/plain');
            document.execCommand('insertText', false, t.dataset.titulo ? texto.replace(/\s+/g, ' ') : texto);
        });
        $('og-nodos').addEventListener('pointerdown', alBajar);
        window.addEventListener('pointermove', alMover, { passive: false });
        window.addEventListener('pointerup', alSoltar);
        window.addEventListener('pointercancel', alSoltar);
        window.addEventListener('resize', () => { const p = $('page-organigrama'); if (p && p.classList.contains('active')) altoLienzo(); });
        document.addEventListener('keydown', e => { if (e.key === 'Escape' && !$('og-modal').hidden) cerrarVentana(); });
    }

    async function init() {
        if (!iniciado) { enlazar(); iniciado = true; }
        $('og-cargando').hidden = false;
        $('og-cargando').textContent = 'Cargando el organigrama…';
        try {
            await cargar();
            $('og-cargando').hidden = true;
            todo();
            setTimeout(() => { altoLienzo(); if (primera) { verTodo(); primera = false; } }, 50);
            if (pendienteFuera) { pendienteFuera = false; abrirFuera(); }
        } catch (e) {
            $('og-cargando').textContent = e.message;
        }
    }
    // Desde la campana: ir al organigrama y abrir la lista de los cargos que están fuera
    function verFuera() {
        // Si ya se está en el organigrama, cambiar de página no hace nada: se pone al día y se abre aquí mismo
        const pagina = $('page-organigrama');
        if (iniciado && D && pagina && pagina.classList.contains('active')) {
            cargar().then(() => { todo(); abrirFuera(); }).catch(e => aviso(e.message, true));
            return;
        }
        pendienteFuera = true;
        if (typeof switchPage === 'function') switchPage('organigrama'); else init();
    }

    return { init: init, verFuera: verFuera };
})();

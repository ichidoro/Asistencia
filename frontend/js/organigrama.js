// Organigrama (02-12-2026): la maqueta aprobada por la persona dueña, con los datos de la base.
// El árbol se dibuja solo: los cargos cuyos subordinados no tienen a nadie más abajo van «compactos» (en lista con
// sangría); si los subordinados de un cargo son de empresas distintas, cada empresa va en su zona (y los compartidos
// al medio). La dotación real, las personas y su horario vienen de las fichas de los trabajadores.
// Con «organigrama.editar»: cambiar de quién depende (botón «Cambiar» o arrastrando un cuadro sobre otro), confirmar
// lo que está «por confirmar», elegir la empresa, mover antes o después entre sus pares, editar la ficha, ubicar los
// cargos que están fuera y quitar un cuadro sin subordinados. Cada cambio queda registrado con quién y cuándo.
const OrganigramaModule = (function () {
    'use strict';
    const API = '/api/organigrama';
    const W = 204, H = 84, HP = 74, IND = 18, GAPP = 8, HG = 28, VG = 46, VGP = 18, MARGEN = 28, POR_COL = 6,
        ZG = 40, ZET = 34, ZPAD = 16, GAP_RAIZ = 60;

    let D = null, N = {}, sel = null, vista = null, zoom = 1, pos = {}, lineas = [], zonas = [], tam = { w: 0, h: 0 };
    let aviso = null, recien = null, cambioPendiente = null, iniciado = false;
    const memo = {};
    const $ = id => document.getElementById(id);
    const E = s => window.Ayuda.esc(s);
    const puedeEditar = () => typeof AuthService !== 'undefined' && AuthService.hasPermission('organigrama.editar');

    // ---------- Datos ----------
    async function api(url, opciones) {
        const o = Object.assign({ headers: {} }, opciones || {});
        o.headers = Object.assign({ 'Authorization': 'Bearer ' + localStorage.getItem('access_token') }, o.headers);
        if (o.body && typeof o.body !== 'string') { o.body = JSON.stringify(o.body); o.headers['Content-Type'] = 'application/json'; }
        const r = await fetch(API + url, o);
        let cuerpo = null;
        try { cuerpo = await r.json(); } catch (e) { cuerpo = null; }
        if (!r.ok) throw new Error((cuerpo && cuerpo.detail) || 'No se pudo completar (error ' + r.status + ').');
        return cuerpo;
    }
    async function cargar() {
        D = await api('/');
        N = {}; D.cuadros.forEach(c => { N[c.id] = c; });
        if (sel && !N[sel]) sel = null;
        if (vista && !N[vista]) vista = null;
    }
    const hijos = id => D.cuadros.filter(c => c.padre_id === id).sort((a, b) => (a.orden - b.orden) || (a.id - b.id));
    const raices = () => D.cuadros.filter(c => c.padre_id == null || !N[c.padre_id]).sort((a, b) => (a.orden - b.orden) || (a.id - b.id));
    const esHoja = id => hijos(id).length === 0;
    const desciende = (a, b) => { let c = N[a], n = 0; while (c && c.padre_id != null && n++ < 500) { if (c.padre_id === b) return true; c = N[c.padre_id]; } return false; };
    const real = c => c.personas.length;
    const claveEmp = c => c.compartido ? 'comp' : 'e' + c.empresa_id;
    const idxEmp = id => Math.max(0, D.empresas.findIndex(e => e.id === id)) % 3;
    const nombreComp = () => D.empresas.length === 2 ? 'Ambas empresas' : 'Todas las empresas';
    const nombreEmp = c => c.compartido ? nombreComp().toLowerCase() : ((D.empresas.find(e => e.id === c.empresa_id) || {}).nombre || 'sin empresa');
    function nombreCorto(n) {
        const p = String(n || '').trim().split(/\s+/).filter(Boolean);
        const cap = t => t.charAt(0) + t.slice(1).toLowerCase();
        if (!p.length) return '';
        return p.length >= 3 ? cap(p[2]) + ' ' + cap(p[0]) : p.length === 2 ? cap(p[1]) + ' ' + cap(p[0]) : cap(p[0]);
    }
    function titular(t) {
        const menores = { y: 1, de: 1, del: 1, la: 1, las: 1, el: 1, los: 1, a: 1, en: 1 };
        return String(t || '').toLowerCase().split(/\s+/).map((w, i) => (i > 0 && menores[w]) ? w : w.charAt(0).toUpperCase() + w.slice(1)).join(' ');
    }
    function fechaHora(f) {
        const m = /^(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2})/.exec(String(f || ''));
        return m ? `${m[3]}-${m[2]}-${m[1]} ${m[4]}:${m[5]}` : String(f || '');
    }

    // ---------- Disposición ----------
    const esCompacto = id => { const hs = hijos(id); return hs.length > 0 && hs.every(c => hijos(c.id).every(g => esHoja(g.id))); };
    const grupoDe = id => [{ id: id, nivel: 1 }].concat(hijos(id).map(g => ({ id: g.id, nivel: 2 })));
    function repartir(grupos) {
        const total = grupos.reduce((a, g) => a + g.length, 0), k = Math.max(1, Math.ceil(total / POR_COL)), meta = Math.ceil(total / k);
        const cols = [[]]; let n = 0;
        grupos.forEach(g => { if (n > 0 && n + g.length > meta && cols.length < k) { cols.push([]); n = 0; } cols[cols.length - 1].push(...g); n += g.length; });
        return cols;
    }
    const altoCol = items => items.length * HP + (items.length - 1) * GAPP;
    function filaDe(ids) {
        const ramas = ids.filter(i => !esHoja(i));
        const listas = ids.filter(esHoja).length ? repartir(ids.filter(esHoja).map(i => [{ id: i, nivel: 1 }])) : [];
        const cols = ramas.map(r => ({ id: r, w: medir(r).w, h: medir(r).h })).concat(listas.map(c => ({ lista: c, w: W, h: altoCol(c) })));
        return { cols: cols, w: cols.reduce((a, c) => a + c.w, 0) + HG * (cols.length - 1), h: Math.max(...cols.map(c => c.h)) };
    }
    function ordenZonas(claves) {
        // Primera empresa a la izquierda, los compartidos al medio y el resto a la derecha
        const emps = D.empresas.map(e => 'e' + e.id).filter(k => claves.has(k));
        const sinEmp = [...claves].filter(k => k !== 'comp' && !emps.includes(k));
        const todas = emps.concat(sinEmp);
        if (!claves.has('comp')) return todas;
        return todas.slice(0, 1).concat(['comp'], todas.slice(1));
    }
    function medir(id) {
        if (memo[id]) return memo[id];
        const hs = hijos(id);
        let m;
        if (!hs.length) m = { w: W, h: H, modo: 'hoja' };
        else {
            const claves = new Set(hs.map(claveEmp));
            if (claves.size > 1) {
                const grupos = ordenZonas(claves).map(k => ({ clave: k, fila: filaDe(hs.filter(h => claveEmp(h) === k).map(h => h.id)) }));
                const ancho = grupos.reduce((a, g) => a + g.fila.w + 2 * ZPAD, 0) + ZG * (grupos.length - 1);
                m = { modo: 'zonas', grupos: grupos, w: Math.max(W, ancho), h: H + VG + ZET + Math.max(...grupos.map(g => g.fila.h)) + ZPAD };
            } else if (esCompacto(id)) {
                const cols = repartir(hs.map(c => grupoDe(c.id))), k = cols.length;
                m = { modo: 'compacto', cols: cols, w: Math.max(W, k * W + (k - 1) * HG), h: H + (k > 1 ? VG : VGP) + Math.max(...cols.map(altoCol)) };
            } else {
                const f = filaDe(hs.map(h => h.id));
                m = { modo: 'ramas', fila: f, w: Math.max(W, f.w), h: H + VG + f.h };
            }
        }
        return (memo[id] = m);
    }
    function codo(x1, y1, x2, y2, my) {
        const r = Math.min(8, Math.abs(x2 - x1) / 2, Math.abs(my - y1), Math.abs(y2 - my));
        if (Math.abs(x2 - x1) < 1) return `M${x1} ${y1}V${y2}`;
        const s = x2 > x1 ? 1 : -1;
        return `M${x1} ${y1}V${my - r}Q${x1} ${my} ${x1 + s * r} ${my}H${x2 - s * r}Q${x2} ${my} ${x2} ${my + r}V${y2}`;
    }
    const linea = (d, id) => lineas.push({ d: d, duda: !!N[id].dependencia_por_confirmar });
    function riel(x, y1, ids, ys, xFin) {
        const ult = ys[ys.length - 1];
        lineas.push({ d: `M${x} ${y1}V${ult - 6}Q${x} ${ult} ${x + 6} ${ult}H${xFin}`, duda: !!N[ids[ids.length - 1]].dependencia_por_confirmar });
        ids.slice(0, -1).forEach((id, i) => linea(`M${x} ${ys[i]}H${xFin}`, id));
    }
    function lista(items, colX, rielY, y0) {
        let y = y0, ultimo1 = null, h2 = [];
        const n1 = [];
        const cerrar = () => { if (ultimo1 && h2.length) { const p = pos[ultimo1]; riel(p.x + IND / 2, p.y + p.h, h2.map(x => x.id), h2.map(x => x.y), p.x + IND); } h2 = []; };
        items.forEach(it => {
            const ind = IND * it.nivel;
            pos[it.id] = { x: colX + ind, y: y, w: W - ind, h: HP, pila: true };
            if (it.nivel === 1) { cerrar(); ultimo1 = it.id; n1.push({ id: it.id, y: y + HP / 2 }); } else h2.push({ id: it.id, y: y + HP / 2 });
            y += HP + GAPP;
        });
        cerrar();
        riel(colX + IND / 2, rielY, n1.map(x => x.id), n1.map(x => x.y), colX + IND);
    }
    function colocarFila(f, left, yHijos, px, top) {
        let cx = left;
        const my = top + H + VG / 2;
        f.cols.forEach(c => {
            if (c.lista) {
                const rx = cx + IND / 2;
                linea(codo(px, top + H, rx, yHijos - 2, my), c.lista[0].id);
                lista(c.lista, cx, yHijos - 2, yHijos);
            } else {
                colocar(c.id, cx, yHijos);
                linea(codo(px, top + H, pos[c.id].x + W / 2, yHijos, my), c.id);
            }
            cx += c.w + HG;
        });
    }
    function colocar(id, left, top) {
        const m = medir(id);
        const x = left + (m.w - W) / 2, px = x + W / 2;
        pos[id] = { x: x, y: top, w: W, h: H };
        if (m.modo === 'hoja') return;
        if (m.modo === 'compacto' && m.cols.length === 1) { lista(m.cols[0], x, top + H, top + H + VGP); return; }
        if (m.modo === 'compacto') {
            const f = { cols: m.cols.map(c => ({ lista: c, w: W })) };
            const fw = f.cols.length * W + (f.cols.length - 1) * HG;
            colocarFila(f, left + (m.w - fw) / 2, top + H + VG, px, top); return;
        }
        if (m.modo === 'ramas') { colocarFila(m.fila, left + (m.w - m.fila.w) / 2, top + H + VG, px, top); return; }
        const ancho = m.grupos.reduce((a, g) => a + g.fila.w + 2 * ZPAD, 0) + ZG * (m.grupos.length - 1);
        let zx = left + (m.w - ancho) / 2;
        const zy = top + H + VG - 12, yHijos = top + H + VG + ZET;
        m.grupos.forEach(g => {
            const antes = new Set(Object.keys(pos));
            colocarFila(g.fila, zx + ZPAD, yHijos, px, top);
            const nuevos = Object.keys(pos).filter(k => !antes.has(k));
            const fondo = Math.max(...nuevos.map(k => pos[k].y + pos[k].h));
            const emp = g.clave === 'comp' ? null : D.empresas.find(e => 'e' + e.id === g.clave);
            zonas.push({ cls: g.clave === 'comp' ? 'og-comp' : 'og-e' + (emp ? idxEmp(emp.id) : 2), nombre: g.clave === 'comp' ? nombreComp() : (emp ? emp.nombre : 'Sin empresa'),
                x: zx, y: zy, w: g.fila.w + 2 * ZPAD, h: fondo - zy + ZPAD, gente: nuevos.reduce((a, k) => a + real(N[k]), 0) });
            zx += g.fila.w + 2 * ZPAD + ZG;
        });
    }

    // ---------- Dibujo ----------
    function pips(c) {
        const r = real(c), p = c.dotacion_planificada == null ? r : c.dotacion_planificada, out = [];
        for (let i = 0; i < Math.max(r, p); i++) out.push(i < Math.min(r, p) ? 'og-pip' : (i < p ? 'og-pip og-vac' : 'og-pip og-mas'));
        return '<span class="og-pips" aria-hidden="true">' + out.map(k => `<i class="${k}"></i>`).join('') + '</span>';
    }
    function estado(c) {
        if (c.dotacion_planificada == null) return '';
        const d = real(c) - c.dotacion_planificada;
        if (d < 0) return `<span class="og-etq og-falta">falta ${-d}</span>`;
        if (d > 0) return `<span class="og-etq og-sobra">${d} más</span>`;
        return '';
    }
    function pie(c) {
        const r = real(c), p = c.dotacion_planificada, conNombre = c.personas.every(x => x.nombre);
        if (r > 0 && r <= 2 && conNombre && (p == null || p <= 2)) return pips(c) + `<span class="og-n-ini">${E(c.personas.map(x => nombreCorto(x.nombre)).join(' · '))}</span>` + estado(c);
        if (p == null) return pips(c) + `<span class="og-n-num">${r} <span class="og-de">${r === 1 ? 'persona' : 'personas'}</span></span>`;
        return pips(c) + `<span class="og-n-num">${r} <span class="og-de">de ${p}</span></span>` + estado(c);
    }
    function marcaEmpresa(c) {
        if (c.compartido) {
            const puntos = D.empresas.slice(0, 3).map(e => '<i class="og-e' + idxEmp(e.id) + '"></i>').join('');
            return `<span class="og-n-emp" title="Atiende a ${E(nombreComp().toLowerCase())}">${puntos}</span>`;
        }
        const padre = c.padre_id != null && N[c.padre_id];
        if (padre && claveEmp(padre) !== claveEmp(c) && c.empresa_id != null) return `<span class="og-n-emp" title="${E(nombreEmp(c))}"><i class="og-e${idxEmp(c.empresa_id)}"></i></span>`;
        return '';
    }
    function dibujar() {
        pos = {}; lineas = []; zonas = []; Object.keys(memo).forEach(k => delete memo[k]);
        const rs = vista ? [N[vista]] : raices();
        let x = MARGEN, alto = 0;
        rs.forEach(r => { const m = medir(r.id); colocar(r.id, x, MARGEN); x += m.w + GAP_RAIZ; alto = Math.max(alto, m.h); });
        tam = { w: Math.max(W, x - GAP_RAIZ) + MARGEN, h: alto + 2 * MARGEN };
        const svg = $('og-lineas');
        svg.setAttribute('width', tam.w); svg.setAttribute('height', tam.h);
        svg.innerHTML = lineas.map(l => `<path d="${l.d}"${l.duda ? ' class="og-duda"' : ''}></path>`).join('');
        $('og-zonas').innerHTML = zonas.map(z => `<div class="og-zona ${z.cls}" style="left:${z.x}px;top:${z.y}px;width:${z.w}px;height:${z.h}px">
            <div class="og-zona-et">${E(z.nombre)}<small>${z.gente} ${z.gente === 1 ? 'persona' : 'personas'}</small></div></div>`).join('');
        const ids = new Set(rs.map(r => r.id));
        $('og-nodos').innerHTML = Object.keys(pos).map(k => {
            const c = N[k], p = pos[k];
            const cls = ['og-nodo', p.pila ? 'og-pila' : '', ids.has(c.id) ? 'og-raiz' : '', c.id === sel ? 'og-sel' : '', c.id === recien ? 'og-recien' : ''].join(' ');
            return `<button type="button" class="${cls}" data-id="${c.id}" style="left:${p.x}px;top:${p.y}px;width:${p.w}px;height:${p.h}px"
                aria-label="${E(c.titulo)}: ${real(c)} personas">${marcaEmpresa(c)}<span class="og-n-tit">${E(c.titulo)}</span><span class="og-n-pie">${pie(c)}</span></button>`;
        }).join('');
        recien = null;
        aplicarZoom();
        dibujarRuta();
        $('og-sub').textContent = `${D.cuadros.length} cargos · ${D.cuadros.reduce((a, c) => a + real(c), 0)} personas activas al ${D.fecha}`;
    }
    function dibujarRuta() {
        if (!vista) { $('og-ruta').innerHTML = '<b>Todo el organigrama</b>'; return; }
        const cadena = []; let c = N[vista];
        while (c) { cadena.unshift(c); c = c.padre_id != null ? N[c.padre_id] : null; }
        $('og-ruta').innerHTML = '<button type="button" data-ver="">Todo</button>' + cadena.map((x, i) => '<span aria-hidden="true">›</span>'
            + (i === cadena.length - 1 ? `<b>${E(x.titulo)}</b>` : `<button type="button" data-ver="${x.id}">${E(x.titulo)}</button>`)).join('');
    }
    function aplicarZoom() {
        const e = $('og-escenario'), t = $('og-tamano');
        e.style.transform = `scale(${zoom})`; e.style.width = tam.w + 'px'; e.style.height = tam.h + 'px';
        t.style.width = tam.w * zoom + 'px'; t.style.height = tam.h * zoom + 'px';
        $('og-z-val').textContent = Math.round(zoom * 100) + ' %';
    }
    function ajustar() {
        const l = $('og-lienzo');
        zoom = Math.max(0.45, Math.min(1, (l.clientWidth - 8) / tam.w));
        aplicarZoom(); l.scrollTo({ left: 0, top: 0 });
    }

    // ---------- Ficha ----------
    function mensaje() {
        if (!aviso) return '';
        const m = `<p class="${aviso.error ? 'og-error' : 'og-hecho'}">${E(aviso.texto)}</p>`;
        aviso = null;
        return m;
    }
    function segEmpresa(c, attr, habilitado) {
        const ops = D.empresas.map(e => ({ v: 'e' + e.id, t: e.nombre })).concat([{ v: 'comp', t: D.empresas.length === 2 ? 'Ambas' : 'Todas' }]);
        const actual = c ? claveEmp(c) : (ops[0] || {}).v;
        const botones = ops.map(o => `<button type="button" ${attr}="${o.v}" aria-pressed="${o.v === actual}"${habilitado ? '' : ' disabled'}>${E(o.t)}</button>`).join('');
        return '<div class="og-seg" role="group" aria-label="Empresa">' + botones + '</div>';
    }
    function opcionesJefe(excluir, actual) {
        const ops = D.cuadros.filter(c => excluir == null || (c.id !== excluir && !desciende(c.id, excluir)))
            .slice().sort((a, b) => a.titulo.localeCompare(b.titulo, 'es'))
            .map(c => `<option value="${c.id}"${c.id === actual ? ' selected' : ''}>${E(c.titulo)} · ${E(titular(c.area || ''))}</option>`).join('');
        return `<option value=""${actual == null ? ' selected' : ''}>Nadie: primer nivel</option>` + ops;
    }
    function resumen() {
        const conPlan = D.cuadros.filter(c => c.dotacion_planificada != null);
        const plan = conPlan.reduce((a, c) => a + c.dotacion_planificada, 0), gente = D.cuadros.reduce((a, c) => a + real(c), 0);
        const distintos = conPlan.filter(c => real(c) !== c.dotacion_planificada);
        const dudas = D.cuadros.filter(c => c.dependencia_por_confirmar || c.empresa_por_confirmar);
        const porArea = {}; D.fuera.forEach((f, i) => { (porArea[f.area || 'Sin área'] = porArea[f.area || 'Sin área'] || []).push(i); });
        const ed = puedeEditar();
        // Cada pedazo se arma aparte: el minificador del servidor rompe una plantilla escrita dentro de otra
        const filaDuda = c => `<li><div class="og-linea"><button type="button" class="og-ir" data-ir="${c.id}">${E(c.titulo)}</button>`
            + `<span class="og-der">${[c.dependencia_por_confirmar ? 'de quién depende' : '', c.empresa_por_confirmar ? 'empresa' : ''].filter(Boolean).join(' y ')}</span></div></li>`;
        const bloqueDudas = dudas.length ? '<h3>Por confirmar</h3><ul class="og-filas">' + dudas.map(filaDuda).join('') + '</ul>' : '';
        const filaDistinto = c => `<li><div class="og-linea"><button type="button" class="og-ir" data-ir="${c.id}">${E(c.titulo)}</button>`
            + `<span class="og-der">${real(c)} de ${c.dotacion_planificada} ` + estado(c) + '</span></div></li>';
        const filasDistintos = distintos.map(filaDistinto).join('') || '<li>Todo calza.</li>';
        const filaFuera = i => {
            const f = D.fuera[i];
            const a22 = f.art22 ? '<span class="og-etq og-a22">Art. 22</span>' : '';
            const boton = ed ? `<button type="button" class="og-mini" data-ubicar="${i}">Ubicar</button>` : '';
            return `<li><div class="og-linea"><span>${E(titular(f.cargo))}</span><span class="og-der">${a22}${f.personas.length}${boton}</span></div><div id="og-ub-${i}"></div></li>`;
        };
        const bloqueFuera = Object.entries(porArea).map(([area, idx]) =>
            '<div class="og-grupo">' + E(titular(area)) + '</div><ul class="og-filas">' + idx.map(filaFuera).join('') + '</ul>').join('');
        const ayuda = ed ? ', corregir de quién depende o a qué empresa atiende. También puede arrastrar un cuadro sobre otro para cambiar su jefe' : '';
        const ayudaFuera = ed ? ' Con «Ubicar» elige de quién dependen y a qué empresa atienden.' : '';
        const totalFuera = D.fuera.reduce((a, f) => a + f.personas.length, 0);
        $('og-ficha').innerHTML = `
            <div class="og-ceja">Resumen</div>
            <h2>Organigrama</h2>
            <p>${D.cuadros.length} cargos, con ${gente} personas activas hoy.</p>
            <p class="og-nota">Elija un cuadro para ver su ficha${ayuda}.</p>
            ${mensaje()}
            ${bloqueDudas}
            <h3>Donde la dotación no calza</h3>
            <ul class="og-filas">${filasDistintos}</ul>
            <p class="og-nota">${conPlan.length} cargos tienen dotación planificada (${plan} personas).</p>
            <h3>Cargos con personas que no están en el organigrama</h3>
            <p>${D.fuera.length} cargos, ${totalFuera} personas.${ayudaFuera}</p>
            ${bloqueFuera}`;
    }
    function verFicha(id) {
        const c = N[id], padre = c.padre_id != null && N[c.padre_id], hs = hijos(id), r = real(c), ed = puedeEditar();
        const grupos = {}; c.personas.forEach(p => { (grupos[p.horario] = grupos[p.horario] || []).push(p); });
        const vac = c.dotacion_planificada == null ? 0 : Math.max(0, c.dotacion_planificada - r);
        const pares = D.cuadros.filter(x => x.padre_id === c.padre_id).sort((a, b) => (a.orden - b.orden) || (a.id - b.id));
        const lugar = pares.findIndex(x => x.id === id);
        const lista_ = t => (t || []).map(x => '<li>' + E(x) + '</li>').join('');
        // Cada pedazo se arma aparte: el minificador del servidor rompe una plantilla escrita dentro de otra
        const jefe = padre ? `<button type="button" class="og-ir" data-ir="${padre.id}">${E(padre.titulo)}</button>` : 'Nadie: primer nivel';
        const dudaJefe = (c.dependencia_por_confirmar ? '<span class="og-etq og-duda">por confirmar</span>' : '')
            + (ed && c.dependencia_por_confirmar ? '<button type="button" class="og-mini" data-confirmar="dependencia">Confirmar</button>' : '')
            + (ed ? '<button type="button" class="og-mini" id="og-cambiar-jefe">Cambiar</button>' : '');
        const subordinados = hs.map(h => `<button type="button" class="og-ir" data-ir="${h.id}">${E(h.titulo)}</button>`).join('<span aria-hidden="true">·</span>');
        const filaSub = hs.length ? '<dt>Le reportan</dt><dd>' + subordinados + '</dd>' : '';
        const dudaEmp = (c.empresa_por_confirmar ? '<span class="og-etq og-duda">por confirmar</span>' : '')
            + (ed && c.empresa_por_confirmar ? '<button type="button" class="og-mini" data-confirmar="empresa">Confirmar</button>' : '');
        const filaLugar = ed && pares.length > 1 ? '<dt>Lugar</dt><dd>'
            + '<button type="button" class="og-mini" data-mover="-1"' + (lugar <= 0 ? ' disabled' : '') + '>← Antes</button>'
            + '<button type="button" class="og-mini" data-mover="1"' + (lugar >= pares.length - 1 ? ' disabled' : '') + '>Después →</button></dd>' : '';
        const verDesde = hs.length ? `<div class="og-fila-b" style="margin-top:12px"><button type="button" class="og-mini" data-ver="${c.id}">Ver solo desde este cargo</button></div>` : '';
        const deCuantas = c.dotacion_planificada == null ? (r === 1 ? 'persona hoy' : 'personas hoy') : 'de ' + c.dotacion_planificada + ' planificadas';
        const turno = h => {
            const ps = grupos[h], ocultos = ps.filter(p => !p.nombre).length;
            const nombres = ps.filter(p => p.nombre).map(p => '<li><span>' + E(p.nombre) + '</span>' + (p.art22 ? '<span class="og-etq og-a22">Art. 22</span>' : '') + '</li>').join('');
            const otros = ocultos ? `<li><span class="og-nota" style="margin:0!important">${ocultos} de un área que usted no ve</span></li>` : '';
            return `<div><div class="og-turno-cab"><span>${E(h)}</span><span class="og-n">${ps.length}</span></div><ul class="og-gente">${nombres}${otros}</ul></div>`;
        };
        const vacantes = vac ? `<div><div class="og-turno-cab"><span>Sin persona en el cargo</span><span class="og-n">${vac}</span></div>`
            + '<ul class="og-gente">' + Array.from({ length: vac }, () => '<li class="og-vacante">vacante</li>').join('') + '</ul></div>' : '';
        const nadie = !r && !vac ? '<p>Nadie en el cargo hoy.</p>' : '';
        const textos = (c.mision ? '<h3>Misión</h3><p>' + E(c.mision) + '</p>' : '')
            + (c.funciones.length ? '<h3>Funciones</h3><ul>' + lista_(c.funciones) + '</ul>' : '')
            + (c.requisitos ? '<h3>Requisitos</h3><p>' + E(c.requisitos) + '</p>' : '')
            + (c.seguridad ? '<h3>Seguridad</h3><p>' + E(c.seguridad) + '</p>' : '')
            + (c.indicadores.length ? '<h3>Indicadores</h3><ul>' + lista_(c.indicadores) + '</ul>' : '')
            + (!c.mision && !c.funciones.length && !c.requisitos ? '<h3>Ficha del cargo</h3><p class="og-nota">Todavía sin misión, funciones ni requisitos.'
                + (ed ? ' Se escriben con «Editar ficha».' : '') + '</p>' : '');
        const pieEdicion = ed ? '<div class="og-pie-ficha"><button type="button" class="og-btn og-sec" id="og-editar-ficha">Editar ficha</button>'
            + (hs.length ? '' : '<button type="button" class="og-btn og-peligro" id="og-quitar">Quitar del organigrama</button>') + '</div><div id="og-confirmar-quitar"></div>' : '';
        $('og-ficha').innerHTML = `
            <button type="button" class="og-volver" id="og-volver">← Resumen</button>
            <div class="og-ceja">${E(titular(c.area || 'Sin área'))}</div>
            <h2>${E(c.titulo)}</h2>
            <dl class="og-enlace">
                <dt>En el sistema</dt><dd><span class="og-mono">${E(c.cargo || '')}</span></dd>
                <dt>Depende de</dt><dd>${jefe}${dudaJefe}</dd>
                ${filaSub}
                <dt>Empresa</dt><dd>${segEmpresa(c, 'data-emp', ed)}${dudaEmp}</dd>
                ${filaLugar}
            </dl>
            <div id="og-editor-jefe"></div>
            ${mensaje()}
            ${verDesde}
            <div class="og-dot-linea"><span class="og-big">${r}</span><span>${deCuantas}</span>${estado(c)}</div>
            <h3>Quiénes están y con qué horario</h3>
            <div class="og-turnos">${Object.keys(grupos).map(turno).join('')}${vacantes}${nadie}</div>
            <p class="og-nota">La jornada sale del horario de cada persona.</p>
            <div id="og-ficha-cargo">${textos}</div>
            ${pieEdicion}
            <h3>Cambios</h3><ul class="og-cambios" id="og-cambios"><li><small>Cargando…</small></li></ul>`;
        api('/cuadros/' + id + '/cambios/').then(cs => {
            const ul = $('og-cambios');
            if (!ul || sel !== id) return;
            ul.innerHTML = cs.length ? cs.map(x => `<li>${E(x.detalle)} <small>${E(x.usuario || '')} · ${E(fechaHora(x.fecha))}</small></li>`).join('') : '<li><small>Sin cambios desde la carga inicial.</small></li>';
        }).catch(() => { const ul = $('og-cambios'); if (ul) ul.innerHTML = '<li><small>No se pudieron leer los cambios.</small></li>'; });
        if (cambioPendiente && cambioPendiente.id === id) abrirEditorJefe(id, cambioPendiente.padre);
    }
    function abrirEditorJefe(id, propuesto) {
        const c = N[id];
        const destino = propuesto !== undefined ? propuesto : c.padre_id;
        const pregunta = propuesto !== undefined
            ? '<p style="margin:0">¿«' + E(c.titulo) + '» pasa a depender de «' + E(N[propuesto] ? N[propuesto].titulo : 'nadie') + '»?</p>' : '';
        $('og-editor-jefe').innerHTML = `<div class="og-editor">
            ${pregunta}
            <label for="og-nuevo-jefe">De quién depende «${E(c.titulo)}»<select id="og-nuevo-jefe">${opcionesJefe(id, destino)}</select></label>
            <p class="og-nota" style="margin:0!important">No aparecen el mismo cargo ni los que dependen de él, para no formar un círculo.</p>
            <div class="og-fila-b"><button type="button" class="og-btn" id="og-guardar-jefe">Guardar</button><button type="button" class="og-btn og-sec" id="og-cancelar-jefe">Cancelar</button></div></div>`;
        cambioPendiente = null;
    }
    function abrirEditorFicha(id) {
        const c = N[id];
        $('og-ficha-cargo').innerHTML = `<div class="og-editor">
            <label for="og-f-titulo">Nombre del cuadro<input id="og-f-titulo" value="${E(c.titulo)}"></label>
            <label for="og-f-dot">Dotación planificada (vacío: sin planificar)<input id="og-f-dot" type="number" min="0" value="${c.dotacion_planificada == null ? '' : c.dotacion_planificada}"></label>
            <label for="og-f-mision">Misión<textarea id="og-f-mision">${E(c.mision || '')}</textarea></label>
            <label for="og-f-funciones">Funciones (una por línea)<textarea id="og-f-funciones" rows="5">${E((c.funciones || []).join('\n'))}</textarea></label>
            <label for="og-f-requisitos">Requisitos<textarea id="og-f-requisitos">${E(c.requisitos || '')}</textarea></label>
            <label for="og-f-seguridad">Seguridad<textarea id="og-f-seguridad">${E(c.seguridad || '')}</textarea></label>
            <label for="og-f-indicadores">Indicadores (uno por línea)<textarea id="og-f-indicadores">${E((c.indicadores || []).join('\n'))}</textarea></label>
            <div class="og-fila-b"><button type="button" class="og-btn" id="og-guardar-ficha">Guardar ficha</button><button type="button" class="og-btn og-sec" id="og-cancelar-ficha">Cancelar</button></div></div>`;
        $('og-f-titulo').focus();
    }
    function elegir(id, centrar) {
        sel = id;
        document.querySelectorAll('#og-nodos .og-nodo').forEach(b => b.classList.toggle('og-sel', +b.dataset.id === id));
        if (!id) { resumen(); return; }
        verFicha(id);
        const p = pos[id], l = $('og-lienzo');
        if (centrar && p) l.scrollTo({ left: (p.x + p.w / 2) * zoom - l.clientWidth / 2, top: p.y * zoom - 80, behavior: 'smooth' });
    }

    // ---------- Acciones ----------
    async function hacer(promesa, textoOk, idFinal) {
        try {
            await promesa;
            aviso = { texto: textoOk };
            await cargar();
            if (idFinal !== undefined) sel = idFinal;
            if (sel && vista && !(sel === vista || desciende(sel, vista))) vista = null;
            recien = sel;
            dibujar(); elegir(sel, true);
        } catch (e) {
            aviso = { texto: e.message, error: true };
            if (typeof showToast === 'function') showToast(e.message, 'warning');
            elegir(sel);
        }
    }
    async function alClicFicha(e) {
        const t = e.target.closest('button');
        if (!t) return;
        if (t.id === 'og-volver') { elegir(null); return; }
        if (t.dataset.ver !== undefined) { vista = t.dataset.ver ? +t.dataset.ver : null; dibujar(); ajustar(); return; }
        if (t.dataset.ir) {
            const id = +t.dataset.ir;
            if (vista && !(id === vista || desciende(id, vista))) vista = null;
            dibujar(); elegir(id, true); return;
        }
        if (t.id === 'og-cambiar-jefe') { abrirEditorJefe(sel); return; }
        if (t.id === 'og-cancelar-jefe') { $('og-editor-jefe').innerHTML = ''; return; }
        if (t.id === 'og-guardar-jefe') {
            const v = $('og-nuevo-jefe').value, nuevo = v === '' ? null : +v, c = N[sel];
            if (nuevo === c.padre_id) { $('og-editor-jefe').innerHTML = ''; return; }
            hacer(api('/cuadros/' + sel + '/', { method: 'PUT', body: { padre_id: nuevo } }),
                `Listo: «${c.titulo}» ahora depende de «${nuevo != null ? N[nuevo].titulo : 'nadie'}».`);
            return;
        }
        if (t.dataset.confirmar) {
            hacer(api('/cuadros/' + sel + '/confirmar/', { method: 'POST', body: { que: t.dataset.confirmar } }),
                t.dataset.confirmar === 'empresa' ? 'Empresa confirmada.' : 'Confirmado de quién depende.');
            return;
        }
        if (t.dataset.emp && !t.disabled) {
            const c = N[sel], v = t.dataset.emp;
            if (v === claveEmp(c)) return;
            const cuerpo = v === 'comp' ? { compartido: true } : { compartido: false, empresa_id: +v.slice(1) };
            hacer(api('/cuadros/' + sel + '/', { method: 'PUT', body: cuerpo }), `Listo: «${c.titulo}» atiende a ${nombreEmp(Object.assign({}, c, cuerpo))}.`);
            return;
        }
        if (t.dataset.mover && !t.disabled) {
            hacer(api('/cuadros/' + sel + '/mover/', { method: 'POST', body: { direccion: +t.dataset.mover } }), 'Listo: cambió de lugar.');
            return;
        }
        if (t.id === 'og-editar-ficha') { abrirEditorFicha(sel); return; }
        if (t.id === 'og-cancelar-ficha') { verFicha(sel); return; }
        if (t.id === 'og-guardar-ficha') {
            const dot = $('og-f-dot').value.trim();
            hacer(api('/cuadros/' + sel + '/', { method: 'PUT', body: {
                titulo: $('og-f-titulo').value, dotacion_planificada: dot === '' ? null : +dot, mision: $('og-f-mision').value,
                funciones: $('og-f-funciones').value, requisitos: $('og-f-requisitos').value, seguridad: $('og-f-seguridad').value,
                indicadores: $('og-f-indicadores').value } }), 'Ficha guardada.');
            return;
        }
        if (t.id === 'og-quitar') {
            $('og-confirmar-quitar').innerHTML = `<div class="og-editor"><p style="margin:0">¿Quitar «${E(N[sel].titulo)}» del organigrama? Sus personas quedan en «fuera del organigrama» y se puede volver a ubicar.</p>
                <div class="og-fila-b"><button type="button" class="og-btn og-peligro" id="og-quitar-si">Sí, quitar</button><button type="button" class="og-btn og-sec" id="og-quitar-no">Cancelar</button></div></div>`;
            return;
        }
        if (t.id === 'og-quitar-no') { $('og-confirmar-quitar').innerHTML = ''; return; }
        if (t.id === 'og-quitar-si') { const tit = N[sel].titulo; hacer(api('/cuadros/' + sel + '/', { method: 'DELETE' }), `«${tit}» quedó fuera del organigrama.`, null); return; }
        if (t.dataset.ubicar !== undefined) {
            const i = +t.dataset.ubicar, f = D.fuera[i];
            $('og-ub-' + i).innerHTML = `<div class="og-editor">
                <label for="og-ub-titulo">Nombre del cuadro<input id="og-ub-titulo" value="${E(titular(f.cargo))}"></label>
                <label for="og-ub-jefe">Depende de<select id="og-ub-jefe">${opcionesJefe(null, (raices()[0] || {}).id)}</select></label>
                <label>Empresa${segEmpresa(null, 'data-ubemp', true)}</label>
                <div class="og-fila-b"><button type="button" class="og-btn" data-ubicar-ok="${i}">Agregar al organigrama</button><button type="button" class="og-btn og-sec" data-ubicar-no="${i}">Cancelar</button></div></div>`;
            return;
        }
        if (t.dataset.ubemp) { t.parentElement.querySelectorAll('button').forEach(b => b.setAttribute('aria-pressed', String(b === t))); return; }
        if (t.dataset.ubicarNo !== undefined) { $('og-ub-' + t.dataset.ubicarNo).innerHTML = ''; return; }
        if (t.dataset.ubicarOk !== undefined) {
            const i = +t.dataset.ubicarOk, f = D.fuera[i], caja = $('og-ub-' + i);
            const v = caja.querySelector('#og-ub-jefe').value, emp = caja.querySelector('[data-ubemp][aria-pressed="true"]').dataset.ubemp;
            const cuerpo = { cargo_id: f.cargo_id, area_id: f.area_id, titulo: caja.querySelector('#og-ub-titulo').value, padre_id: v === '' ? null : +v,
                compartido: emp === 'comp', empresa_id: emp === 'comp' ? null : +emp.slice(1) };
            try {
                const r = await api('/cuadros/', { method: 'POST', body: cuerpo });
                hacer(Promise.resolve(), `«${cuerpo.titulo}» agregado al organigrama.`, r.id);
            } catch (err) { aviso = { texto: err.message, error: true }; resumen(); }
        }
    }

    // ---------- Lienzo: mover el fondo, elegir y arrastrar cuadros ----------
    let arr = null, movido = false, llevando = null;
    function alBajar(e) {
        if (e.pointerType !== 'mouse' || e.button !== 0) return;
        const l = $('og-lienzo'), nodo = e.target.closest('.og-nodo');
        arr = { x: e.clientX, y: e.clientY, sl: l.scrollLeft, st: l.scrollTop, nodo: nodo && puedeEditar() ? +nodo.dataset.id : null };
        movido = false;
    }
    function alMover(e) {
        if (!arr) return;
        const l = $('og-lienzo'), dx = e.clientX - arr.x, dy = e.clientY - arr.y;
        if (!movido && Math.abs(dx) + Math.abs(dy) > 6) {
            movido = true;
            if (arr.nodo) { llevando = document.querySelector(`#og-nodos .og-nodo[data-id="${arr.nodo}"]`); if (llevando) llevando.classList.add('og-llevando'); }
            else l.classList.add('og-arrastrando');
        }
        if (!movido) return;
        if (llevando) {
            llevando.style.transform = `translate(${dx / zoom}px, ${dy / zoom}px)`;
            document.querySelectorAll('#og-nodos .og-destino').forEach(b => b.classList.remove('og-destino'));
            const bajo = destinoBajo(e);
            if (bajo) bajo.classList.add('og-destino');
        } else { l.scrollLeft = arr.sl - dx; l.scrollTop = arr.st - dy; }
    }
    function destinoBajo(e) {
        const el = document.elementFromPoint(e.clientX, e.clientY), b = el && el.closest('#og-nodos .og-nodo');
        if (!b || !arr || !arr.nodo) return null;
        const id = +b.dataset.id;
        return (id === arr.nodo || desciende(id, arr.nodo)) ? null : b;
    }
    function alSoltar(e) {
        if (!arr) return;
        const l = $('og-lienzo');
        if (llevando) {
            const b = destinoBajo(e), id = arr.nodo;
            llevando.classList.remove('og-llevando'); llevando.style.transform = '';
            document.querySelectorAll('#og-nodos .og-destino').forEach(x => x.classList.remove('og-destino'));
            llevando = null;
            if (b && +b.dataset.id !== N[id].padre_id) { cambioPendiente = { id: id, padre: +b.dataset.id }; elegir(id); }
        }
        l.classList.remove('og-arrastrando');
        arr = null;
        setTimeout(() => { movido = false; }, 0);
    }

    function enlazar() {
        $('og-nodos').addEventListener('click', e => { const b = e.target.closest('.og-nodo'); if (b && !movido) elegir(+b.dataset.id); });
        $('og-ficha').addEventListener('click', alClicFicha);
        $('og-ruta').addEventListener('click', e => { const b = e.target.closest('[data-ver]'); if (!b) return; vista = b.dataset.ver ? +b.dataset.ver : null; dibujar(); ajustar(); });
        $('og-z-mas').addEventListener('click', () => { zoom = Math.min(1.6, +(zoom + 0.1).toFixed(2)); aplicarZoom(); });
        $('og-z-menos').addEventListener('click', () => { zoom = Math.max(0.35, +(zoom - 0.1).toFixed(2)); aplicarZoom(); });
        $('og-z-ajustar').addEventListener('click', ajustar);
        $('og-lienzo').addEventListener('pointerdown', alBajar);
        window.addEventListener('pointermove', alMover);
        window.addEventListener('pointerup', alSoltar);
        document.addEventListener('keydown', e => {
            const pagina = $('page-organigrama');
            if (e.key === 'Escape' && sel && pagina && pagina.classList.contains('active')) elegir(null);
        });
    }

    async function init() {
        if (!iniciado) { enlazar(); iniciado = true; }
        $('og-cargando').hidden = false;
        try {
            await cargar();
            $('og-cargando').hidden = true;
            dibujar(); ajustar(); elegir(sel);
        } catch (e) {
            $('og-cargando').textContent = e.message;
        }
    }

    return { init: init };
})();

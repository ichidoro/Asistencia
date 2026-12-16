/**
 * Pantalla «Camiones en planta» (entre Portería y Configuración; solo Tradicional).
 * A qué hora sale cada camión de la planta, a qué hora llega del viaje y cuánto tiempo está adentro entre un viaje y otro, con los indicadores del GPS (km, velocidad
 * máxima, paradas, ralentí) y la jornada que el chofer anotó en la libreta. Todo viene de /api/asistencia/gps/planta/ (GPS de Nexacol, que reporta cada ~30 s).
 * Las cadenas se arman con «+» (el minificador del servidor junta las plantillas anidadas). Todo vive en window.PlantaGps.
 */
(function () {
    'use strict';

    var ST = { desde: '', hasta: '', rango: '14', camion: '', datos: null, estado: 'idle', error: '', ultimo: 0, orden: { k: 'fecha', desc: true } };
    var FLECHA = '<svg class="fl" viewBox="0 0 12 12" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 2v8M2.5 6.5 6 10l3.5-3.5"/></svg>';
    var GIRA = '<svg class="gira" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 12a9 9 0 1 1-2.64-6.36"/><path d="M21 3v6h-6"/></svg>';
    var CHECK = '<svg class="ok" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 8.5 6.5 12 13 4.5"/></svg>';
    var CAL = '<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="5" width="18" height="16" rx="3"/><path d="M8 3v4M16 3v4M3 10h18"/></svg>';
    var CHEV = '<svg class="ch" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>';
    var MESES = ['enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio', 'julio', 'agosto', 'septiembre', 'octubre', 'noviembre', 'diciembre'];
    var MESES_C = ['ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'sep', 'oct', 'nov', 'dic'];
    var DIAS = ['dom', 'lun', 'mar', 'mié', 'jue', 'vie', 'sáb'];

    function esc(s) { return window.Ayuda ? window.Ayuda.esc(s) : String(s == null ? '' : s).replace(/[&<>"']/g, function (c) { return '&#' + c.charCodeAt(0) + ';'; }); }
    function pad(n) { return (n < 10 ? '0' : '') + n; }
    function iso(d) { return d.getFullYear() + '-' + pad(d.getMonth() + 1) + '-' + pad(d.getDate()); }
    function hoy() { return iso(new Date()); }
    function restar(f, n) { var d = new Date(f + 'T12:00:00'); d.setDate(d.getDate() - n); return iso(d); }
    function sumar(f, n) { var d = new Date(f + 'T12:00:00Z'); d.setUTCDate(d.getUTCDate() + n); return d.toISOString().slice(0, 10); }
    function diffDias(a, b) { return Math.round((new Date(b + 'T12:00:00Z') - new Date(a + 'T12:00:00Z')) / 86400000); }
    function corta(f) { var p = f.split('-'); return Number(p[2]) + ' ' + MESES_C[Number(p[1]) - 1]; }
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
            '.pgp{--pgp-ease:cubic-bezier(.23,1,.32,1);--pgp-azul:#1b2f8f;--pgp-azul-2:#3f6fd6;--pgp-verde:#4a8f24;margin-top:4px;font-family:var(--font-sans,"Barlow","Segoe UI",system-ui,sans-serif);color:#1a2326}',
            '.pgp *{-webkit-tap-highlight-color:transparent}',
            '.pgp-card{background:#fff;border:1px solid #dde5e5;border-radius:14px;padding:16px 18px;margin-bottom:16px}',
            '.pgp h3{font-size:18px;font-weight:700;margin:0 0 2px}',
            '.pgp .pgp-sub{font-size:13px;color:#5a6a6a;margin:0 0 12px}',
            /* controles */
            '.pgp-ctl{position:relative}',
            '.pgp-fila{display:flex;flex-wrap:wrap;gap:12px 16px;align-items:flex-end;margin-top:4px}',
            '.pgp-grupo{display:flex;flex-direction:column;gap:6px;min-width:0}',
            '.pgp-grupo>span{font-size:12px;font-weight:700;color:#5a6a6a;letter-spacing:.02em}',
            '.pgp-seg{position:relative;display:grid;grid-template-columns:repeat(3,1fr);background:#e9eef5;border-radius:12px;padding:4px;isolation:isolate;touch-action:manipulation}',
            '.pgp-seg .pgp-thumb{position:absolute;z-index:-1;top:4px;bottom:4px;left:4px;width:calc((100% - 8px)/3);border-radius:9px;background:var(--pgp-azul);transform:translateX(calc(var(--i,0)*100%));transition:transform 280ms var(--pgp-ease),opacity 160ms ease-out}',
            '.pgp-seg.ninguno .pgp-thumb{opacity:0}',
            '.pgp-seg button{min-height:44px;padding:0 14px;border:0;background:transparent;border-radius:9px;font-size:14px;font-weight:700;color:#3a4a4a;cursor:pointer;white-space:nowrap;transition:color 200ms ease-out,transform 140ms ease-out;touch-action:manipulation}',
            '.pgp-seg button[aria-pressed=true]{color:#fff}',
            '.pgp-seg button:active{transform:scale(.96)}',
            '.pgp-rel{position:relative}',
            '.pgp-rangobtn{display:inline-flex;align-items:center;gap:10px;min-height:44px;padding:0 12px;border:2px solid #cdd9d9;border-radius:12px;background:#fff;color:#1a2326;font-size:14px;cursor:pointer;transition:border-color 160ms ease-out,background-color 160ms ease-out,transform 140ms ease-out;touch-action:manipulation}',
            '.pgp-rangobtn:active{transform:scale(.97)}',
            '.pgp-rangobtn.manual,.pgp-rangobtn[aria-expanded=true]{border-color:var(--pgp-azul);background:#f2f6ff}',
            '.pgp-rangobtn .ic{width:18px;height:18px;flex:0 0 auto;color:var(--pgp-azul)}',
            '.pgp-rangobtn .ch{width:16px;height:16px;flex:0 0 auto;transition:transform 220ms var(--pgp-ease)}',
            '.pgp-rangobtn[aria-expanded=true] .ch{transform:rotate(180deg)}',
            '.pgp-rangobtn b{font-weight:700}.pgp-rangobtn small{margin-left:8px;font-size:12px;color:#5a6a6a;font-weight:600}',
            '.pgp-pop{position:absolute;z-index:40;top:calc(100% + 8px);left:0;width:min(580px,calc(100vw - 32px));background:#fff;border:2px solid var(--pgp-azul);border-radius:16px;padding:12px;opacity:0;transform:translateY(-6px) scale(.97);transform-origin:top left;transition:opacity 180ms ease-out,transform 220ms var(--pgp-ease)}',
            '.pgp-pop.abierto{opacity:1;transform:none}',
            '.pgp-vel{display:none}',
            '.pgp-pop-in{display:grid;grid-template-columns:170px 1fr;gap:14px}',
            '.pgp-pres{display:flex;flex-direction:column;gap:4px}',
            '.pgp-pre{min-height:40px;text-align:left;padding:0 12px;border:0;border-radius:10px;background:transparent;font-size:13.5px;font-weight:600;color:#1a2326;cursor:pointer;transition:background-color 140ms ease-out,color 140ms ease-out,transform 120ms ease-out}',
            '.pgp-pre:active{transform:scale(.97)}',
            '.pgp-pre.on{background:var(--pgp-azul);color:#fff}',
            '.pgp-calh{display:flex;align-items:center;justify-content:space-between;margin-bottom:6px}',
            '.pgp-calh b{font-size:15px;text-transform:capitalize}',
            '.pgp-nav{width:44px;height:44px;border:0;border-radius:12px;background:#eef2f9;font-size:22px;font-weight:700;color:var(--pgp-azul);cursor:pointer;transition:transform 120ms ease-out,opacity 140ms ease-out}',
            '.pgp-nav:active{transform:scale(.92)}.pgp-nav:disabled{opacity:.3;cursor:default}',
            '.pgp-sem,.pgp-dias{display:grid;grid-template-columns:repeat(7,1fr)}',
            '.pgp-sem span{text-align:center;font-size:12px;font-weight:700;color:#5a6a6a;padding:4px 0}',
            '.pgp-dia{min-height:42px;border:0;background:transparent;font-size:14px;font-weight:600;color:#1a2326;cursor:pointer;position:relative;font-variant-numeric:tabular-nums;transition:background-color 120ms ease-out,color 120ms ease-out,transform 120ms ease-out;touch-action:manipulation}',
            '.pgp-dia.fuera{cursor:default}',
            '.pgp-dia.off{color:#b5c0c0;cursor:default}',
            '.pgp-dia.hoy::after{content:"";position:absolute;left:50%;bottom:5px;width:5px;height:5px;margin-left:-2.5px;border-radius:50%;background:var(--pgp-azul-2)}',
            '.pgp-dia.en{background:#e4ebfb;color:var(--pgp-azul)}',
            '.pgp-dia.en.ini{background:var(--pgp-azul);color:#fff;border-radius:12px 0 0 12px}',
            '.pgp-dia.en.fin{background:var(--pgp-azul);color:#fff;border-radius:0 12px 12px 0}',
            '.pgp-dia.en.ini.fin{border-radius:12px}',
            '.pgp-dia:active:not(:disabled){transform:scale(.92)}',
            '.pgp-pie{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:10px;margin-top:10px;padding-top:10px;border-top:1px solid #eef1f1}',
            '.pgp-pt{font-size:13px;font-weight:600;color:#3a4a4a}',
            '.pgp-acc{display:flex;gap:8px}',
            '.pgp-sec{min-height:44px;padding:0 14px;border:2px solid #cdd9d9;border-radius:12px;background:#fff;font-weight:700;font-size:14px;color:#1a2326;cursor:pointer;transition:transform 140ms ease-out}',
            '.pgp-sec:active{transform:scale(.96)}',
            '.pgp-btn.ap{min-height:44px}',
            '.pgp-chips{display:flex;gap:8px;overflow-x:auto;padding:2px 2px 8px;margin:0 -2px;scroll-snap-type:x proximity;scrollbar-width:thin;-webkit-overflow-scrolling:touch}',
            '.pgp-chip-c{flex:0 0 auto;min-height:44px;padding:0 16px;border-radius:999px;border:2px solid #cdd9d9;background:#fff;font-size:14px;font-weight:700;color:#1a2326;cursor:pointer;scroll-snap-align:center;display:inline-flex;align-items:center;gap:6px;transition:background-color 200ms ease-out,color 200ms ease-out,border-color 200ms ease-out,transform 140ms ease-out;touch-action:manipulation}',
            '.pgp-chip-c:active{transform:scale(.95)}',
            '.pgp-chip-c[aria-pressed=true]{background:var(--pgp-azul);border-color:var(--pgp-azul);color:#fff}',
            '.pgp-chip-c .ok{width:0;height:16px;opacity:0;transform:scale(.6);transition:width 200ms var(--pgp-ease),opacity 160ms ease-out,transform 200ms var(--pgp-ease);overflow:hidden;flex:0 0 auto}',
            '.pgp-chip-c[aria-pressed=true] .ok{width:16px;opacity:1;transform:scale(1)}',
            '.pgp-btn{position:relative;min-height:44px;padding:0 18px;border-radius:12px;border:2px solid var(--pgp-azul);background:var(--pgp-azul);font-weight:700;font-size:14px;cursor:pointer;color:#fff;display:inline-flex;align-items:center;gap:8px;transition:transform 140ms ease-out,background-color 160ms ease-out,opacity 160ms ease-out;touch-action:manipulation}',
            '.pgp-btn:active{transform:scale(.96)}',
            '.pgp-btn:disabled{opacity:.7;cursor:progress}',
            '.pgp-btn .gira{width:16px;height:16px;flex:0 0 auto;transition:transform 400ms var(--pgp-ease)}',
            '.pgp-btn.cargando .gira{animation:pgp-gira .8s linear infinite}',
            '.pgp button:focus-visible,.pgp input:focus-visible,.pgp th.ord:focus-visible{outline:3px solid var(--pgp-azul-2);outline-offset:2px}',
            '.pgp-barra{position:absolute;left:0;right:0;top:0;height:3px;overflow:hidden;border-radius:14px 14px 0 0;opacity:0;transition:opacity 160ms ease-out}',
            '.pgp-barra i{display:block;height:100%;width:35%;background:var(--pgp-azul-2);transform:translateX(-100%)}',
            '.pgp-ctl.cargando .pgp-barra{opacity:1}',
            '.pgp-ctl.cargando .pgp-barra i{animation:pgp-barra 1.1s cubic-bezier(.4,0,.2,1) infinite}',
            '@keyframes pgp-gira{to{transform:rotate(360deg)}}',
            '@keyframes pgp-barra{to{transform:translateX(350%)}}',
            /* resultados */
            '.pgp-res{transition:opacity 200ms ease-out}',
            '.pgp-res.espera{opacity:.45;pointer-events:none}',
            '.pgp-in>*{animation:pgp-sube 360ms var(--pgp-ease) both;animation-delay:calc(var(--n,0)*55ms)}',
            '@keyframes pgp-sube{from{opacity:0;transform:translateY(10px)}to{opacity:1;transform:none}}',
            '.pgp-kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:10px;margin-bottom:16px}',
            '.pgp-kpi{background:#fff;border:1px solid #dde5e5;border-radius:12px;padding:12px 14px;transition:transform 200ms var(--pgp-ease)}',
            '.pgp-kpi .t{font-size:12px;font-weight:600;color:#5a6a6a}',
            '.pgp-kpi .v{font-size:24px;font-weight:700;line-height:1.15;margin-top:2px;font-variant-numeric:tabular-nums}',
            '.pgp-kpi .n{font-size:12px;color:#5a6a6a;margin-top:2px}',
            '.pgp-hist{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:16px;margin-bottom:16px}',
            '.pgp-hall{font-size:14.5px;margin:2px 0 6px;color:#1a2326}',
            '.pgp-cols{display:flex;gap:4px;align-items:flex-end;margin-top:26px}',
            '.pgp-col{flex:1;min-width:0;display:flex;flex-direction:column;align-items:stretch}',
            '.pgp-bw{position:relative;height:110px}',
            '.pgp-bar{position:absolute;left:0;right:0;bottom:0;height:100%;background:#9db5ea;border-radius:4px 4px 0 0;transform-origin:bottom;transform:scaleY(var(--h,.02));transition:transform 520ms var(--pgp-ease),background-color 200ms ease-out;transition-delay:calc(var(--k,0)*14ms),0ms}',
            '.pgp-bar.l{background:#a9d08a}',
            '.pgp-col.pico .pgp-bar{background:var(--pgp-azul)}',
            '.pgp-col.pico .pgp-bar.l{background:var(--pgp-verde)}',
            '.pgp-val{position:absolute;left:0;right:0;bottom:0;text-align:center;font-size:11.5px;font-weight:600;font-variant-numeric:tabular-nums;color:#3a4a4a;padding-bottom:3px;transform:translateY(calc(-1 * var(--h,0) * 110px));transition:transform 520ms var(--pgp-ease);transition-delay:calc(var(--k,0)*14ms)}',
            '.pgp-col.pico .pgp-val{font-weight:800;font-size:13px;color:#1a2326}',
            '.pgp-hr{font-size:10.5px;white-space:nowrap;overflow:visible;color:#5a6a6a;text-align:center;margin-top:4px;font-variant-numeric:tabular-nums;border-top:2px solid #cdd9d9;padding-top:3px}',
            '.pgp-col.pico .pgp-hr{color:#1a2326;font-weight:800;border-top-color:#1a2326}',
            '.pgp-hr .hc{display:none}',
            '.pgp-eje2{font-size:11.5px;color:#5a6a6a;text-align:center;margin-top:4px}',
            '@media (max-width:767px){.pgp-val{font-size:10px}.pgp-col.pico .pgp-val{font-size:11px}.pgp-hr{font-size:9.5px}.pgp-hr .hl{display:none}.pgp-hr .hc{display:inline}.pgp-cols{gap:2px}}',
            '.pgp-tabla{width:100%;border-collapse:collapse;font-size:13px}',
            '.pgp-tabla th{position:sticky;top:0;background:#f3f6f6;text-align:left;font-weight:700;font-size:12px;padding:0;white-space:nowrap;user-select:none;z-index:1}',
            '.pgp-tabla th.ord{cursor:pointer}',
            '.pgp-tabla th .c{display:flex;align-items:center;gap:6px;padding:10px;min-height:40px;transition:background-color 180ms ease-out,color 180ms ease-out;touch-action:manipulation}',
            '.pgp-tabla th.r .c{justify-content:flex-end}',
            '.pgp-tabla th[aria-sort=ascending] .c,.pgp-tabla th[aria-sort=descending] .c{background:#e4ebfb;color:var(--pgp-azul);box-shadow:inset 0 -3px 0 var(--pgp-azul)}',
            '.pgp-tabla th .fl{width:12px;height:12px;flex:0 0 auto;opacity:.35;transition:transform 220ms var(--pgp-ease),opacity 160ms ease-out}',
            '.pgp-tabla th[aria-sort=ascending] .fl,.pgp-tabla th[aria-sort=descending] .fl{opacity:1}',
            '.pgp-tabla th[aria-sort=ascending] .fl{transform:rotate(180deg)}',
            '.pgp-tabla td{padding:7px 10px;border-top:1px solid #eef1f1;white-space:nowrap;font-variant-numeric:tabular-nums}',
            '.pgp-tabla tbody tr{transition:background-color 120ms ease-out}',
            '.pgp-tabla th.r,.pgp-tabla td.r{text-align:right}',
            '.pgp-scroll{overflow:auto;max-height:560px;border:1px solid #eef1f1;border-radius:10px}',
            '.pgp-chip{display:inline-block;border-radius:999px;padding:1px 8px;font-size:11.5px;font-weight:700}',
            '.pgp-chip.ok{background:#e6f4ea;color:#2e7d32}.pgp-chip.dud{background:#fff4e0;color:#a85d00}.pgp-chip.sin{background:#eef1f1;color:#5a6a6a}',
            '.pgp-nota{font-size:12.5px;color:#5a6a6a;margin-top:8px}',
            '.pgp-error{background:#fdecea;color:#b42318;border-radius:10px;padding:10px 12px;font-size:13.5px;margin-bottom:12px}',
            '@media (hover:hover) and (pointer:fine){.pgp-pre:not(.on):hover{background:#eef2fb}.pgp-dia:not(.off):not(.ini):not(.fin):not(.fuera):hover{background:#dfe8fb}.pgp-rangobtn:hover{border-color:var(--pgp-azul-2)}.pgp-sec:hover{border-color:var(--pgp-azul-2)}.pgp-seg button[aria-pressed=false]:hover{color:var(--pgp-azul)}.pgp-chip-c[aria-pressed=false]:hover{border-color:var(--pgp-azul-2);color:var(--pgp-azul)}.pgp-btn:hover:not(:disabled){background:#14235c}.pgp-kpi:hover{transform:translateY(-2px)}.pgp-tabla th.ord:hover .c{background:#eef2fb}.pgp-tabla tbody tr:hover{background:#f6f9ff}}',
            '@media (max-width:767px){.pgp-vel{position:fixed;inset:0;z-index:39;background:rgba(10,18,50,.45);opacity:0;transition:opacity 220ms ease-out}.pgp-vel.abierto{display:block;opacity:1}.pgp-vel[hidden]{display:none}.pgp-pop{position:fixed;left:0;right:0;bottom:0;top:auto;width:auto;max-height:88vh;overflow:auto;z-index:41;border-radius:20px 20px 0 0;border-width:0;padding:14px 14px calc(14px + env(safe-area-inset-bottom));transform:translateY(100%);transform-origin:bottom;transition:transform 300ms var(--pgp-ease),opacity 160ms ease-out;opacity:1}.pgp-pop.abierto{transform:none}.pgp-pop-in{grid-template-columns:1fr}.pgp-pres{flex-direction:row;overflow-x:auto;padding-bottom:4px}.pgp-pre{flex:0 0 auto;white-space:nowrap;border:2px solid #cdd9d9}.pgp-pre.on{border-color:var(--pgp-azul)}.pgp-rangobtn{width:100%;justify-content:space-between}.pgp-rangobtn small{display:none}.pgp-grupo.rango+.pgp-grupo{width:100%}.pgp-card{padding:12px}.pgp-kpi .v{font-size:21px}.pgp-fila{gap:10px}.pgp-grupo.rango{width:100%}.pgp-btn.ir{width:100%;justify-content:center}}',
            '@media (prefers-reduced-motion:reduce){.pgp *,.pgp *::before{animation-duration:.001ms!important;animation-delay:0s!important;transition-duration:.001ms!important;transition-delay:0s!important}}'
        ].join('\n');
        document.head.appendChild(st);
    }

    function kpi(t, v, n) { return '<div class="pgp-kpi"><div class="t">' + esc(t) + '</div><div class="v">' + v + '</div><div class="n">' + n + '</div></div>'; }

    // Gráfico de columnas por hora: dice qué mide, rotula cada columna con su cantidad, marca la hora más frecuente y escribe el hallazgo en una frase.
    function histograma(titulo, arr, clase, verbo, sust) {
        var total = arr.reduce(function (a, b) { return a + b; }, 0);
        if (!total) return '<div class="pgp-card" style="margin-bottom:0"><h3 style="font-size:16px">' + esc(titulo) + '</h3><p class="pgp-sub">Sin datos en el período.</p></div>';
        var con = []; arr.forEach(function (n, h) { if (n) con.push(h); });
        var ini = Math.max(0, Math.min(con[0], 5) - 0), fin = Math.min(23, con[con.length - 1]);
        ini = Math.max(0, Math.min(ini, 23)); if (fin - ini < 7) fin = Math.min(23, ini + 7);
        var max = Math.max.apply(null, arr);
        var pico = arr.indexOf(max);
        // Franja de 2 horas seguidas con más movimiento, para la frase
        var mejor = pico, suma = arr[pico] + (arr[pico + 1] || 0), alt = arr[pico - 1] !== undefined ? arr[pico - 1] + arr[pico] : 0;
        if (alt > suma) { mejor = pico - 1; suma = alt; }
        var cols = '';
        for (var h = ini; h <= fin; h++) {
            var f = arr[h] / max;
            cols += '<div class="pgp-col' + (h === pico ? ' pico' : '') + '" title="' + pad(h) + ':00 a ' + pad(h) + ':59 · ' + arr[h] + ' ' + sust + '">'
                + '<div class="pgp-bw"><div class="pgp-val" style="--h:' + f.toFixed(3) + ';--k:' + (h - ini) + '">' + (arr[h] || '') + '</div><div class="pgp-bar ' + clase + '" style="--h:' + Math.max(0.02, f).toFixed(3) + ';--k:' + (h - ini) + '"></div></div>'
                + '<div class="pgp-hr"><span class="hl">' + pad(h) + ':00</span><span class="hc">' + pad(h) + 'h</span></div></div>';
        }
        return '<div class="pgp-card pgp-graf" style="margin-bottom:0"><h3 style="font-size:16px">' + esc(titulo) + '</h3>'
            + '<p class="pgp-hall"><b>' + pad(mejor) + ':00 a ' + pad(mejor + 1) + ':59</b> es cuando más ' + verbo + ': ' + suma + ' de ' + total + ' ' + sust + ' (' + Math.round(suma * 100 / total) + ' %).</p>'
            + '<p class="pgp-sub" style="margin:0 0 6px">Cada columna es una hora del día (abajo, la hora); el número de arriba es cuántas ' + sust + ' hubo en esa hora, sumando todos los camiones y días del período.</p>'
            + '<div class="pgp-cols" role="img" aria-label="' + esc(titulo) + '">' + cols + '</div><div class="pgp-eje2">Hora del día (formato 24 h)</div></div>';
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
        var th = COLS.map(function (c) { return '<th data-pgp-ord="' + c[0] + '" class="ord ' + (c[3] ? 'r' : '') + '" aria-sort="' + (ST.orden.k === c[0] ? (ST.orden.desc ? 'descending' : 'ascending') : 'none') + '"><div class="c"><span>' + esc(c[1]) + '</span>' + FLECHA + '</div></th>'; }).join('') + '<th><div class="c">Estado</div></th>';
        return '<div class="pgp-card"><h3>Detalle por día</h3><p class="pgp-sub">' + dias.length + ' registros' + (dias.length > 500 ? ' (se muestran los primeros 500)' : '') + '. Una fila por camión y día; pulse un encabezado para ordenar.</p>'
            + '<div class="pgp-scroll"><table class="pgp-tabla"><thead><tr>' + th + '</tr></thead><tbody>' + cuerpo + '</tbody></table></div>'
            + '<p class="pgp-nota">Salida = última señal dentro de la planta antes de irse; llegada = primera señal al volver. El GPS reporta cada ~' + (ST.datos.intervalo_reporte_seg || 30) + ' s, así que las horas tienen ese margen. «Dudoso» = el recorrido no calza con las salidas que cuenta Nexacol; «Hora aprox.» = hubo un hueco de más de 10 min sin señal junto a la salida o llegada.</p></div>';
    }

    // Los controles se dibujan UNA vez y después solo cambian de estado (así sus transiciones se ven); lo que se redibuja es el bloque de resultados.
    function armar(raiz) {
        raiz.innerHTML = '<div class="pgp"><div class="pgp-card pgp-ctl" id="pgp-ctl"><div class="pgp-barra" aria-hidden="true"><i></i></div>'
            + '<h3>Camiones en planta · Tradicional</h3><p class="pgp-sub">A qué hora salen, a qué hora llegan del viaje y cuánto están adentro entre un viaje y otro. Datos del GPS de cada camión, junto con la libreta del chofer.</p>'
            + '<div class="pgp-fila">'
            + '<div class="pgp-grupo rango"><span>Período</span><div class="pgp-seg" id="pgp-seg" role="group" aria-label="Período">'
            + '<span class="pgp-thumb" aria-hidden="true"></span>'
            + '<button type="button" data-pgp-rango="14" aria-pressed="false">14 días</button><button type="button" data-pgp-rango="30" aria-pressed="false">30 días</button><button type="button" data-pgp-rango="0" aria-pressed="false">Fechas</button></div></div>'
            + '<div class="pgp-grupo"><span>Fechas</span><div class="pgp-rel"><button type="button" class="pgp-rangobtn" id="pgp-rangobtn" aria-haspopup="dialog" aria-expanded="false">' + CAL + '<span id="pgp-rangotxt"></span>' + CHEV + '</button><div class="pgp-vel" id="pgp-vel" hidden></div><div class="pgp-pop" id="pgp-pop" role="dialog" aria-label="Elegir fechas" hidden></div></div></div>'
            + '<button type="button" class="pgp-btn ir" id="pgp-ir">' + GIRA + '<span>Actualizar</span></button></div>'
            + '<div class="pgp-grupo" style="margin-top:14px"><span>Camión</span><div class="pgp-chips" id="pgp-chips" role="group" aria-label="Camión"></div></div></div>'
            + '<div id="pgp-res" class="pgp-res"></div></div>';
    }

    function pintarControles() {
        var seg = document.getElementById('pgp-seg');
        if (!seg) return;
        var idx = ST.rango === '14' ? 0 : ST.rango === '30' ? 1 : 2;
        seg.style.setProperty('--i', idx);
        Array.prototype.forEach.call(seg.querySelectorAll('button'), function (b, i) { b.setAttribute('aria-pressed', i === idx ? 'true' : 'false'); });
        document.getElementById('pgp-rangotxt').innerHTML = '<b>' + corta(ST.desde) + ' – ' + corta(ST.hasta) + ' ' + ST.hasta.slice(0, 4) + '</b><small>' + (diffDias(ST.desde, ST.hasta) + 1) + ' días</small>';
        document.getElementById('pgp-rangobtn').classList.toggle('manual', ST.rango === 'fechas');
        var cargando = ST.estado === 'cargando';
        document.getElementById('pgp-ctl').classList.toggle('cargando', cargando);
        var ir = document.getElementById('pgp-ir');
        ir.disabled = cargando; ir.classList.toggle('cargando', cargando);
        ir.querySelector('span').textContent = cargando ? 'Leyendo…' : 'Actualizar';
        // Camiones: una pastilla por camión; la elegida se marca y se desplaza a la vista
        var chips = document.getElementById('pgp-chips');
        var lista = [''].concat(ST.datos ? ST.datos.camiones : []);
        if (chips.getAttribute('data-n') !== String(lista.length)) {
            chips.setAttribute('data-n', String(lista.length));
            chips.innerHTML = lista.map(function (c) { return '<button type="button" class="pgp-chip-c" data-pgp-cam="' + esc(c) + '" aria-pressed="false">' + CHECK + '<span>' + (c ? esc(c) : 'Todos') + '</span></button>'; }).join('');
        }
        Array.prototype.forEach.call(chips.querySelectorAll('button'), function (b) {
            var on = b.getAttribute('data-pgp-cam') === ST.camion;
            if ((b.getAttribute('aria-pressed') === 'true') !== on) { b.setAttribute('aria-pressed', on ? 'true' : 'false'); if (on && b.scrollIntoView) b.scrollIntoView({ inline: 'center', block: 'nearest', behavior: 'smooth' }); }
        });
    }

    // Con un camión elegido, todo el panel (indicadores, gráficos y tabla por camión) se calcula solo con ese camión; el servidor entrega sus indicadores y las horas se cuentan acá
    function resumenVista() {
        var r = ST.datos.resumen;
        if (!ST.camion || !r.camiones[ST.camion]) return r;
        var sal = [], lle = [], i;
        for (i = 0; i < 24; i++) { sal.push(0); lle.push(0); }
        ST.datos.dias.forEach(function (d) {
            if (d.patente !== ST.camion || !d.hay_datos || d.incierto || d.todo_el_dia) return;
            d.visitas.forEach(function (v) {
                if (v.sale_s != null) sal[Math.floor(v.sale_s / 3600) % 24]++;
                if (v.llega_s != null) lle[Math.floor(v.llega_s / 3600) % 24]++;
            });
        });
        var uno = {};
        uno[ST.camion] = r.camiones[ST.camion];
        return { total: r.camiones[ST.camion], camiones: uno, salidas_por_hora: sal, llegadas_por_hora: lle };
    }

    function pintarResultados(animar) {
        var res = document.getElementById('pgp-res');
        if (!res) return;
        res.classList.toggle('espera', ST.estado === 'cargando' && !!ST.datos);
        var html = '';
        if (ST.estado === 'cargando' && !ST.datos) html += '<div class="pgp-card">Leyendo el GPS de los camiones… puede tardar unos segundos.</div>';
        if (ST.error) html += '<div class="pgp-error" role="alert">' + esc(ST.error) + '</div>';
        if (ST.datos) {
            var r = resumenVista();
            html += resumenHtml(r) + '<div class="pgp-hist">' + histograma('Salidas de la planta', r.salidas_por_hora, '', 'salen', 'salidas') + histograma('Llegadas a la planta', r.llegadas_por_hora, 'l', 'llegan', 'llegadas') + '</div>' + porCamionHtml(r) + detalleHtml(ST.datos);
            if (ST.datos.errores && ST.datos.errores.length) html += '<div class="pgp-nota">No se pudieron leer algunos días: ' + esc(ST.datos.errores.join(' · ')) + '</div>';
        }
        var scroll = res.querySelector('.pgp-scroll:last-of-type');
        var top = scroll ? scroll.scrollTop : 0;
        res.innerHTML = html;
        res.classList.remove('pgp-in');
        if (animar) { Array.prototype.forEach.call(res.children, function (el, i) { el.style.setProperty('--n', Math.min(i, 6)); }); void res.offsetWidth; res.classList.add('pgp-in'); }
        // Las barras crecen desde cero: se fija el alto en el cuadro siguiente para que la transición se vea
        if (animar) { var bs = res.querySelectorAll('.pgp-bar'), vs = res.querySelectorAll('.pgp-val'); Array.prototype.forEach.call(bs, function (b) { b.style.transform = 'scaleY(.02)'; }); Array.prototype.forEach.call(vs, function (v) { v.style.transform = 'translateY(0)'; }); requestAnimationFrame(function () { requestAnimationFrame(function () { Array.prototype.forEach.call(bs, function (b) { b.style.transform = ''; }); Array.prototype.forEach.call(vs, function (v) { v.style.transform = ''; }); }); }); }
        var nuevo = res.querySelector('.pgp-scroll:last-of-type'); if (nuevo && top) nuevo.scrollTop = top;
    }

    function pintar(animar) { pintarControles(); pintarResultados(!!animar); }

    async function cargar() {
        ST.estado = 'cargando'; ST.error = ''; ST.ultimo = Date.now();
        pintar(false);
        try {
            var r = await fetch('/api/asistencia/gps/planta/?desde=' + ST.desde + '&hasta=' + ST.hasta, { headers: { 'Authorization': 'Bearer ' + token() } });
            var d = await r.json().catch(function () { return {}; });
            if (!r.ok) throw new Error(d.detail || 'No se pudo leer el GPS.');
            ST.datos = d;
            if (ST.camion && d.camiones.indexOf(ST.camion) < 0) ST.camion = '';
        } catch (e) { ST.error = e.message || 'No se pudo leer el GPS.'; }
        ST.estado = 'listo';
        pintar(true);
    }

    function rango(n) { ST.rango = String(n); ST.hasta = restar(hoy(), 1); ST.desde = restar(ST.hasta, n - 1); }

    function alClic(e) {
        var el = e.target;
        if (!(el.closest && el.closest('#planta-gps-container'))) { if (POP.abierto) cerrarPop(); return; }
        if (POP.abierto && el.closest('#pgp-pop, #pgp-vel') && clicPop(el)) return;
        if (POP.abierto && !el.closest('#pgp-pop') && !el.closest('#pgp-rangobtn') && !el.closest('[data-pgp-rango="0"]')) cerrarPop();
        var r = el.closest('[data-pgp-rango]');
        if (r) {
            var n = Number(r.getAttribute('data-pgp-rango'));
            if (n) { rango(n); pintarControles(); cargar(); } else if (POP.abierto) cerrarPop(); else abrirPop();
            return;
        }
        if (el.closest('#pgp-rangobtn')) { if (POP.abierto) cerrarPop(); else abrirPop(); return; }
        var c = el.closest('[data-pgp-cam]');
        if (c) { ST.camion = c.getAttribute('data-pgp-cam'); pintarControles(); pintarResultados(false); return; }
        if (el.closest('#pgp-ir')) { cargar(); return; }
        var th = el.closest('[data-pgp-ord]');
        if (th) { var k = th.getAttribute('data-pgp-ord'); ST.orden = { k: k, desc: ST.orden.k === k ? !ST.orden.desc : (k !== 'patente' && k !== 'chofer') }; pintarResultados(false); }
    }

    // ── Selector de fechas: presets + calendario de rango (máx. 31 días, sin días futuros) ──
    var POP = { abierto: false, mes: '', a: null, b: null };
    function presets() {
        var h = hoy(), ayer = restar(h, 1), dow = (new Date(h + 'T12:00:00').getDay() + 6) % 7, lunes = restar(h, dow);
        var p = h.split('-'), mesIni = p[0] + '-' + p[1] + '-01', pm = new Date(Number(p[0]), Number(p[1]) - 2, 1), mpIni = iso(pm), mpFin = iso(new Date(Number(p[0]), Number(p[1]) - 1, 0));
        return [
            ['ayer', 'Ayer', ayer, ayer], ['7', 'Últimos 7 días', restar(ayer, 6), ayer], ['14', 'Últimos 14 días', restar(ayer, 13), ayer], ['30', 'Últimos 30 días', restar(ayer, 29), ayer],
            ['sem', 'Esta semana', lunes, h], ['semp', 'Semana pasada', restar(lunes, 7), restar(lunes, 1)], ['mes', 'Este mes', mesIni, h], ['mesp', 'Mes pasado', mpIni, mpFin]
        ];
    }
    function abrirPop() {
        POP.abierto = true; POP.a = ST.desde; POP.b = ST.hasta; POP.mes = ST.hasta.slice(0, 7);
        pintarPop();
        var pop = document.getElementById('pgp-pop'), vel = document.getElementById('pgp-vel');
        pop.hidden = false; vel.hidden = false;
        void pop.offsetWidth; pop.classList.add('abierto'); vel.classList.add('abierto');
        document.getElementById('pgp-rangobtn').setAttribute('aria-expanded', 'true');
        var sel = pop.querySelector('.pgp-dia.ini, .pgp-dia.hoy, .pgp-dia'); if (sel && sel.focus) sel.focus({ preventScroll: true });
    }
    function cerrarPop() {
        if (!POP.abierto) return;
        POP.abierto = false;
        var pop = document.getElementById('pgp-pop'), vel = document.getElementById('pgp-vel');
        pop.classList.remove('abierto'); vel.classList.remove('abierto');
        document.getElementById('pgp-rangobtn').setAttribute('aria-expanded', 'false');
        setTimeout(function () { if (!POP.abierto) { pop.hidden = true; vel.hidden = true; } }, 220);
    }
    function aplicarRango(d, h, etiqueta) {
        ST.desde = d; ST.hasta = h; ST.rango = etiqueta === '14' || etiqueta === '30' ? etiqueta : 'fechas';
        cerrarPop(); pintarControles(); cargar();
    }
    function pintarPop() {
        var pop = document.getElementById('pgp-pop');
        if (!pop) return;
        var y = Number(POP.mes.slice(0, 4)), m = Number(POP.mes.slice(5, 7)), h = hoy();
        var primero = new Date(y, m - 1, 1), vacios = (primero.getDay() + 6) % 7, n = new Date(y, m, 0).getDate();
        var a = POP.a, b = POP.b, lo = a && b ? (a < b ? a : b) : a, hi = a && b ? (a < b ? b : a) : a;
        var pre = presets().map(function (q) {
            var on = ST.desde === q[2] && ST.hasta === q[3];
            return '<button type="button" class="pgp-pre' + (on ? ' on' : '') + '" data-pgp-pre="' + q[0] + '">' + esc(q[1]) + '</button>';
        }).join('');
        var celdas = '';
        for (var i = 0; i < vacios; i++) celdas += '<span class="pgp-dia fuera"></span>';
        for (var d = 1; d <= n; d++) {
            var f = y + '-' + pad(m) + '-' + pad(d);
            var off = f > h || (a && !b && Math.abs(diffDias(a, f)) > 30);
            var cl = 'pgp-dia' + (off ? ' off' : '') + (f === h ? ' hoy' : '');
            if (lo && hi && f >= lo && f <= hi) cl += ' en' + (f === lo ? ' ini' : '') + (f === hi ? ' fin' : '');
            celdas += '<button type="button" class="' + cl + '" data-pgp-dia="' + f + '"' + (off ? ' disabled' : '') + ' aria-pressed="' + (f === lo || f === hi ? 'true' : 'false') + '">' + d + '</button>';
        }
        var dias = lo && hi ? diffDias(lo, hi) + 1 : 0;
        var pie = !b ? 'Elija el primer y el último día (hasta 31 días).' : dias + ' día' + (dias === 1 ? '' : 's') + ': ' + corta(lo) + ' al ' + corta(hi);
        if (a && !b) pie = 'Ahora elija el último día del período.';
        var mesSig = m === 12 ? (y + 1) + '-01' : y + '-' + pad(m + 1);
        var puedeSig = mesSig + '-01' <= h;
        pop.innerHTML = '<div class="pgp-pop-in"><div class="pgp-pres">' + pre + '</div><div class="pgp-cal"><div class="pgp-calh"><button type="button" class="pgp-nav" data-pgp-mes="-1" aria-label="Mes anterior">‹</button><b>' + MESES[m - 1] + ' ' + y + '</b><button type="button" class="pgp-nav" data-pgp-mes="1" aria-label="Mes siguiente"' + (puedeSig ? '' : ' disabled') + '>›</button></div>'
            + '<div class="pgp-sem"><span>L</span><span>M</span><span>M</span><span>J</span><span>V</span><span>S</span><span>D</span></div><div class="pgp-dias">' + celdas + '</div>'
            + '<div class="pgp-pie"><span class="pgp-pt">' + pie + '</span><div class="pgp-acc"><button type="button" class="pgp-sec" data-pgp-cerrar>Cancelar</button><button type="button" class="pgp-btn ap" data-pgp-aplicar' + (b ? '' : ' disabled') + '>Aplicar</button></div></div></div></div>';
    }
    function clicPop(el) {
        var pr = el.closest('[data-pgp-pre]');
        if (pr) { var q = presets().filter(function (x) { return x[0] === pr.getAttribute('data-pgp-pre'); })[0]; if (q) aplicarRango(q[2], q[3], q[0]); return true; }
        var ms = el.closest('[data-pgp-mes]');
        if (ms) { var mv = Number(ms.getAttribute('data-pgp-mes')), pp = POP.mes.split('-'), dd = new Date(Number(pp[0]), Number(pp[1]) - 1 + mv, 1); POP.mes = iso(dd).slice(0, 7); pintarPop(); return true; }
        var di = el.closest('[data-pgp-dia]');
        if (di) {
            var f = di.getAttribute('data-pgp-dia');
            if (!POP.a || POP.b) { POP.a = f; POP.b = null; } else { POP.b = f; }
            pintarPop(); return true;
        }
        if (el.closest('[data-pgp-aplicar]')) { if (POP.a && POP.b) { var l = POP.a < POP.b ? POP.a : POP.b, hh = POP.a < POP.b ? POP.b : POP.a; aplicarRango(l, hh, 'fechas'); } return true; }
        if (el.closest('[data-pgp-cerrar]') || el.closest('#pgp-vel')) { cerrarPop(); return true; }
        return false;
    }
    function alTeclear(e) { if (e.key === 'Escape' && POP.abierto) { cerrarPop(); var bt = document.getElementById('pgp-rangobtn'); if (bt) bt.focus(); } }

    function init() {
        estilos();
        var raiz = document.getElementById('planta-gps-container');
        if (!raiz) return;
        if (raiz.getAttribute('data-listo')) { if (ST.estado !== 'cargando' && Date.now() - ST.ultimo > 10 * 60 * 1000) cargar(); return; } // al volver a la pantalla se relee si pasaron más de 10 min
        raiz.setAttribute('data-listo', '1');
        if (!ST.desde) rango(14);
        armar(raiz);
        document.addEventListener('click', alClic);
        document.addEventListener('keydown', alTeclear);
        pintar(false);
        cargar();
    }

    window.PlantaGps = { init: init };
})();

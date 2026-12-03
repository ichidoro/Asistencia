// alerts_ui.js - Gestión de Alertas Globales de Vencimiento
// Este script se encarga de mostrar notificaciones persistentes en la UI

const API_VENCIMIENTOS_ALERTS = '/api/empleados/vencimientos/';
let lastAlertCount = 0;

// Exportaciones anticipadas para asegurar disponibilidad
window.hideMandatoryLock = function () {
    const modalEl = document.getElementById('modal-bloqueo-mandatorio');
    if (modalEl) {
        // Evitar advertencia de accesibilidad: quitar foco de botones internos antes de ocultar
        if (modalEl.contains(document.activeElement)) {
            document.activeElement.blur();
        }
        const modal = bootstrap.Modal.getOrCreateInstance(modalEl);
        modal.hide();
    }
};
window.refreshAlerts = () => { if (typeof checkContractAlerts === 'function') checkContractAlerts(); };

/**
 * Inicializa el sistema de alertas
 */
async function initAlertsUI() {
    console.log("🔔 Inicializando Sistema de Alertas Globales...");

    // Evitar colisión de backdrops: Si el wizard se abre, ocultar el modal de bloqueo mandatorio
    const wizardEl = document.getElementById('modal-sync-wizard');
    if (wizardEl) {
        wizardEl.addEventListener('show.bs.modal', () => {
            window.hideMandatoryLock();
        });
        wizardEl.addEventListener('hidden.bs.modal', () => {
            checkContractAlerts();
        });
    }

    enlazarCampana();
    revisarAvisoOrganigrama();

    // Ejecutar inmediatamente
    await checkContractAlerts();

    // Programar chequeo cada 5 minutos (opcional, por ahora solo al cargar/gestionar)
    // setInterval(checkContractAlerts, 5 * 60 * 1000);
}

/**
 * Consulta los vencimientos y actualiza los indicadores visuales
 */
async function checkContractAlerts() {
    try {
        const response = await fetch(`${API_VENCIMIENTOS_ALERTS}?days=45`);
        if (!response.ok) throw new Error("Error fetching alerts");

        const rawData = await response.json();
        
        // Deduplicación defensiva por emp.id
        const seenIds = new Set();
        const data = [];
        for (const emp of (Array.isArray(rawData) ? rawData : [])) {
            if (emp && emp.id && !seenIds.has(emp.id)) {
                seenIds.add(emp.id);
                data.push(emp);
            }
        }

        // Contar alertas bloqueantes (Vencidos + Críticos + Alerta Legal)
        const blockingAlerts = data.filter(emp => emp.bloqueante);
        const totalBlocking = blockingAlerts.length;

        console.log(`📊 Alertas encontradas: ${data.length} totales, ${totalBlocking} bloqueantes.`);

        updateAlertBadges(totalBlocking);

        // --- BLOQUEO MANDATORIO ---
        // Se muestra si hay alertas críticas PENDIENTES, a menos que el Wizard Universal esté activo para evitar colisiones de backdrops y bloqueo (velo gris)
        const urgentAlerts = data.filter(emp => emp.bloqueante && !emp.es_procesado);
        const processedAlerts = data.filter(emp => emp.es_procesado);
        
        const wizardEl = document.getElementById('modal-sync-wizard');
        const wizardActive = window._wizardState && (
            window._wizardState.currentStep >= 8 || 
            (wizardEl && (wizardEl.classList.contains('show') || wizardEl.style.display === 'block'))
        );
        
        if (urgentAlerts.length > 0 && !wizardActive) {
            showMandatoryLock(urgentAlerts, processedAlerts);
        } else {
            hideMandatoryLock();
        }

        lastAlertCount = totalBlocking;

    } catch (error) {
        console.error("❌ Error en checkContractAlerts:", error);
    }
}

/**
 * Muestra el modal de bloqueo mandatorio
 */
function showMandatoryLock(urgentAlerts, processedAlerts = []) {
    const modal = document.getElementById('modal-bloqueo-mandatorio');
    const body = document.getElementById('bloqueo-vencimientos-body');
    const btnCerrar = document.getElementById('btn-cerrar-bloqueo');
    if (!modal || !body) return;

    // 1. Detectar Rol y Nivel de Bloqueo
    const userData = (typeof AuthService !== 'undefined') ? AuthService.getUser() : null;
    // El administrador es quien tiene alcance_global o rol_id = 1 (según auth.js)
    const esAdmin = userData && (userData.alcance_global === 1 || userData.alcance_global === true || userData.rol_id === 1);
    
    // Alertas 'Hard' son las que tienen requiere_bloqueo=true (generalmente <= 5 días o vencidas)
    const tieneHardBlocking = urgentAlerts.some(emp => emp.requiere_bloqueo === true);
    
    // Regla de Negocio: 
    // - Admin SIEMPRE puede saltar.
    // - Usuario Normal SIEMPRE bloqueado si hay HardBlocking.
    // - Usuario Normal puede saltar si solo hay SoftBlocking (> 5 días).
    const isStrictlyLocked = tieneHardBlocking && !esAdmin;

    console.log(`[Bloqueo] Admin: ${esAdmin} | HardBlocking: ${tieneHardBlocking} | Locked: ${isStrictlyLocked}`);

    // 2. Configurar Interfaz (Botón X)
    if (btnCerrar) {
        if (esAdmin || !tieneHardBlocking) {
            btnCerrar.classList.remove('d-none'); // X visible si es admin O si solo son avisos ligeros
        } else {
            btnCerrar.classList.add('d-none'); // X oculta si es bloqueo mandatorio crítico
        }
    }

    let html = '';

    // 3. Renderizar PENDIENTES
    html += urgentAlerts.map(emp => renderVencimientoRow(emp, false)).join('');

    // 4. Renderizar PROCESADOS (Si existen)
    if (processedAlerts.length > 0) {
        html += `
            <tr class="bg-light">
                <td colspan="6" class="py-2">
                    <div class="d-flex align-items-center text-muted small fw-bold text-uppercase">
                        <hr class="flex-grow-1 me-2"> 
                        Ya decididos
                        <hr class="flex-grow-1 ms-2">
                    </div>
                </td>
            </tr>
        `;
        html += processedAlerts.map(emp => renderVencimientoRow(emp, true)).join('');
    }

    body.innerHTML = html;

    // Listener delegado para los botones procesar (evita problemas de escape en onclick)
    body.querySelectorAll('.btn-procesar-venc').forEach(btn => {
        btn.addEventListener('click', (e) => {
            const dataBase64 = e.currentTarget.getAttribute('data-emp');
            const empObj = JSON.parse(decodeURIComponent(escape(atob(dataBase64))));
            if (typeof openVencimientoModal === 'function') {
                openVencimientoModal(empObj);
            }
        });
    });

    // 5. Gestión de la Instancia de Bootstrap (Crucial para el backdrop dinámico)
    // Destruimos la instancia previa para asegurar que se apliquen los nuevos parámetros de backdrop/keyboard
    let modalInstance = bootstrap.Modal.getInstance(modal);
    if (modalInstance) {
        modalInstance.dispose();
    }

    modalInstance = new bootstrap.Modal(modal, {
        backdrop: isStrictlyLocked ? 'static' : true,
        keyboard: isStrictlyLocked ? false : true
    });
    
    modalInstance.show();
}

function hideMandatoryLock() {
    const modalEl = document.getElementById('modal-bloqueo-mandatorio');
    if (modalEl) {
        if (modalEl.contains(document.activeElement)) {
            document.activeElement.blur();
        }
        const modal = bootstrap.Modal.getOrCreateInstance(modalEl);
        modal.hide();
    }
}

/**
 * Actualiza los elementos del DOM con el contador de alertas
 */
function updateAlertBadges(count) {
    console.log(`🎯 Actualizando UI con ${count} alertas bloqueantes.`);

    // 1. Badge en el Sidebar (Item Empleados)
    const sidebarItem = document.querySelector('.sidebar-item[data-page="empleados"]');
    if (sidebarItem) {
        let badge = sidebarItem.querySelector('.badge-alert-count');

        if (count > 0) {
            if (!badge) {
                badge = document.createElement('span');
                badge.className = 'badge rounded-pill bg-danger ms-auto badge-alert-count';
                badge.style.fontSize = '0.7rem';
                badge.style.padding = '0.3em 0.6em';
                sidebarItem.appendChild(badge);
                console.log("✅ Badge lateral creado.");
            }
            badge.innerText = count;
            badge.classList.remove('d-none');
        } else if (badge) {
            badge.classList.add('d-none');
        }
    } else {
        console.warn("⚠️ No se encontró sidebar-item[data-page='empleados']");
    }

    // 2. Icono de Campana en el Header (junto con los demás avisos)
    avisosCampana.contratos = count;
    pintarCampana();
}

/* ---------- Campana (03-12-2026): un solo lugar dibuja el número con todos los avisos juntos ----------
   - Contratos por decidir (los de siempre): ponen la campana roja y el clic lleva directo a Empleados → Contratos.
   - Cargos con personas fuera del organigrama: solo para quien puede ubicarlos (permiso organigrama.editar). Si hay,
     el clic abre una lista con un renglón por aviso. El número sale del mismo reparto que la tarjeta del organigrama.
   Cada aviso pone su número aquí; nadie borra el del otro. */
const avisosCampana = { contratos: 0, organigrama: null };
const puedeUbicarCargos = () => typeof AuthService !== 'undefined' && AuthService.hasPermission('organigrama.editar');
const hayAvisoOrganigrama = () => !!(avisosCampana.organigrama && avisosCampana.organigrama.cargos > 0);

function pintarCampana() {
    const caja = document.getElementById('notification-center');
    if (!caja) return;
    const nC = avisosCampana.contratos || 0;
    const nO = hayAvisoOrganigrama() ? avisosCampana.organigrama.cargos : 0;
    const total = nC + nO;
    const badge = caja.querySelector('.bell-badge');
    if (badge) {
        badge.innerText = total;
        badge.classList.toggle('d-none', total === 0);
    }
    const partes = [];
    if (nC) partes.push(nC + (nC === 1 ? ' alerta de contrato crítica' : ' alertas de contrato críticas'));
    if (nO) partes.push(nO + (nO === 1 ? ' cargo fuera del organigrama' : ' cargos fuera del organigrama'));
    // El texto al pasar el mouse va en la campana misma (en la caja aparecería también encima de la lista)
    (document.getElementById('campana') || caja).title = partes.length ? 'Tienes ' + partes.join(' y ') : 'No hay alertas críticas';
    caja.classList.toggle('has-alerts', nC > 0);   // rojo y temblor: solo por contratos
}

function pintarMenuCampana() {
    const menu = document.getElementById('campana-menu');
    if (!menu) return;
    const nC = avisosCampana.contratos || 0, org = avisosCampana.organigrama;
    const renglon = (clave, icono, titulo, detalle) => '<a class="dropdown-item av-it" href="#" data-aviso="' + clave + '">'
        + '<i class="bi ' + icono + '" aria-hidden="true"></i><span><b>' + titulo + '</b><small>' + detalle + '</small></span></a>';
    let html = '<div class="av-cab">Avisos</div><div class="um-acc">';
    if (nC) html += renglon('contratos', 'bi-file-earmark-text', nC + (nC === 1 ? ' alerta de contrato crítica' : ' alertas de contrato críticas'), 'Contratos por decidir · Empleados');
    if (hayAvisoOrganigrama()) {
        html += renglon('organigrama', 'bi-diagram-3', org.cargos + (org.cargos === 1 ? ' cargo fuera del organigrama' : ' cargos fuera del organigrama'),
            org.personas + (org.personas === 1 ? ' persona sin cuadro' : ' personas sin cuadro') + ' · Ver y ubicar');
    }
    menu.innerHTML = html + '</div>';
}

function irAContratos() {
    if (typeof switchPage === 'function') switchPage('empleados');
    const tab = document.getElementById('contratos-tab');
    if (tab) tab.click();
}

function irAlOrganigrama(reintento) {
    if (typeof OrganigramaModule !== 'undefined' && typeof OrganigramaModule.verFuera === 'function') { OrganigramaModule.verFuera(); return; }
    // La pantalla del organigrama se carga después del inicio: se espera a que llegue (una sola vez)
    if (!reintento && window.__lazyPromise) {
        if (typeof window.__lazyStart === 'function') window.__lazyStart();
        window.__lazyPromise.then(() => irAlOrganigrama(true));
        return;
    }
    if (typeof switchPage === 'function') switchPage('organigrama');
}

// Lo llama la pantalla del organigrama cada vez que se pone al día, y el inicio (con el número del servidor)
window.ponerAvisoOrganigrama = function (datos) {
    avisosCampana.organigrama = puedeUbicarCargos() && datos ? { cargos: +datos.cargos || 0, personas: +datos.personas || 0 } : null;
    pintarCampana();
};

async function revisarAvisoOrganigrama() {
    if (!puedeUbicarCargos()) { window.ponerAvisoOrganigrama(null); return; }
    try {
        const r = await fetch('/api/organigrama/aviso/', { headers: { 'Authorization': 'Bearer ' + localStorage.getItem('access_token') } });
        if (!r.ok) return;
        window.ponerAvisoOrganigrama(await r.json());
    } catch (e) {
        console.error('❌ Error al revisar el aviso del organigrama:', e);
    }
}

function enlazarCampana() {
    const campana = document.getElementById('campana'), menu = document.getElementById('campana-menu');
    if (!campana || !menu || campana.dataset.enlazada) return;
    campana.dataset.enlazada = '1';
    // Sin aviso del organigrama, la campana hace lo de siempre: no abre la lista, va directo a Contratos
    campana.addEventListener('show.bs.dropdown', e => {
        if (hayAvisoOrganigrama()) { pintarMenuCampana(); return; }
        e.preventDefault();
        irAContratos();
    });
    menu.addEventListener('click', e => {
        const it = e.target.closest('[data-aviso]');
        if (!it) return;
        e.preventDefault();
        if (it.dataset.aviso === 'contratos') irAContratos();
        if (it.dataset.aviso === 'organigrama') irAlOrganigrama(false);
    });
}
/**
 * Renderiza una fila de la tabla de vencimientos
 */
function renderVencimientoRow(emp, isProcessed) {
    const empData = btoa(unescape(encodeURIComponent(JSON.stringify(emp))));
    const frase = (t) => { const s = String(t || '').replace(/_/g, ' ').trim().toLowerCase(); return s.charAt(0).toUpperCase() + s.slice(1); };
    const est = String(emp.estado_vencimiento || '').toUpperCase();
    const tono = isProcessed ? 'ok' : (est === 'VENCIDO' || est === 'CRÍTICO') ? 'mal' : (est === 'ALERTA LEGAL') ? 'atn' : (est === 'PRÓXIMO') ? 'prox' : 'neu';
    const estadoText = isProcessed ? frase(emp.decision_actual || 'Decidido') : (est === 'INFO. PENDIENTE' ? 'Falta información' : frase(emp.estado_vencimiento));
    const d = emp.dias_restantes;
    const quedan = d === undefined || d === null ? '—' : d < 0 ? `Vencido hace ${Math.abs(d)} ${Math.abs(d) === 1 ? 'día' : 'días'}` : d === 0 ? 'Vence hoy' : `${d} ${d === 1 ? 'día' : 'días'}`;
    const lugar = [emp.area, emp.cargo].filter(Boolean).join(' · ') || '—';

    return `
        <tr class="${isProcessed ? 'ct-hecho' : ''}">
            <td>
                <div class="ct-nombre">${window.nombreTitulo(emp.nombre_completo)}</div>
                <div class="ct-lugar">${lugar}</div>
            </td>
            <td class="ct-contrato">N° ${emp.cant_contratos || 1}<span> · ${frase(emp.tipo_contrato) || '—'}</span></td>
            <td class="ct-fecha">${window.formatFechaDDMMYYYY(emp.fecha_salida) || 'Sin definir'}</td>
            <td class="ct-quedan${!isProcessed && d !== undefined && d !== null && d <= 5 ? ' ct-pronto' : ''}">${quedan}</td>
            <td><span class="ct-chip ct-${tono}">${estadoText}</span></td>
            <td class="text-end">
                ${isProcessed ? `
                    <button class="btn btn-light btn-sm btn-procesar-venc" data-emp="${empData}">Ver</button>
                ` : `
                    <button class="btn btn-primary btn-sm btn-procesar-venc" data-emp="${empData}">Procesar</button>
                `}
            </td>
        </tr>
    `;
}

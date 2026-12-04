"""
Main Entry Point - FastAPI Application
Sistema de Gestión de Asistencia
Python 3.13.11 - Async/Await
"""

from fastapi import FastAPI, status, Request
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse, Response, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pathlib import Path
from loguru import logger
import sys
import uuid
import os

# Identificador único de ejecución para cache busting agnóstico
STARTUP_ID = f"{str(uuid.uuid4())[:8]}_v69_acta_entrega_diaria_art160"

# Add project root to path for direct execution
project_root = str(Path(__file__).parent.parent)
if project_root not in sys.path:
    sys.path.insert(0, project_root)

from backend.core.config import settings
from backend.core.events import lifespan
from backend.core.database import db


# Importar routers
from backend.routers import empleados, sync, turnos, asistencia, configuracion, reportes, dashboard_api, startup, auth, seguridad, cierre, productos_4, porteria, articulo22, visitas, porteria_proveedores, llaves, flota, reglas_marcas, cuadre
from backend.core.sys_utils import kill_process_on_port



# ============================================
# CONFIGURAR LOGGING
# ============================================

def configure_logging():
    """Configura loguru con soporte seguro para multiprocesos en Windows"""
    logger.remove()  # Remover handler por defecto
    # Console handler
    if sys.stdout is not None:
        if sys.platform == "win32":
            try:
                sys.stdout.reconfigure(encoding='utf-8')
            except Exception:
                pass
        
        logger.add(
            sys.stdout,
            colorize=True,
            format="<green>{time:YYYY-MM-DD HH:mm:ss}</green> | <level>{level: <8}</level> | <cyan>{name}</cyan>:<cyan>{function}</cyan>:<cyan>{line}</cyan> - <level>{message}</level>",
            level=settings.LOG_LEVEL,
            enqueue=True  # Thread-safe/Async-safe
        )

    # Archivo de registro. En el servidor (Linux) se corta cada día y se borran los viejos (LOG_ROTATION y
    # LOG_RETENTION). En Windows no se corta: con la recarga automática el archivo queda tomado (WinError 32).
    # diagnose=False: ante un error no se escriben los valores de las variables, que pueden traer datos de personas.
    corte = {} if sys.platform == "win32" else {"rotation": settings.LOG_ROTATION, "retention": settings.LOG_RETENTION}
    logger.add(
        settings.log_file_path,
        format="{time:YYYY-MM-DD HH:mm:ss} | {level: <8} | {name}:{function}:{line} - {message}",
        level=settings.LOG_LEVEL,
        enqueue=True,
        backtrace=True,
        diagnose=False,
        **corte
    )

configure_logging()



# ============================================
# CREAR APLICACIÓN FASTAPI
# ============================================


app = FastAPI(
    title=settings.APP_NAME,
    description="Sistema integral de gestión de asistencia con sincronización automática desde reloj control biométrico",
    version=settings.APP_VERSION,
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_url="/openapi.json",
    lifespan=lifespan,  # Lifecycle events
    debug=settings.DEBUG
)


# ============================================
# MIDDLEWARE
# ============================================

# CORS Middleware (Permitir cualquier origen local o puerto como http://localhost:8099)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Compresión gzip (JSON de la matriz de marcaciones ~1.4 MB → ~150 KB; también JS/CSS/HTML).
# Starlette excluye text/event-stream, así que los SSE de sync no se ven afectados.
app.add_middleware(GZipMiddleware, minimum_size=1024, compresslevel=5)

class _TiempoPeticionMiddleware:
    """ASGI puro (sin BaseHTTPMiddleware, casi sin costo): agrega Server-Timing a las respuestas de /api y deja en el log
    un WARNING con la ruta cuando una petición tarda más de SLOW_REQUEST_MS (por defecto 700 ms)."""
    def __init__(self, app, umbral_ms: int = 700):
        self.app = app
        self.umbral = umbral_ms

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not scope.get("path", "").startswith("/api/"):
            return await self.app(scope, receive, send)
        import time as _t
        t0 = _t.perf_counter()
        estado = {"code": 0}

        async def send_wrap(message):
            if message["type"] == "http.response.start":
                estado["code"] = message.get("status", 0)
                ms = (_t.perf_counter() - t0) * 1000
                headers = list(message.get("headers", []))
                headers.append((b"server-timing", f"app;dur={ms:.0f}".encode()))
                message = {**message, "headers": headers}
            await send(message)

        try:
            await self.app(scope, receive, send_wrap)
        finally:
            ms = (_t.perf_counter() - t0) * 1000
            if ms >= self.umbral:
                q = scope.get("query_string", b"").decode("latin-1")[:120]
                logger.warning(f"🐢 Petición lenta {ms:.0f} ms · {scope.get('method')} {scope.get('path')}{'?' + q if q else ''} · HTTP {estado['code']}")

import os as _os
app.add_middleware(_TiempoPeticionMiddleware, umbral_ms=int(_os.environ.get("SLOW_REQUEST_MS", "700")))

# Cabeceras de seguridad en TODA respuesta (ASGI puro, sin costo). Sin CSP a propósito: la app usa scripts y estilos en línea.
_CABECERAS_SEGURIDAD = [
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"SAMEORIGIN"),
    (b"referrer-policy", b"strict-origin-when-cross-origin"),
    (b"strict-transport-security", b"max-age=31536000"),  # el navegador la ignora sobre http (solo vale en https)
]

class _CabecerasSeguridadMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        async def send_wrap(message):
            if message["type"] == "http.response.start":
                existentes = {k.lower() for k, _ in message.get("headers", [])}
                extra = [h for h in _CABECERAS_SEGURIDAD if h[0] not in existentes]
                message = {**message, "headers": list(message.get("headers", [])) + extra}
            await send(message)

        await self.app(scope, receive, send_wrap)

app.add_middleware(_CabecerasSeguridadMiddleware)

# Montar frontend (archivos estáticos)
frontend_path = Path(__file__).parent.parent / "frontend"
if frontend_path.exists():
    from backend.services.static_files import CachedStaticFiles

    app.mount("/static", CachedStaticFiles(directory=str(frontend_path)), name="static")
    # Configurar Jinja2 Templates para cache busting dinámico
    templates = Jinja2Templates(directory=str(frontend_path))
    logger.info(f"Frontend montado en /static desde {frontend_path}")
else:
    templates = None
    logger.warning("Frontend no encontrado, templates no disponibles")


# Request logging middleware (opcional)
@app.middleware("http")
async def log_requests(request, call_next):
    """Log cada request"""
    logger.debug(f"Request: {request.method} {request.url.path}")
    response = await call_next(request)
    logger.debug(f"Response: {response.status_code}")
    return response


# ============================================
# EXCEPTION HANDLERS
# ============================================

@app.exception_handler(Exception)
async def global_exception_handler(request, exc):
    """Handler global para excepciones no manejadas"""
    logger.error(f"Excepción no manejada: {exc}", exc_info=True)
    
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={
            "error": "Internal server error",
            "message": str(exc) if settings.DEBUG else "An error occurred"
        }
    )


# ============================================
# ROUTERS
# ============================================

# Incluir router de inicio (Splash Screen)
app.include_router(startup.router, prefix="/api/startup", tags=["startup"])

# Incluir router de autenticación
app.include_router(auth.router, prefix="/api", tags=["auth"])

# Incluir router de seguridad / auditoria
app.include_router(seguridad.router, prefix="/api", tags=["seguridad"])

# Incluir router de configuración
app.include_router(configuracion.router, prefix="/api", tags=["configuracion"])

# Incluir router de empleados
app.include_router(empleados.router, prefix="/api", tags=["empleados"])

# Incluir router de sincronización
app.include_router(sync.router, prefix="/api", tags=["sync"])
app.include_router(turnos.router, prefix="/api", tags=["turnos"])
app.include_router(asistencia.router, prefix="/api", tags=["asistencia"])
app.include_router(cierre.router, prefix="/api", tags=["cierre"])
app.include_router(reportes.router, prefix="/api", tags=["reportes"])
app.include_router(dashboard_api.router, prefix="/api/dashboard", tags=["dashboard"])
app.include_router(productos_4.router, prefix="/api", tags=["4 Productos"])
app.include_router(porteria.router, prefix="/api", tags=["Portería"])
app.include_router(articulo22.router, prefix="/api", tags=["Artículo 22"])
app.include_router(visitas.router, prefix="/api", tags=["Control de Visitas"])
app.include_router(porteria_proveedores.router, prefix="/api", tags=["Ingreso de Proveedores"])
app.include_router(llaves.router, prefix="/api", tags=["Entrega de Llaves"])
app.include_router(flota.router, prefix="/api", tags=["Flota Aguacol"])
app.include_router(reglas_marcas.router, prefix="/api", tags=["Reglas de marcaciones"])
app.include_router(cuadre.router, prefix="/api", tags=["Cuadre"])
from backend.routers import mapa_codigo  # noqa: E402  (Configuración → Mapa del código, solo súper administrador)
app.include_router(mapa_codigo.router, prefix="/api", tags=["Mapa del código"])
from backend.routers import whatsapp  # noqa: E402  (vinculación y prueba del número de avisos)
app.include_router(whatsapp.router, prefix="/api", tags=["WhatsApp"])
from backend.routers import organigrama  # noqa: E402  (módulo Organigrama, 02-12-2026)
app.include_router(organigrama.router, prefix="/api", tags=["Organigrama"])


# ============================================
# ENDPOINTS BÁSICOS
# ============================================

from fastapi.responses import FileResponse

@app.get("/favicon.ico", include_in_schema=False)
async def favicon():
    favicon_path = Path(__file__).parent.parent / "frontend" / "favicon.ico"
    if favicon_path.exists():
        return FileResponse(favicon_path)
    return Response(status_code=status.HTTP_204_NO_CONTENT)

@app.get("/manifest.json", include_in_schema=False)
async def manifest():
    manifest_path = Path(__file__).parent.parent / "frontend" / "manifest.json"
    if manifest_path.exists():
        return FileResponse(manifest_path, media_type="application/manifest+json")
    return Response(status_code=status.HTTP_404_NOT_FOUND)

@app.get("/sw.js", include_in_schema=False)
async def service_worker():
    sw_path = Path(__file__).parent.parent / "frontend" / "sw.js"
    if sw_path.exists():
        return FileResponse(sw_path, media_type="application/javascript",
                          headers={"Service-Worker-Allowed": "/"})
    return Response(status_code=status.HTTP_404_NOT_FOUND)

@app.get("/manual-180h", include_in_schema=False)
@app.get("/manual-choferes", include_in_schema=False)
async def manual_choferes_180h():
    manual_path = Path(__file__).parent.parent / "frontend" / "manual_choferes_180h.html"
    if manual_path.exists():
        return FileResponse(manual_path, media_type="text/html; charset=utf-8")
    return Response(status_code=status.HTTP_404_NOT_FOUND)

# 🥚
@app.get("/huevo_{n}.jpg", include_in_schema=False)
@app.get("/huevo.jpg", include_in_schema=False)
async def huevo_pascua(n: int = 1):
    base = Path(__file__).parent.parent / "frontend"
    img = base / f"huevo_{n}.jpg"
    if img.exists():
        return FileResponse(img, media_type="image/jpeg")
    # Fallback a huevo_1
    fallback = base / "huevo_1.jpg"
    if fallback.exists():
        return FileResponse(fallback, media_type="image/jpeg")
    return Response(status_code=status.HTTP_204_NO_CONTENT)

# 🎵
@app.get("/cancion.mp3", include_in_schema=False)
async def cancion_pascua():
    base = Path(__file__).parent.parent / "frontend"
    mp3 = base / "cancion.mp3"
    if mp3.exists():
        return FileResponse(mp3, media_type="audio/mpeg")
    return Response(status_code=status.HTTP_204_NO_CONTENT)

@app.get("/.well-known/appspecific/com.chrome.devtools.json", include_in_schema=False)
async def chrome_devtools_json():
    """Silencia la petición automática de Chrome DevTools"""
    return {}

@app.get("/", tags=["Root"])
async def root(request: Request):
    """
    Endpoint raíz - Renderiza template con versión dinámica para cache busting
    """
    # Use the already defined frontend_path
    frontend_index = frontend_path / "index.html"
    if templates and frontend_index.exists():
        return templates.TemplateResponse(
            "index.html",
            {
                "request": request,
                "version": settings.APP_VERSION,
                "startup_id": STARTUP_ID
            },
            headers={
                "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
                "Pragma": "no-cache",
                "Expires": "0"
            }
        )
    
    return {
        "app": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "environment": settings.APP_ENV,
        "status": "running",
        "docs": "/docs",
        "frontend": "/static/index.html"
    }

_NO_CACHE = {
    "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
    "Pragma": "no-cache",
    "Expires": "0"
}


@app.get("/login", tags=["Root"], include_in_schema=False)
async def login_page(request: Request):
    """Pantalla de inicio de sesion (direccion limpia: /login)."""
    return templates.TemplateResponse(
        "login.html",
        {"request": request, "version": settings.APP_VERSION, "startup_id": STARTUP_ID},
        headers=_NO_CACHE
    )


@app.get("/login.html", tags=["Root"], include_in_schema=False)
async def login_html_redirect():
    """Compatibilidad: enlaces guardados a /login.html pasan a /login."""
    return RedirectResponse(url="/login", status_code=301)


@app.get("/index.html", tags=["Root"], include_in_schema=False)
async def index_redirect():
    """Compatibilidad: /index.html pasa a la raiz (/), para mostrar la direccion sin el nombre del archivo."""
    return RedirectResponse(url="/", status_code=301)


@app.get("/api/version", tags=["Health"], include_in_schema=False)
async def app_version():
    """Identificador de arranque de esta instancia. Las pestañas abiertas lo comparan con el suyo y avisan
    "hay una versión nueva" cuando cambia (ver frontend/js/update_banner.js)."""
    return JSONResponse({"build": STARTUP_ID}, headers={"Cache-Control": "no-store"})





@app.get("/health", tags=["Health"])
async def health_check():
    """
    Health check completo del sistema
    """
    # Database health
    db_health = await db.health_check()
    
    return {
        "status": "healthy" if db_health["status"] == "healthy" else "unhealthy",
        "app": {
            "name": settings.APP_NAME,
            "version": settings.APP_VERSION,
            "environment": settings.APP_ENV
        },
        "database": db_health,
        "features": {
            "horas_extras": settings.FEATURE_HORAS_EXTRAS,
            "reportes_avanzados": settings.FEATURE_REPORTES_AVANZADOS,
            "notificaciones_email": settings.FEATURE_NOTIFICACIONES_EMAIL,
            "exportar_pdf": settings.FEATURE_EXPORTAR_PDF
        },
        "scraper": {
            "enabled": settings.SCRAPER_ENABLED,
            "interval_minutes": settings.SCRAPER_INTERVAL_MINUTES
        }
    }


@app.get("/config", tags=["Config"])
async def get_config():
    """
    Obtener configuración pública del sistema
    (Solo información no sensible)
    """
    return {
        "app_name": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "environment": settings.APP_ENV,
        "timezone": settings.TIMEZONE,
        "features": {
            "horas_extras": settings.FEATURE_HORAS_EXTRAS,
            "reportes_avanzados": settings.FEATURE_REPORTES_AVANZADOS,
            "notificaciones_email": settings.FEATURE_NOTIFICACIONES_EMAIL,
            "exportar_pdf": settings.FEATURE_EXPORTAR_PDF
        }
    }




@app.get("/ping", tags=["Health"])
async def ping():
    """
    Ping simple para verificar que la API responde
    """
    return {"ping": "pong"}


# ============================================
# MAIN - Para ejecutar con Python directamente
# ============================================

if __name__ == "__main__":
    import uvicorn
    import time
    
    es_escritorio_windows = os.name == "nt"
    port = int(os.environ.get("PORT", settings.API_PORT))
    
    if es_escritorio_windows:
        # Solo en ejecución local (Windows): limpiar puerto y abrir navegador
        import webbrowser
        import threading
        
        def open_browser():
            """Abrir navegador de forma inteligente (polling al status de inicio)"""
            host = settings.API_HOST
            if host == "0.0.0.0":
                host = "localhost"
            url = f"http://{host}:{port}"
            
            import urllib.request
            import json
            status_url = f"{url}/api/startup/status"
            
            for _ in range(60):
                try:
                    req = urllib.request.Request(status_url)
                    with urllib.request.urlopen(req, timeout=1) as response:
                        if response.status == 200:
                            data = json.loads(response.read().decode())
                            if data.get("ready"):
                                break
                except Exception:
                    pass
                time.sleep(0.5)

            logger.info(f"--- Intentando abrir navegador en {url}...")
            try:
                webbrowser.open(url)
            except Exception as e:
                logger.error(f"No se pudo abrir el navegador: {e}")

        try:
            if kill_process_on_port(port):
                logger.info(f"--- Puerto {port} limpiado y listo.")
            else:
                logger.info(f"ℹ️ El puerto {port} estaba libre.")
        except Exception as e:
            logger.warning(f"Advertencia al limpiar puertos: {e}")
        
        time.sleep(1)
        threading.Thread(target=open_browser, daemon=True).start()
    
    logger.info(f"--- Iniciando servidor en {settings.API_HOST}:{port}")
    
    uvicorn.run(
        "backend.main:app",
        host=settings.API_HOST,
        port=port,
        reload=settings.API_RELOAD and settings.is_development,
        log_level=settings.LOG_LEVEL.lower(),
        access_log=True
    )

# Recarga del servidor gatillada para cache-busting de flota_ui.js


from pydantic import BaseModel
from typing import Any, Optional
from datetime import datetime

class PeriodoRRHHBase(BaseModel):
    mes_cierre: str
    fecha_inicio: str  # YYYY-MM-DD
    fecha_fin: str     # YYYY-MM-DD
    activo: Optional[int] = 0
    estado: Optional[str] = "abierto"  # 'abierto' o 'cerrado'
    # Fechas propias del Fill Rate, un lunes y un domingo, aparte de la asistencia (dueño, 26-12-2026); None: las automáticas.
    # En un pedido que no las trae (una página abierta de antes) se conservan las que estaban
    fill_rate_desde: Optional[str] = None
    fill_rate_hasta: Optional[str] = None

class PeriodoRRHHCreate(PeriodoRRHHBase):
    pass

class PeriodoRRHHResponse(PeriodoRRHHBase):
    id: int
    created_at: datetime
    areas_cerradas: Optional[list[str]] = []
    areas_pendientes: Optional[list[str]] = []
    # Cada área cerrada: {"fecha": "AAAA-MM-DD", "por": usuario, "informes": [{"tipo", "titulo"}]} (Tramos de cierre)
    cierres: Optional[dict[str, dict[str, Any]]] = {}

    # Qué semanas del Fill Rate paga el tramo: {"bono", "desde", "hasta", "semanas", "propia"} (None si no hay bono semanal)
    fill_rate: Optional[dict[str, Any]] = None

    class Config:
        from_attributes = True

"""Acceso a los servicios creados en create_app; los tests construyen la app con sus propias rutas."""
import secrets
from fastapi import Header,HTTPException,Request
from app.services.engines import EngineService
from app.services.results import ResultStore
from app.services.samples import SampleRepository

def get_engines(request:Request)->EngineService:return request.app.state.engines
def get_results(request:Request)->ResultStore:return request.app.state.results
def get_samples(request:Request)->SampleRepository:return request.app.state.samples

def require_specialist(request:Request,x_clave_especialista:str=Header(default='')):
    """La revision de especialista exige su propia clave (CLAVE_ESPECIALISTA), distinta de la clave de uso.
    Sin clave configurada (desarrollo y pruebas) no se exige."""
    key=request.app.state.specialist_key
    if key and not secrets.compare_digest(x_clave_especialista.encode(),key.encode()):
        raise HTTPException(403,'Clave de especialista invalida o ausente')

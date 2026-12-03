"""Acceso a los servicios creados en create_app; los tests construyen la app con sus propias rutas."""
import secrets
from fastapi import Depends,Header,HTTPException,Request
from app.services.auth import Authenticator,User
from app.services.engines import EngineService
from app.services.results import ResultStore
from app.services.samples import SampleRepository

def get_engines(request:Request)->EngineService:return request.app.state.engines
def get_results(request:Request)->ResultStore:return request.app.state.results
def get_samples(request:Request)->SampleRepository:return request.app.state.samples
def get_auth(request:Request)->Authenticator:return request.app.state.auth

def get_lab(request:Request):
    lab=request.app.state.lab
    if lab is None:raise HTTPException(404,'La gestion del laboratorio solo existe con cuentas (AUTH_MODE=cognito)')
    return lab

def get_power(request:Request):
    power=request.app.state.power
    if power is None:raise HTTPException(404,'Solo disponible en el servidor de AWS con cuentas')
    return power

def get_user(request:Request)->User:
    """Quien hace el pedido. El gateway ya rechazo a quien no tiene sesion; aqui se vuelve a leer (con cache)."""
    user=request.app.state.auth.user(request.scope)
    if user is None:raise HTTPException(401,'Inicia sesion para continuar')
    return user

def require(permission):
    """Dependencia que exige un permiso del rol (ver PERMISSIONS en app.services.auth)."""
    def check(user:User=Depends(get_user))->User:
        if not user.can(permission):raise HTTPException(403,'Tu rol no permite esta accion')
        return user
    return check

def require_specialist(request:Request,x_clave_especialista:str=Header(default=''),user:User=Depends(get_user))->User:
    """Revision de especialista. Con cuentas: el rol especialista. Sin cuentas: su propia clave (CLAVE_ESPECIALISTA),
    distinta de la clave de uso; sin clave configurada (desarrollo y pruebas) no se exige."""
    if request.app.state.auth.cognito:
        if not user.can('revisar'):raise HTTPException(403,'Solo el rol Especialista registra revisiones')
        return user
    key=request.app.state.specialist_key
    if key and not secrets.compare_digest(x_clave_especialista.encode(),key.encode()):
        raise HTTPException(403,'Clave de especialista invalida o ausente')
    return user

def signature(user:User,typed:str)->str:
    """Nombre que firma un cambio: con cuentas, el de la cuenta (no se puede escribir otro); sin cuentas, el escrito."""
    return user.name if user.authenticated else typed

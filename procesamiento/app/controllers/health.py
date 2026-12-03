from fastapi import APIRouter,Depends,Request
from app.dependencies import get_engines,require_specialist
from app.services.engines import EngineService
router=APIRouter(tags=['Estado'])

@router.get('/health')
def health(request:Request,engines:EngineService=Depends(get_engines)):
    """Estado del modelo y como se entra (auth.mode 'clave' o 'cognito' con los datos publicos del login)."""
    return {'ready':bool(engines.model),'engines':engines.engines,'default_engine':engines.engines[0] if engines.engines else None,
            'neural_model':'ColonyGroundedSAM2','device':engines.device,'neural_error':engines.error,
            'specialist_key_required':bool(request.app.state.specialist_key),'auth':request.app.state.auth.settings.public()}

@router.get('/specialist',dependencies=[Depends(require_specialist)])
def specialist():
    """Comprueba la clave de especialista (o el rol, con cuentas) antes de habilitar la revision en la PWA."""
    return {'ok':True}

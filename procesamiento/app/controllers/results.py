from fastapi import APIRouter,Depends,HTTPException
from fastapi.responses import FileResponse
from app.dependencies import get_results,require,require_specialist,signature
from app.services.auth import User
from app.schemas.results import PlateUfc,Review
from app.services.results import ResultNotFound,ResultStore
router=APIRouter(prefix='/results',tags=['Resultados'])

@router.get('/{analysis_id}/cambios',dependencies=[Depends(require('auditar'))])
def changes(analysis_id:str,results:ResultStore=Depends(get_results)):
    """Historial de cambios de la placa (analisis, datos de muestra, UFC, revisiones) y si la cadena de huellas esta intacta."""
    try:return results.changes(analysis_id)
    except ResultNotFound:raise HTTPException(404,'No encontrado') from None

@router.get('/{analysis_id}/versiones',dependencies=[Depends(require('ver'))])
def versions(analysis_id:str,results:ResultStore=Depends(get_results)):
    try:return results.versions(analysis_id)
    except ResultNotFound:raise HTTPException(404,'No encontrado') from None

@router.get('/{analysis_id}/{name}',dependencies=[Depends(require('ver'))])
def result_file(analysis_id:str,name:str,results:ResultStore=Depends(get_results)):
    try:return FileResponse(results.path(analysis_id,name),headers={'Cache-Control':'no-store'} if name.endswith(('.json','.jsonl')) else None)
    except ResultNotFound:raise HTTPException(404,'No encontrado') from None

@router.post('/{analysis_id}/review')
def review(analysis_id:str,data:Review,results:ResultStore=Depends(get_results),user:User=Depends(require_specialist)):
    """Revision de especialista: se agrega a la auditoria del analisis. No cambia el conteo de la IA ni el UFC."""
    data=data.model_copy(update={'reviewer':signature(user,data.reviewer)})
    try:return results.save_review(analysis_id,data)
    except ResultNotFound:raise HTTPException(404,'No encontrado') from None
    except ValueError as exc:raise HTTPException(400,str(exc)) from exc

@router.post('/{analysis_id}/ufc')
def ufc(analysis_id:str,data:PlateUfc,results:ResultStore=Depends(get_results),user:User=Depends(require('analizar'))):
    """Calcula UFC/mL o UFC/g de esta placa con el conteo de la IA y lo agrega al historial."""
    data=data.model_copy(update={'sample':data.sample.model_copy(update={'responsible':signature(user,data.sample.responsible)})})
    try:return results.save_ufc(analysis_id,data)
    except ValueError as exc:raise HTTPException(400,str(exc)) from exc
    except ResultNotFound:raise HTTPException(404,'No encontrado') from None

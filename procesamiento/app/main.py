"""Construccion de la API: servicios en app.state y un router por controlador."""
from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI
from app.config import OUTPUT,SAMPLES_DB,WEB_DIR
from app.controllers import analysis,health,history,lab,results,samples,session,ufc
from app.services.auth import Authenticator,AuthSettings
from app.services.engines import EngineService,default_hybrid_factory
from app.services.lab import LabDirectory,ServerPower
from app.services.login import CognitoLogin
from app.services.results import ResultStore
from app.services.samples import SampleRepository
from app.web import ApiGateway,SPAStaticFiles

TAGS=[{'name':'Estado'},{'name':'Cuenta','description':'Sesion con cuenta de Cognito (AUTH_MODE=cognito).'},
      {'name':'Laboratorio','description':'Miembros y roles del laboratorio. Solo Administracion del laboratorio.'},
      {'name':'Analisis'},{'name':'Resultados'},
      {'name':'Historial','description':'Analisis guardados con su revision y su calculo de UFC; exportable a CSV.'},
      {'name':'Calculo de UFC','description':'UFC/mL o UFC/g a partir de diluciones y conteos, sin guardar.'},
      {'name':'Muestras (en desarrollo)','description':'Muestras con varias diluciones. Aun no validado ni usado por la PWA.'}]

def create_app(output=OUTPUT,samples_db=SAMPLES_DB,hybrid_factory=default_hybrid_factory,use_hybrid=None,web_dir=WEB_DIR,access_key=None,
               specialist_key=None,auth_settings:AuthSettings|None=None,token_verifier=None,lab_directory=None,login_service=None,
               server_power=None):
    """web_dir sirve la PWA compilada en el mismo puerto.
    Sin cuentas (auth_settings ausente o modo 'clave'): access_key exige una clave en cada ruta de la API y
    specialist_key una segunda clave para registrar revisiones de especialista.
    Con cuentas (modo 'cognito'): cada pedido trae la sesion de Cognito y el rol decide que se puede hacer;
    token_verifier, lab_directory, login_service y server_power se reemplazan en los tests."""
    engines=EngineService(hybrid_factory,True if use_hybrid is None else use_hybrid)
    auth=Authenticator(auth_settings,access_key=access_key,verifier=token_verifier,
                       revocations_path=Path(output).parent/'sesiones_revocadas.json')
    settings=auth.settings
    if auth.cognito:
        lab_directory=lab_directory or LabDirectory(settings.user_pool_id,settings.region)
        login_service=login_service or CognitoLogin(settings.region,settings.client_id)
        if server_power is None and settings.instance_id:
            server_power=ServerPower(settings.instance_id,settings.region,settings.power_url)

    @asynccontextmanager
    async def lifespan(app):
        await engines.start()
        yield
        engines.stop()

    app=FastAPI(title='Conteo de colonias - MVP',version='0.6.0',lifespan=lifespan,openapi_tags=TAGS)
    app.state.engines=engines
    app.state.auth=auth
    app.state.lab=lab_directory if auth.cognito else None
    app.state.login=login_service if auth.cognito else None
    app.state.power=server_power if auth.cognito else None
    app.state.specialist_key=None if auth.cognito else specialist_key
    app.state.results=ResultStore(output)
    app.state.samples=SampleRepository(samples_db)
    for controller in (health,session,lab,analysis,results,history,ufc,samples):app.include_router(controller.router)
    app.add_middleware(ApiGateway,auth=auth)
    if web_dir and (Path(web_dir)/'index.html').is_file():
        # Mounted last: API routes and /docs match first, everything else is the PWA.
        app.mount('/',SPAStaticFiles(directory=web_dir,html=True),name='pwa')
    return app

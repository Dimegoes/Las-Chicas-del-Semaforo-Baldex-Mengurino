"""Servir la PWA y la API desde un mismo servidor: un solo puerto y un solo link para PC y celulares."""
import json
from starlette.exceptions import HTTPException
from starlette.staticfiles import StaticFiles

# Rutas de la API (sin el prefijo /api). Todo lo demas son archivos de la PWA.
API_PREFIXES=('/health','/analyze','/results','/history','/samples','/ufc','/specialist','/session','/lab',
              '/docs','/redoc','/openapi.json')

def is_api(path):
    """Ruta de la API: el prefijo completo o seguido de '/'. Asi /laboratorio (pagina de la PWA) no choca con /lab."""
    return any(path==p or path.startswith(p+'/') for p in API_PREFIXES)

class SPAStaticFiles(StaticFiles):
    """Archivos de la PWA; una ruta desconocida (/resultado/abc) devuelve index.html para que la resuelva React."""
    async def get_response(self,path,scope):
        try:response=await super().get_response(path,scope)
        except HTTPException as exc:
            if exc.status_code!=404:raise
            response=await super().get_response('index.html',scope)
        if path in ('','index.html','sw.js','registerSW.js') or response.headers.get('content-type','').startswith('text/html'):
            response.headers['Cache-Control']='no-cache'
        return response

class ApiGateway:
    """La PWA llama a /api/...: se quita el prefijo para usar las mismas rutas que /docs y los tests.
    Toda ruta de la API exige un usuario autorizado (ver app.services.auth.Authenticator): en modo clave el encabezado
    X-Clave o ?clave= (las imagenes no pueden enviar encabezados); en modo cognito la cookie de sesion o un Bearer.
    En modo cognito /health y /session quedan abiertas para poder mostrar el login."""
    def __init__(self,app,auth):
        self.app=app;self.auth=auth

    async def __call__(self,scope,receive,send):
        if scope['type']=='http':
            path=scope['path']
            if path=='/api' or path.startswith('/api/'):
                path=path[4:] or '/'
                scope=dict(scope,path=path,raw_path=path.encode())
            if is_api(path) and not self.auth.is_public(path) and self.auth.user(scope) is None:
                detail='Inicia sesion para continuar' if self.auth.cognito else 'Clave de acceso invalida o ausente'
                body=json.dumps({'detail':detail}).encode()
                await send({'type':'http.response.start','status':401,
                            'headers':[(b'content-type',b'application/json'),(b'content-length',str(len(body)).encode())]})
                await send({'type':'http.response.body','body':body})
                return
        await self.app(scope,receive,send)

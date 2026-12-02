"""Rutas y limites de la API local."""
from pathlib import Path
import os
ROOT=Path(__file__).resolve().parent.parent
OUTPUT=ROOT/'resultados/api'
SAMPLES_DB=ROOT/'resultados/muestras.db'
MAX_BYTES=20*1024*1024
MAX_PIXELS=60_000_000
RESULT_FILES=('foto_conteo.jpg','foto_original.jpg','foto_resultado.json','foto_segments.png','foto_instances.png','foto_roi.png',
              'revision.json','revisiones.jsonl','integridad.json','cambios.jsonl','muestra.json','ufc.json','miniatura.jpg')
WEB_DIR=ROOT/'web'  # PWA compilada (npm run build en pwa/)

def access_key():
    """CLAVE_ACCESO protege la API cuando se abre a la red; sin ella la API queda libre (uso local)."""
    return os.environ.get('CLAVE_ACCESO') or None

def specialist_key():
    """CLAVE_ESPECIALISTA habilita la revision de especialista; sin ella cualquiera con acceso puede registrar revisiones."""
    return os.environ.get('CLAVE_ESPECIALISTA') or None

def auth_settings():
    """AUTH_MODE=cognito activa las cuentas (servidor en AWS); por defecto 'clave' (PC local y respaldo de emergencia)."""
    from app.services.auth import AuthSettings
    env=os.environ.get
    return AuthSettings(mode=(env('AUTH_MODE') or 'clave').strip().lower(),region=env('COGNITO_REGION',''),
                        user_pool_id=env('COGNITO_USER_POOL_ID',''),client_id=env('COGNITO_CLIENT_ID',''),
                        domain=env('COGNITO_DOMAIN',''),lab_name=env('NAWIA_LABORATORIO') or 'Laboratorio UNALM',
                        instance_id=env('NAWIA_INSTANCIA',''),power_url=env('NAWIA_URL_ENCENDER',''))

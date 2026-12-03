"""Punto de entrada de la API local. Iniciar con INICIAR_API.cmd o INICIAR.bat (raiz); documentacion /docs.
El codigo esta en app/: controllers (rutas), services (logica) y schemas (validacion).
Si existe web/ (PWA compilada) se sirve en el mismo puerto; CLAVE_ACCESO protege la API al abrirla a la red.
Con AUTH_MODE=cognito (servidor de AWS, /etc/nawia/cuentas.env) se entra con cuentas y roles en vez de claves."""
from app.config import WEB_DIR,access_key,auth_settings,specialist_key
from app.main import create_app

app=create_app(web_dir=WEB_DIR,access_key=access_key(),specialist_key=specialist_key(),auth_settings=auth_settings())

#!/bin/bash
# user-data de EC2 (cloud-init, se ejecuta una vez como root al crear la instancia Ubuntu 24.04).
# Clona el repositorio y ejecuta deploy/aws/instalar_servidor.sh. Registro: /var/log/nawia-instalacion.log
# desplegar.ps1 reemplaza estas dos lineas segun sus parametros -Repo y -Rama:
REPO_URL="https://github.com/renzo022010/Las-Chicas-del-Semaforo-Baldex-Mengurino.git"
RAMA="codex/mvp-colonias"
DOMINIO_PROPIO=""
set -euo pipefail
exec > >(tee -a /var/log/nawia-instalacion.log) 2>&1
if [ -n "$DOMINIO_PROPIO" ]; then mkdir -p /etc/nawia && echo "$DOMINIO_PROPIO" > /etc/nawia/dominio-propio; fi
apt-get update -q && apt-get install -y -q git
[ -d /opt/nawia/repo/.git ] || git clone --depth 1 --branch "$RAMA" "$REPO_URL" /opt/nawia/repo
bash /opt/nawia/repo/deploy/aws/instalar_servidor.sh

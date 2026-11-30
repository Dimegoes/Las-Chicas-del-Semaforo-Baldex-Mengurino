#!/bin/bash
# Instala y deja corriendo NawIA en un servidor Ubuntu 24.04 (por ejemplo EC2 m7i-flex.large, solo CPU).
# Lo llama user-data.sh al crear la instancia; tambien se puede ejecutar a mano con sudo.
#   - Motor IA en CPU (instalar.py --device cpu), modelo cargado una vez en memoria.
#   - Servicio systemd "nawia": uvicorn en 127.0.0.1:8000 con CLAVE_ACCESO y CLAVE_ESPECIALISTA.
#   - Caddy como proxy HTTPS con certificado automatico para <ip-publica>.sslip.io (sin comprar dominio).
#   - Comando "sudo nawia-enlaces": link con clave, QR, clave de especialista y estado.
# NAWIA_SIN_SERVICIOS=1 instala solo la app (sin swap, systemd ni Caddy): sirve para probar en un contenedor.
set -euo pipefail
trap 'echo "NAWIA_ERROR en la linea $LINENO (ver /var/log/nawia-instalacion.log)"' ERR

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
PROC="$REPO/procesamiento"
USUARIO=nawia
ETC=/etc/nawia

echo "== NawIA: dependencias del sistema"
export DEBIAN_FRONTEND=noninteractive
apt-get update -q
apt-get install -y -q python3 python3-venv python3-pip curl ca-certificates qrencode libglib2.0-0t64 libgomp1

if [ "${NAWIA_SIN_SERVICIOS:-0}" != "1" ] && ! swapon --show | grep -q /swapfile; then
  echo "== Memoria de intercambio de 4 GB (el modelo ocupa unos 3 GB de RAM; evita cierres en picos)"
  fallocate -l 4G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile
  grep -q '^/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi

id -u "$USUARIO" >/dev/null 2>&1 || useradd --system --home-dir "$REPO" --shell /usr/sbin/nologin "$USUARIO"
chown -R "$USUARIO:$USUARIO" "$REPO"
chmod 750 "$REPO"  # fotos y resultados: solo el usuario del servicio (y root) los leen

echo "== Motor IA en CPU (descarga ~1 GB de librerias y ~2,5 GB de pesos; verifica hashes SHA-256)"
cd "$PROC"
sudo -u "$USUARIO" -H env HOME="$REPO" python3 instalar.py --device cpu

echo "== Claves"
mkdir -p "$ETC"
[ -s "$ETC/clave" ] || python3 -c 'import secrets;print(secrets.token_urlsafe(9))' > "$ETC/clave"
[ -s "$ETC/clave_especialista" ] || python3 -c 'import secrets;print(secrets.token_urlsafe(6))' > "$ETC/clave_especialista"
cat > "$ETC/nawia.env" <<EOF
CLAVE_ACCESO=$(cat "$ETC/clave")
CLAVE_ESPECIALISTA=$(cat "$ETC/clave_especialista")
IA_DEVICE=cpu
OMP_NUM_THREADS=$(nproc)
MKL_NUM_THREADS=$(nproc)
PYTHONUTF8=1
EOF
chmod 700 "$ETC"; chmod 600 "$ETC"/*

if [ "${NAWIA_SIN_SERVICIOS:-0}" = "1" ]; then
  echo "== Instalacion de la app lista (sin servicios)."
  exit 0
fi

echo "== Servicio nawia"
cat > /etc/systemd/system/nawia.service <<EOF
[Unit]
Description=NawIA - conteo de colonias (API + PWA)
After=network-online.target
Wants=network-online.target

[Service]
User=$USUARIO
WorkingDirectory=$PROC
EnvironmentFile=$ETC/nawia.env
ExecStart=$PROC/.venv-neural/bin/python -X utf8 -m uvicorn api:app --host 127.0.0.1 --port 8000 --log-level warning
Restart=on-failure
RestartSec=5
TimeoutStartSec=900

[Install]
WantedBy=multi-user.target
EOF

echo "== Caddy (HTTPS automatico)"
if ! command -v caddy >/dev/null; then
  apt-get install -y -q debian-keyring debian-archive-keyring apt-transport-https gnupg
  curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' | gpg --batch --yes --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
  curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' > /etc/apt/sources.list.d/caddy-stable.list
  apt-get update -q && apt-get install -y -q caddy
fi

# El dominio sale de la IP publica en cada arranque: si la IP cambia, el certificado y el link se renuevan solos.
cat > /usr/local/bin/nawia-dominio <<'EOF'
#!/bin/bash
set -euo pipefail
TOKEN=$(curl -sf -X PUT http://169.254.169.254/latest/api/token -H 'X-aws-ec2-metadata-token-ttl-seconds: 60')
IP=$(curl -sf -H "X-aws-ec2-metadata-token: $TOKEN" http://169.254.169.254/latest/meta-data/public-ipv4)
DOMINIO="${IP//./-}.sslip.io"
if [ -f /etc/nawia/solo-http ]; then
  # Plan B si el certificado falla: HTTP simple en el puerto 80 (la app funciona; no se puede "instalar" la PWA).
  echo "http://$IP" > /etc/nawia/base
  printf ':80 {\n\treverse_proxy 127.0.0.1:8000\n}\n' > /etc/caddy/Caddyfile
  exit 0
fi
echo "https://$DOMINIO" > /etc/nawia/base
echo "$DOMINIO" > /etc/nawia/dominio
cat > /etc/caddy/Caddyfile <<CADDY
$DOMINIO {
	encode gzip
	request_body {
		max_size 25MB
	}
	# Sin limite de tiempo de respuesta: en CPU un analisis puede tardar minutos.
	reverse_proxy 127.0.0.1:8000
}
CADDY
EOF
chmod 755 /usr/local/bin/nawia-dominio
mkdir -p /etc/systemd/system/caddy.service.d
cat > /etc/systemd/system/caddy.service.d/nawia.conf <<'EOF'
[Service]
# "+" ejecuta el paso con permisos de root: escribe el Caddyfile antes de iniciar Caddy.
ExecStartPre=+/usr/local/bin/nawia-dominio
EOF

cat > /usr/local/bin/nawia-enlaces <<'EOF'
#!/bin/bash
# Uso: sudo nawia-enlaces   -> link de la app con clave, QR, clave de especialista y estado de los servicios.
B=$(cat /etc/nawia/base 2>/dev/null); K=$(cat /etc/nawia/clave)
URL="$B/?clave=$K"
echo; echo "  App (PC y celulares):   $URL"
echo "  Clave de especialista:  $(cat /etc/nawia/clave_especialista)   (no va en el link ni en el QR)"; echo
qrencode -t ansiutf8 "$URL"
echo "  Servicios: nawia=$(systemctl is-active nawia)  caddy=$(systemctl is-active caddy)"
echo -n "  Modelo: "; curl -s -H "X-Clave: $K" http://127.0.0.1:8000/health || echo "todavia cargando (espera 1-2 minutos)"
echo
EOF
chmod 755 /usr/local/bin/nawia-enlaces

cat > /usr/local/bin/nawia-nueva-clave-especialista <<'EOF'
#!/bin/bash
# Uso: sudo nawia-nueva-clave-especialista -> invalida la clave de especialista anterior y muestra la nueva.
set -euo pipefail
NUEVA=$(python3 -c 'import secrets;print(secrets.token_urlsafe(6))')
echo "$NUEVA" > /etc/nawia/clave_especialista
sed -i "s/^CLAVE_ESPECIALISTA=.*/CLAVE_ESPECIALISTA=$NUEVA/" /etc/nawia/nawia.env
systemctl restart nawia
echo "Nueva clave de especialista: $NUEVA"
echo "La anterior ya no sirve. El modelo tarda 1-2 min en volver a cargar."
EOF
chmod 755 /usr/local/bin/nawia-nueva-clave-especialista

systemctl daemon-reload
systemctl enable --now nawia
systemctl enable caddy && systemctl restart caddy

for i in $(seq 1 30); do [ -s "$ETC/base" ] && break; sleep 2; done
# Se muestran en la consola de EC2 (solo visible para la cuenta AWS) para que desplegar.ps1 los imprima.
echo "Link: $(cat "$ETC/base")/?clave=$(cat "$ETC/clave")"
echo "Clave de especialista: $(cat "$ETC/clave_especialista")"
echo "NAWIA_LISTO"

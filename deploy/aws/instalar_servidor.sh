#!/bin/bash
# Instala o actualiza NawIA en un servidor Ubuntu 24.04 de AWS (CPU, o GPU con la imagen "Deep Learning Base").
# Lo llama user-data.sh al crear la instancia y actualizar.ps1 al subir cambios; se puede repetir sin perder datos ni claves.
#   - Motor IA en GPU si hay NVIDIA (nvidia-smi), si no en CPU. Modelo cargado una vez en memoria.
#   - Servicio systemd "nawia": uvicorn en 127.0.0.1:8000 con CLAVE_ACCESO y CLAVE_ESPECIALISTA.
#   - Caddy como proxy HTTPS con certificado automatico para <ip-publica>.sslip.io (sin comprar dominio).
#   - Ahorro: se apaga a las 23:00 (hora de Lima) y tras 60 min sin uso. Se enciende a mano (encender.ps1).
#   - Comandos: sudo nawia-enlaces | sudo nawia-nueva-clave-especialista | sudo nawia-mantener-encendido si|no
# NAWIA_SIN_SERVICIOS=1 instala solo la app (sin swap, systemd ni Caddy): sirve para probar en un contenedor.
set -euo pipefail
trap 'echo "NAWIA_ERROR en la linea $LINENO (ver /var/log/nawia-instalacion.log)"' ERR

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
PROC="$REPO/procesamiento"
USUARIO=nawia
ETC=/etc/nawia
APT="apt-get -q -o DPkg::Lock::Timeout=600"  # al arrancar, Ubuntu puede estar actualizando paquetes: se espera

echo "== NawIA: dependencias del sistema"
export DEBIAN_FRONTEND=noninteractive
$APT update
$APT install -y python3 python3-venv python3-pip curl ca-certificates qrencode libglib2.0-0t64 libgomp1

if [ "${NAWIA_SIN_SERVICIOS:-0}" != "1" ] && ! swapon --show | grep -q /swapfile; then
  echo "== Memoria de intercambio de 4 GB (el modelo ocupa unos 3 GB de RAM; evita cierres en picos)"
  fallocate -l 4G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile
  grep -q '^/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi

id -u "$USUARIO" >/dev/null 2>&1 || useradd --system --home-dir "$REPO" --shell /usr/sbin/nologin "$USUARIO"
chown -R "$USUARIO:$USUARIO" "$REPO"
chmod 750 "$REPO"  # fotos y resultados: solo el usuario del servicio (y root) los leen

if command -v nvidia-smi >/dev/null && nvidia-smi -L >/dev/null 2>&1; then DEVICE=cuda; else DEVICE=cpu; fi
echo "== Motor IA en $DEVICE (descarga librerias y ~2,5 GB de pesos; verifica hashes SHA-256)"
cd "$PROC"
sudo -u "$USUARIO" -H env HOME="$REPO" python3 instalar.py --device "$DEVICE"

echo "== Claves"
mkdir -p "$ETC"
[ -s "$ETC/clave" ] || python3 -c 'import secrets;print(secrets.token_urlsafe(9))' > "$ETC/clave"
[ -s "$ETC/clave_especialista" ] || python3 -c 'import secrets;print(secrets.token_urlsafe(6))' > "$ETC/clave_especialista"
cat > "$ETC/nawia.env" <<EOF
CLAVE_ACCESO=$(cat "$ETC/clave")
CLAVE_ESPECIALISTA=$(cat "$ETC/clave_especialista")
IA_DEVICE=$DEVICE
OMP_NUM_THREADS=$(nproc)
MKL_NUM_THREADS=$(nproc)
PYTHONUTF8=1
EOF
# Apagado automatico: hora (zona de Lima) y minutos sin uso. Se conserva si ya existe (se puede editar a mano).
[ -s "$ETC/apagado.conf" ] || cat > "$ETC/apagado.conf" <<'EOF'
HORA_APAGADO=23:00
ZONA=America/Lima
MINUTOS_INACTIVIDAD=60
EOF
# Horarios en que NO se apaga por inactividad (ej. la feria). Lineas "AAAA-MM-DD HH:MM HH:MM" en hora de Lima.
[ -f "$ETC/ventanas-encendido" ] || cat > "$ETC/ventanas-encendido" <<'EOF'
# Feria de proyectos UNALM (la instancia se enciende sola a las 07:30 con EventBridge Scheduler)
2026-12-04 07:00 14:30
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
# Cuentas (Cognito): lo escribe deploy/aws/cuentas.ps1. Sin este archivo se usa la clave de acceso.
EnvironmentFile=-$ETC/cuentas.env
ExecStart=$PROC/.venv-neural/bin/python -X utf8 -m uvicorn api:app --host 127.0.0.1 --port 8000 --log-level warning
Restart=on-failure
RestartSec=5
TimeoutStartSec=900

[Install]
WantedBy=multi-user.target
EOF

echo "== Caddy (HTTPS automatico)"
if ! command -v caddy >/dev/null; then
  $APT install -y debian-keyring debian-archive-keyring apt-transport-https gnupg
  curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' | gpg --batch --yes --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
  curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' > /etc/apt/sources.list.d/caddy-stable.list
  $APT update && $APT install -y caddy
fi

# El dominio sale de la IP publica en cada arranque: si la IP cambia, el certificado y el link se renuevan solos.
# El registro de accesos (sin las consultas automaticas a /api/health) sirve para saber si alguien usa la app.
cat > /usr/local/bin/nawia-dominio <<'EOF'
#!/bin/bash
set -euo pipefail
TOKEN=$(curl -sf -X PUT http://169.254.169.254/latest/api/token -H 'X-aws-ec2-metadata-token-ttl-seconds: 60')
IP=$(curl -sf -H "X-aws-ec2-metadata-token: $TOKEN" http://169.254.169.254/latest/meta-data/public-ipv4)
DOMINIO="${IP//./-}.sslip.io"
# Dominio propio (ej. nawia.xyz) si se configuro con "sudo nawia-dominio-propio <dominio>"; su DNS debe apuntar a esta IP.
[ -s /etc/nawia/dominio-propio ] && DOMINIO=$(cat /etc/nawia/dominio-propio)
# Con dominio propio, <ip>.sslip.io sigue funcionando como respaldo (cada nombre tiene su propio certificado).
SITIO=$DOMINIO; [ "$DOMINIO" = "${IP//./-}.sslip.io" ] || SITIO="$DOMINIO, ${IP//./-}.sslip.io"
if [ -f /etc/nawia/solo-http ]; then
  # Plan B si el certificado falla: HTTP simple en el puerto 80 (la app funciona; no se puede "instalar" la PWA).
  SITIO=:80
  echo "http://$IP" > /etc/nawia/base
else
  echo "https://$DOMINIO" > /etc/nawia/base
fi
echo "$DOMINIO" > /etc/nawia/dominio
mkdir -p /var/log/caddy && chown caddy:caddy /var/log/caddy
cat > /etc/caddy/Caddyfile <<CADDY
$SITIO {
	encode gzip
	request_body {
		max_size 25MB
	}
	log_skip /api/health
	log {
		output file /var/log/caddy/nawia-acceso.log {
			roll_size 10MiB
			roll_keep 3
		}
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
# Uso: sudo nawia-enlaces   -> link de la app con clave, QR, clave de especialista y estado.
B=$(cat /etc/nawia/base 2>/dev/null); K=$(cat /etc/nawia/clave)
URL="$B/?clave=$K"
echo; echo "  App (PC y celulares):   $URL"
echo "  Clave de acceso:        $K   (si se abre la direccion sin el link, la app la pide)"
echo "  Clave de especialista:  $(cat /etc/nawia/clave_especialista)"; echo
qrencode -t ansiutf8 "$URL"
echo "  Servicios: nawia=$(systemctl is-active nawia)  caddy=$(systemctl is-active caddy)"
. /etc/nawia/apagado.conf
if [ -f /etc/nawia/mantener-encendido ]; then echo "  Apagado automatico: DESACTIVADO (sudo nawia-mantener-encendido no)"
else echo "  Apagado automatico: $HORA_APAGADO ($ZONA) y tras $MINUTOS_INACTIVIDAD min sin uso"; fi
if grep -q '^AUTH_MODE=cognito' /etc/nawia/cuentas.env 2>/dev/null; then
  echo "  Cuentas: ACTIVADAS (se entra con correo y contrasena; para volver a la clave: sudo nawia-cuentas no)"
fi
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

cat > /usr/local/bin/nawia-dominio-propio <<'EOF'
#!/bin/bash
# Uso: sudo nawia-dominio-propio nawia.xyz  -> usa ese dominio (su registro A debe apuntar a la IP de esta instancia)
#      sudo nawia-dominio-propio quitar     -> vuelve a <ip>.sslip.io
set -euo pipefail
case "${1:-}" in
  "") echo "uso: sudo nawia-dominio-propio <dominio>|quitar"; exit 2 ;;
  quitar) rm -f /etc/nawia/dominio-propio ;;
  *) echo "$1" | grep -Eq '^[a-z0-9.-]+\.[a-z]{2,}$' || { echo "Dominio no valido: $1 (solo letras, numeros, puntos y guiones)"; exit 2; }
     echo "$1" > /etc/nawia/dominio-propio ;;
esac
systemctl restart caddy
sleep 3
echo "Link nuevo: $(cat /etc/nawia/base)/?clave=$(cat /etc/nawia/clave)"
echo "El certificado HTTPS tarda 10-60 s la primera vez (ver: sudo journalctl -u caddy -n 30)."
EOF
chmod 755 /usr/local/bin/nawia-dominio-propio

cat > /usr/local/bin/nawia-cuentas <<'EOF'
#!/bin/bash
# Uso: sudo nawia-cuentas si  -> entrar con cuentas (Cognito; requiere /etc/nawia/cuentas.env de cuentas.ps1)
#      sudo nawia-cuentas no  -> respaldo de emergencia: volver a la clave de acceso del link
set -euo pipefail
F=/etc/nawia/cuentas.env
[ -s "$F" ] || { echo "Falta $F: ejecuta deploy/aws/cuentas.ps1 con la instancia encendida."; exit 1; }
case "${1:-}" in
  si) sed -i 's/^AUTH_MODE=.*/AUTH_MODE=cognito/' "$F" ;;
  no) sed -i 's/^AUTH_MODE=.*/AUTH_MODE=clave/' "$F" ;;
  *) echo "uso: sudo nawia-cuentas si|no"; exit 2 ;;
esac
systemctl restart nawia
echo "Listo ($(grep ^AUTH_MODE= "$F")). La app tarda 1-2 min en volver."
EOF
chmod 755 /usr/local/bin/nawia-cuentas

echo "== Apagado automatico (ahorro)"
cat > /usr/local/bin/nawia-autoapagado <<'EOF'
#!/bin/bash
# nocturno: apaga a la hora de /etc/nawia/apagado.conf. inactividad: apaga si nadie uso la app en MINUTOS_INACTIVIDAD.
# "Apagar" detiene la instancia (no la borra): no cobra CPU/GPU; se vuelve a encender con encender.ps1.
# Con /etc/nawia/mantener-encendido no hace nada (sudo nawia-mantener-encendido si|no).
set -u
. /etc/nawia/apagado.conf
[ -f /etc/nawia/mantener-encendido ] && exit 0
case "${1:-}" in
  nocturno)
    logger -t nawia "Apagado nocturno ($HORA_APAGADO $ZONA)"
    shutdown -h +1 "NawIA: apagado nocturno" ;;
  inactividad)
    [ "${MINUTOS_INACTIVIDAD:-0}" -gt 0 ] || exit 0
    if [ -f /etc/nawia/ventanas-encendido ]; then
      HOY=$(TZ="$ZONA" date +%F); HORA=$(TZ="$ZONA" date +%H:%M)
      while read -r DIA DESDE HASTA; do
        case "$DIA" in ''|'#'*) continue ;; esac
        if [ "$DIA" = "$HOY" ] && [[ ! "$HORA" < "$DESDE" ]] && [[ "$HORA" < "$HASTA" ]]; then exit 0; fi
      done < /etc/nawia/ventanas-encendido
    fi
    LIMITE=$((MINUTOS_INACTIVIDAD*60))
    ENCENDIDA=$(cut -d. -f1 /proc/uptime)
    [ "$ENCENDIDA" -lt "$LIMITE" ] && exit 0
    ULTIMO=0
    for f in /var/log/caddy/nawia-acceso*.log; do [ -f "$f" ] && ULTIMO=$(( $(stat -c %Y "$f") > ULTIMO ? $(stat -c %Y "$f") : ULTIMO )); done
    # Un analisis en curso (carga de CPU alta) tambien cuenta como uso.
    OCUPADA=$(awk '{print ($1 >= 1.0) ? 1 : 0}' /proc/loadavg)
    if [ $(( $(date +%s) - ULTIMO )) -ge "$LIMITE" ] && [ "$OCUPADA" = 0 ]; then
      logger -t nawia "Apagado por inactividad ($MINUTOS_INACTIVIDAD min sin uso)"
      shutdown -h now "NawIA: apagado por inactividad"
    fi ;;
  *) echo "uso: nawia-autoapagado nocturno|inactividad"; exit 2 ;;
esac
EOF
chmod 755 /usr/local/bin/nawia-autoapagado

cat > /usr/local/bin/nawia-mantener-encendido <<'EOF'
#!/bin/bash
# Uso: sudo nawia-mantener-encendido si  -> desactiva el apagado nocturno y por inactividad (por ejemplo, para una demo larga)
#      sudo nawia-mantener-encendido no  -> lo vuelve a activar
case "${1:-}" in
  si) touch /etc/nawia/mantener-encendido; shutdown -c 2>/dev/null; echo "Apagado automatico desactivado. Recuerda apagar a mano." ;;
  no) rm -f /etc/nawia/mantener-encendido; echo "Apagado automatico activado." ;;
  *) echo "uso: sudo nawia-mantener-encendido si|no"; exit 2 ;;
esac
EOF
chmod 755 /usr/local/bin/nawia-mantener-encendido

. "$ETC/apagado.conf"
for modo in nocturno inactividad; do
cat > /etc/systemd/system/nawia-apagado-$modo.service <<EOF
[Unit]
Description=NawIA - apagado automatico ($modo)

[Service]
Type=oneshot
ExecStart=/usr/local/bin/nawia-autoapagado $modo
EOF
done
cat > /etc/systemd/system/nawia-apagado-nocturno.timer <<EOF
[Unit]
Description=NawIA - apagado nocturno a las $HORA_APAGADO ($ZONA)

[Timer]
OnCalendar=*-*-* $HORA_APAGADO:00 $ZONA

[Install]
WantedBy=timers.target
EOF
cat > /etc/systemd/system/nawia-apagado-inactividad.timer <<'EOF'
[Unit]
Description=NawIA - revisa cada 5 min si la app esta sin uso

[Timer]
OnBootSec=10min
OnUnitActiveSec=5min

[Install]
WantedBy=timers.target
EOF

# Cada arranque deja el link en la consola de EC2 (visible solo para la cuenta AWS): encender.ps1 lo lee de ahi.
cat > /usr/local/bin/nawia-link-consola <<'EOF'
#!/bin/sh
for i in $(seq 1 30); do [ -s /etc/nawia/base ] && break; sleep 2; done
echo "Link: $(cat /etc/nawia/base)/?clave=$(cat /etc/nawia/clave)" > /dev/console
EOF
chmod 755 /usr/local/bin/nawia-link-consola
cat > /etc/systemd/system/nawia-link-consola.service <<'EOF'
[Unit]
Description=NawIA - link en la consola de EC2
After=caddy.service

[Service]
Type=oneshot
ExecStart=/usr/local/bin/nawia-link-consola

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable nawia && systemctl restart nawia
systemctl enable caddy && systemctl restart caddy
systemctl enable nawia-link-consola.service
systemctl enable --now nawia-apagado-nocturno.timer nawia-apagado-inactividad.timer

for i in $(seq 1 30); do [ -s "$ETC/base" ] && break; sleep 2; done
# Se muestran en la consola de EC2 (solo visible para la cuenta AWS) para que desplegar.ps1 los imprima.
echo "Link: $(cat "$ETC/base")/?clave=$(cat "$ETC/clave")"
echo "Clave de especialista: $(cat "$ETC/clave_especialista")"
echo "NAWIA_LISTO"

<#
Sube a la instancia NawIA la ultima version del repositorio y reaplica la instalacion (sin perder analisis ni claves).
Usa la clave SSH que creo desplegar.ps1 (deploy\aws\nawia-ssh.pem) y tu IP debe estar autorizada en el puerto 22.
  .\deploy\aws\actualizar.ps1                                  rama oficial (codex/mvp-colonias de Baldex)
  .\deploy\aws\actualizar.ps1 -Repo <url-de-tu-fork> -Rama <rama>  para probar una rama antes de fusionarla
La app se reinicia (1-3 min sin servicio). Si la instancia esta apagada, primero: .\deploy\aws\encender.ps1
#>
param(
  [string]$Region = 'us-east-2',
  [string]$Repo = 'https://github.com/renzo022010/Las-Chicas-del-Semaforo-Baldex-Mengurino.git',
  [string]$Rama = 'codex/mvp-colonias'
)
$ErrorActionPreference = 'Stop'
$env:PYTHONUTF8 = '1'
$pem = Join-Path $PSScriptRoot 'nawia-ssh.pem'
if (-not (Test-Path $pem)) { throw "Falta $pem (lo crea desplegar.ps1)." }
$ip = & aws --region $Region --output text ec2 describe-instances --filters "Name=tag:Proyecto,Values=nawia" "Name=instance-state-name,Values=running" --query 'Reservations[0].Instances[0].PublicIpAddress'
if ($LASTEXITCODE -ne 0 -or -not $ip -or $ip -eq 'None') { throw "No hay instancia NawIA encendida en $Region. Enciendela con .\deploy\aws\encender.ps1" }

$remoto = @(
  'set -e; R=/opt/nawia/repo'
  "sudo -u nawia git -C `$R remote set-url origin '$Repo'"
  "sudo -u nawia git -C `$R fetch --depth 1 origin '$Rama'"
  'sudo -u nawia git -C $R reset --hard FETCH_HEAD'
  'sudo -u nawia git -C $R log --oneline -1'
  'sudo bash $R/deploy/aws/instalar_servidor.sh 2>&1 | grep -E "^== |NAWIA_|Link:" | sed -E "s/(clave=)[A-Za-z0-9_-]+/\1****/"'
) -join ' && '
Write-Host "Actualizando $ip con $Rama (2-5 min)..."
& ssh -i $pem -o StrictHostKeyChecking=accept-new -o ConnectTimeout=20 "ubuntu@$ip" $remoto
if ($LASTEXITCODE -ne 0) { throw 'La actualizacion fallo. Revisa el mensaje anterior (si es SSH: tu IP puede haber cambiado, ver LEEME.txt).' }
Write-Host 'Listo. El link y las claves no cambian.'

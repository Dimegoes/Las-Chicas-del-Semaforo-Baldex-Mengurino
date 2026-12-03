<#
Enciende la instancia NawIA (etiqueta Proyecto=nawia), espera a que la app responda y muestra el link.
El link y las claves no cambian (IP elastica). Se vuelve a apagar sola a las 23:00 (Lima) o tras 60 min sin uso.
  .\deploy\aws\encender.ps1
#>
param([string]$Region = 'us-east-2', [int]$EsperaMinutos = 10)
$ErrorActionPreference = 'Stop'
$env:PYTHONUTF8 = '1'
function Invoke-Aws {
  $out = & aws --region $Region --output text @args
  if ($LASTEXITCODE -ne 0) { throw "Fallo: aws $($args -join ' ')" }
  return $out
}

$info = Invoke-Aws ec2 describe-instances --filters "Name=tag:Proyecto,Values=nawia" "Name=instance-state-name,Values=pending,running,stopping,stopped" --query 'Reservations[0].Instances[0].[InstanceId,State.Name,PublicIpAddress]'
if (-not $info -or $info -match '^None') { throw "No hay instancia NawIA en $Region. Creala con .\deploy\aws\desplegar.ps1" }
$id, $estado, $ip = $info -split '\s+'
if ($estado -eq 'stopping') { Write-Host 'Se esta apagando; espero...'; Invoke-Aws ec2 wait instance-stopped --instance-ids $id; $estado = 'stopped' }
if ($estado -eq 'stopped') {
  Invoke-Aws ec2 start-instances --instance-ids $id | Out-Null
  Write-Host "Encendiendo $id..."
}
Invoke-Aws ec2 wait instance-running --instance-ids $id
$ip = Invoke-Aws ec2 describe-instances --instance-ids $id --query 'Reservations[0].Instances[0].PublicIpAddress'
$dominio = ($ip -replace '\.', '-') + '.sslip.io'

Write-Host "Esperando a que cargue el modelo (1-3 min)..."
$limite = (Get-Date).AddMinutes($EsperaMinutos)
$codigo = ''
while ((Get-Date) -lt $limite) {
  # 401 = la app responde y pide clave: esta lista.
  $codigo = & curl.exe -s -o NUL -w '%{http_code}' --max-time 10 "https://$dominio/api/health"
  if ($codigo -in '200', '401') { break }
  Start-Sleep 10; Write-Host -NoNewline '.'
}
Write-Host ''
if ($codigo -in '200', '401') {
  $link = (& aws --region $Region --output text ec2 get-console-output --instance-id $id --latest --query Output 2>$null) -split "`n" |
    Where-Object { $_ -match 'Link: (https?://\S+)' } | ForEach-Object { $Matches[1] } | Select-Object -Last 1
  Write-Host "Lista: https://$dominio/"
  if ($link) { Write-Host "Link con clave: $link" } else { Write-Host 'Si el navegador no tiene la clave, la app la pide (o: ssh ... sudo nawia-enlaces).' }
  Write-Host 'Se apagara sola a las 23:00 (Lima) o tras 60 min sin uso. Apagar ya: .\deploy\aws\apagar.ps1'
} else {
  Write-Warning "La instancia esta encendida pero la app aun no responde (codigo '$codigo'). Prueba en unos minutos: https://$dominio/"
}

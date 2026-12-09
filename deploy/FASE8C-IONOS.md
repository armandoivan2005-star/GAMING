# Gaming NovaSoft V2 · Fase 8C
## Preparación del despliegue y corte en IONOS

Esta guía prepara el candidato y las verificaciones manuales del propietario. El vhost estático sigue activo hasta superar todas las comprobaciones de Debian. El ensayo usa el **mismo host HTTPS** en un puerto de loopback, con publicación administrativa mediante un túnel autenticado. Se conserva el DNS y se cambia únicamente el vhost Gaming. Ejecuta cada bloque desde el entorno indicado y detente ante cualquier error o discrepancia.

### A–C · Compatibilidad, dependencias y archivos

| Componente | Verificación y acción |
| --- | --- |
| Debian y Python | Debian 13 ofrece Python 3.13. El inventario reporta 3.13.5 en IONOS. Confirma versión, arquitectura y paquetes en el VPS y crea un venv Linux por release. El venv Windows queda excluido. [Debian](https://packages.debian.org/trixie/python3.13-venv) |
| Django y Gunicorn | Django 5.2.20 y Gunicorn 27.0.1, fijados en los requisitos. Verifica el conjunto completo con instalación por wheels, `pip check`, imports, `gunicorn --check-config` y pruebas reales en Debian. [Django 5.2.20](https://docs.djangoproject.com/en/dev/releases/5.2.20/), [Gunicorn 27.0.1](https://pypi.org/project/gunicorn/27.0.1/) |
| Otras dependencias | Psycopg 3.3.9 con extra binario, Pillow 13.0.0, python-dotenv 1.2.4, PyOTP 2.12.4, cryptography 51.0.1 y qrcode 8.2. Instala con `--only-binary=:all:` en Debian. La resolución de todos los wheels para la arquitectura del VPS es una condición de ensayo. Si falla, detén el proceso y revisa el paquete concreto antes de requerir compiladores o cambiar versiones. |
| Sistema | Usa el Nginx y el clúster PostgreSQL 18 existentes. Verifica `python3.13-venv`, `pg_dump`, `pg_restore` 18, `curl`, `openssl`, `tar` y systemd. Si falta `venv`, simula primero la instalación del paquete y pide al responsable aprobar cualquier instalación o actualización ajena. |
| Código y archivos | `backend/config/settings_production.py`, requisitos, plantillas, migraciones hasta `games.0006`, CSS/JS, favicon, logo y portadas empaquetadas. Se reutilizan `deploy/systemd/gaming.service`, `deploy/gunicorn.conf.py`, `deploy/gaming.env.example`, candidatos Nginx y las herramientas de `deploy/ionos/`. |
| Datos y respaldo | Fase 8B.1, ID `20261209T140954Z-98beb7fd`. Se usa el dump y su manifiesto y almacenamiento. La ZIP integral anterior contiene elementos históricos y queda fuera del release. El respaldo cifra el material MFA con DPAPI para el usuario de Windows que lo creó. |

PyPI publica wheels Linux para CPython 3.13 de los paquetes críticos. Confirma la arquitectura real con `uname -m`. [Psycopg binario](https://pypi.org/project/psycopg-binary/3.3.9/), [Pillow](https://pypi.org/project/pillow/13.0.0/), [cryptography](https://pypi.org/project/cryptography/51.0.1/)

Las variables de producción se cargan únicamente con systemd. Son obligatorias `DJANGO_SECRET_KEY`, `GAMING_DB_NAME`, `GAMING_DB_USER`, `GAMING_DB_PASSWORD`, `GAMING_DB_HOST`, `GAMING_DB_PORT`, `GAMING_PORTAL_HOST`, `GAMING_STORAGE_ROOT` y `GAMING_STATIC_ROOT`. Se configura `GAMING_MFA_KEY_FILE=/etc/gaming/mfa/keyring`; `GAMING_MFA_ENROLLMENT` e indexación empiezan en `false`, y ambos valores de orígenes de demos quedan vacíos. Django usa HTTPS y cookies seguras, entrega X-Accel y almacenamiento ajeno a STATIC_ROOT. La aplicación actual verifica el segundo factor para cuentas enroladas. La prueba de salida exige que **toda cuenta staff activa** tenga un dispositivo descifrable y que se pruebe su flujo en privado. Mantén supervisión sobre altas y cambios posteriores de staff.

### M1 · Preparar y transferir el paquete

En PowerShell del equipo autorizado, desde un directorio privado, genera el ZIP de código y registra el SHA por un canal autenticado. La secuencia SSH/SCP de esta guía es para el propietario durante la intervención autorizada.

```powershell
$project = 'C:\Develop\Gaming'
$source = Join-Path $env:LOCALAPPDATA 'GamingNovaSoft\backups\20261209T140954Z-98beb7fd'
$zip = Join-Path $env:LOCALAPPDATA 'GamingNovaSoft\gaming-v2-8c.zip'
if (-not (Test-Path -LiteralPath $zip)) {
    & "$project\deploy\ionos\package.ps1" -Project $project -Archive $zip
}
Get-FileHash -Algorithm SHA256 -LiteralPath $zip
$dest = Read-Host 'Identidad y host SSH aprobados (usuario@servidor)'
ssh -o StrictHostKeyChecking=yes $dest 'umask 077; mkdir -m 700 "$HOME/gaming-8c-inbox"'
scp -o StrictHostKeyChecking=yes $zip "$($dest):gaming-8c-inbox/"
scp -o StrictHostKeyChecking=yes "$source\gaming_dev.dump" "$source\manifest.json" "$($dest):gaming-8c-inbox/"
scp -o StrictHostKeyChecking=yes -r "$source\storage" "$($dest):gaming-8c-inbox/"
```

El dump incluye datos administrativos, hashes de contraseñas y de códigos de recuperación, y semillas TOTP cifradas. Transfiérelo únicamente mediante SSH con huella de host confirmada. Transfiere el material MFA por separado como indica F. Mantén paquetes y dumps fuera de los document roots; conserva copias cifradas, en ubicaciones separadas y con accesos registrados. Si existieron cambios locales desde el snapshot, repite la generación, restauración y aprobación del respaldo con un inventario actualizado. El verificador de esta guía solo acepta el respaldo identificado.

### M2 · Identificar y aislar los recursos

El propietario ejecuta desde Bash en su sesión autorizada. Usa una sesión de mantenimiento para que las variables del procedimiento permanezcan definidas. Registra el impacto base con pocas consultas. Comprueba además que el master de Nginx utiliza el archivo habitual, que los workers usan `www-data`, que el enlace actual de Gaming apunta al vhost esperado y que el clúster `18/main` es el de 5433. Si cambia alguna condición, revisa el procedimiento antes de instalar. Si falta venv, revisa primero el impacto con `sudo apt-get -s install --no-install-recommends python3.13-venv`.

```bash
set -euo pipefail
umask 077
id=8c-20261209
host=gaming.novasoftsl.com
release=/srv/gaming/releases/$id
backup=/var/backups/gaming/$id
site=/etc/nginx/sites-available/$host
enabled=/etc/nginx/sites-enabled/$host
inbox=$HOME/gaming-8c-inbox
worker=www-data

. /etc/os-release
test "$ID:$VERSION_ID" = debian:13
uname -m
python3.13 --version
dpkg-query -W python3.13-venv
/usr/lib/postgresql/18/bin/pg_restore --version
nginx -v
pg_lsclusters
free -h
df -h /srv /var
vmstat -y 1 3
ss -ltnH 'sport = :18443'
test "$(sudo readlink -f "$enabled")" = "$site"
test -z "$(sudo ss -ltnH 'sport = :18443')"
sudo test -f "$site"
sudo test ! -L "$site"
sudo test ! -L /srv/novasoft/gaming
sudo test ! -e "$release"
sudo test ! -e "$backup"
sudo test ! -e /etc/gaming
sudo test ! -e /etc/systemd/system/gaming.service
sudo test ! -e /srv/gaming
sudo test ! -e /var/lib/gaming
sudo test ! -e /var/cache/gaming-nginx
sudo test ! -e /var/log/gaming-nginx
sudo test ! -e /etc/nginx/conf.d/gaming-http.conf
sudo test ! -e /etc/nginx/snippets/gaming-proxy.conf
test -z "$(getent passwd gaming || true)"
test -z "$(getent group gaming-delivery || true)"
getent passwd "$worker" >/dev/null

read -r -p 'SHA-256 del ZIP calculado en Windows: ' code_sha
[[ "$code_sha" =~ ^[a-fA-F0-9]{64}$ ]]
printf '%s  %s\n' "${code_sha,,}" "$inbox/gaming-v2-8c.zip" | sha256sum -c -

sudo groupadd --system gaming-delivery
sudo useradd --system --gid gaming-delivery --home-dir /var/lib/gaming --no-create-home --shell /usr/sbin/nologin gaming
sudo usermod -aG gaming-delivery "$worker"
sudo install -d -o root -g root -m 0711 /etc/gaming /etc/gaming/mfa
sudo install -d -o root -g root -m 0700 "$backup" /etc/gaming/preview /var/log/gaming-nginx /var/cache/gaming-nginx
sudo chmod 0711 /var/cache/gaming-nginx
sudo install -d -o "$worker" -g gaming-delivery -m 0700 \
  /var/cache/gaming-nginx/{body,proxy,preview-body,preview-proxy,preview-fastcgi,preview-uwsgi,preview-scgi}
sudo install -d -o root -g gaming-delivery -m 0750 /srv/gaming /srv/gaming/releases "$release" /srv/gaming/shared
sudo install -d -o gaming -g gaming-delivery -m 2750 /srv/gaming/shared/static
sudo install -d -o gaming -g gaming-delivery -m 2710 /var/lib/gaming /var/lib/gaming/storage /var/lib/gaming/storage/private
sudo install -d -o gaming -g gaming-delivery -m 2750 /var/lib/gaming/storage/private/{covers,installers,demo-validated}
sudo install -d -o gaming -g gaming-delivery -m 0700 /var/lib/gaming/storage/private/{uploads,pending,demo-archives} /var/lib/gaming/test

sudo install -m 0600 "$inbox/gaming-v2-8c.zip" "$backup/candidate.zip"
printf '%s  %s\n' "${code_sha,,}" "$backup/candidate.zip" | sudo sha256sum -c -
sudo python3.13 -m zipfile -e "$backup/candidate.zip" "$release"
sudo chgrp -R gaming-delivery "$release"
sudo chmod -R g+rX,o-rwx "$release"
sudo install -d -o gaming -g gaming-delivery -m 0750 "$release/.venv"
sudo -u gaming python3.13 -m venv "$release/.venv"
sudo -u gaming "$release/.venv/bin/python" -m pip --isolated --no-cache-dir install \
  --only-binary=:all: -r "$release/backend/requirements-production.txt"
sudo -u gaming "$release/.venv/bin/python" -m pip check
sudo -u gaming "$release/.venv/bin/python" -c 'import django, psycopg, PIL, dotenv, pyotp, cryptography, qrcode, gunicorn'
sudo chown -R root:gaming-delivery "$release"
sudo chmod -R g+rX,g-w,o-rwx "$release"
sudo ln -sT "$release" /srv/gaming/current
```

Antes de la ventana, abre en un editor local de root **solo** el vhost actual de Gaming. Registra sus listeners, certificados activos, cadena de includes de TLS y ACME, método de renovación, redirección y rutas cuya compatibilidad se requiera. Si hay proxy o CDN delante, confirma el origen de la IP real y que no se acepten cabeceras de clientes directos como confiables. En la auditoría de cambios inspecciona otras configuraciones solo en cuanto a referencias al root antiguo y a las rutas propuestas. Conserva el contenido de otras aplicaciones en su ubicación.

### D–E · PostgreSQL y almacenamiento

Usa únicamente el clúster 18/5433, con autenticación SCRAM local. Confirma antes que el acceso remoto a PostgreSQL está bloqueado por escucha de loopback o firewall. Si las reglas vigentes impiden una conexión SCRAM desde loopback, detén la intervención y remite el ajuste al responsable del clúster. En esta fase se preservan `pg_hba.conf`, sus permisos y los servicios de otras aplicaciones.

```bash
sudo -u postgres psql -X -h /var/run/postgresql -p 5433 -d postgres -v ON_ERROR_STOP=1
```

En psql, comprueba primero que el puerto es 5433, motor 18 y que ambos listados están vacíos. Si hay colisión de nombres, averigua su titularidad. Nombres separados para que la suite jamás use `gaming_db`.

```sql
SHOW port;
SHOW server_version_num;
SELECT rolname FROM pg_roles WHERE rolname IN ('gaming_app','gaming_test');
SELECT datname FROM pg_database WHERE datname IN ('gaming_db','gaming_test_base','test_gaming_test_base');
SET password_encryption = 'scram-sha-256';
CREATE ROLE gaming_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
\password gaming_app
CREATE ROLE gaming_test LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
\password gaming_test
CREATE DATABASE gaming_db OWNER gaming_app TEMPLATE template0 ENCODING 'UTF8';
CREATE DATABASE gaming_test_base OWNER gaming_test TEMPLATE template0 ENCODING 'UTF8';
CREATE DATABASE test_gaming_test_base OWNER gaming_test TEMPLATE template0 ENCODING 'UTF8';
REVOKE ALL ON DATABASE gaming_db, gaming_test_base, test_gaming_test_base FROM PUBLIC;
\q
```

Usa dos contraseñas aleatorias distintas, de 32 a 128 caracteres URL-safe, guardadas en el gestor de secretos y escritas en los prompts ocultos. Verifica en la revisión de acceso que ninguna credencial Gaming tenga privilegios sobre otras bases y acuerda con el responsable las restricciones necesarias si otras bases conceden `CONNECT` a `PUBLIC`. El rol de Gaming necesita DDL únicamente en su propia base.

```bash
sudo install -d -m 0700 "$backup/import"
sudo cp -a -- "$inbox/manifest.json" "$inbox/gaming_dev.dump" "$inbox/storage" "$backup/import/"
sudo python3.13 "$release/deploy/ionos/prepare.py" backup "$backup/import"
sudo -u postgres psql -X -h /var/run/postgresql -p 5433 -d gaming_db -Atc \
  "select count(*) from pg_tables where schemaname = 'public'"
# Continúa solo si el recuento es 0.
sudo /usr/lib/postgresql/18/bin/pg_restore -h 127.0.0.1 -p 5433 -U gaming_app -W \
  -d gaming_db --no-owner --no-privileges --exit-on-error --single-transaction "$backup/import/gaming_dev.dump"
sudo python3.13 "$release/deploy/ionos/prepare.py" backup "$backup/import" --install
sudo chown gaming:gaming-delivery /var/lib/gaming/storage/private/installers/6ef40e7c22184f1daff55ed0492702d5.exe
sudo python3.13 "$release/deploy/ionos/prepare.py" env "$release/deploy" /etc/gaming/gaming.env
sudo python3.13 "$release/deploy/ionos/prepare.py" env "$release/deploy" /etc/gaming/test.env --database gaming_test_base
```

El verificador coteja las huellas del dump y del archivo de **117976432 bytes** y copia el EXE por su identificador de almacenamiento, con verificación de nuevo en destino. El nombre de descarga viene de la versión restaurada. Las portadas del snapshot son las incluidas en el código. Si en una revisión posterior existen portadas administradas, conserva sus UUID y rutas de manifiesto bajo almacenamiento privado y vuelve a validar hashes y referencias. Se deja el sitio actual y los instaladores estáticos intactos en esta etapa. [PostgreSQL 18, pg_restore](https://www.postgresql.org/docs/18/app-pgrestore.html)


### F · Portabilidad y recuperación MFA

**Ruta preferida.** Desde PowerShell, en el equipo y la sesión Windows que generaron el DPAPI, descifra en memoria y envía solo la clave de Fernet por entrada estándar de SSH. El dump contiene las semillas cifradas y los hashes de los códigos de recuperación. Usa la misma verificación de identidad SSH del bloque M1. Se conserva el secreto de cada autenticador y se genera una clave independiente de Django. El ejemplo de transporte crea un archivo privado temporal en el VPS y corta si ya existe.

```powershell
Add-Type -AssemblyName System.Security
if ($dest -notmatch '^[A-Za-z0-9_.-]+@[A-Za-z0-9.-]+$') { throw 'Destino SSH inválido' }
$dpapi = Join-Path $env:LOCALAPPDATA 'GamingNovaSoft\recovery-keys\20261209T140954Z-98beb7fd-dpapi\gaming-private.dpapi'
$sealed = [Convert]::FromBase64String([IO.File]::ReadAllText($dpapi).Trim())
$plain = $key = $data = $client = $null
try {
    $plain = [Security.Cryptography.ProtectedData]::Unprotect($sealed, $null, 'CurrentUser')
    $data = [Text.Encoding]::UTF8.GetString($plain) | ConvertFrom-Json
    $key = [Convert]::FromBase64String($data.files.'mfa/keyring')
    if ($key.Length -eq 0) { throw 'No existe un llavero transferible' }
    $start = [Diagnostics.ProcessStartInfo]::new()
    $start.FileName = (Get-Command ssh.exe -ErrorAction Stop).Source
    $start.Arguments = '-o StrictHostKeyChecking=yes ' + $dest +
        ' "umask 077; set -C; cat > $HOME/gaming-8c-inbox/mfa.keyring"'
    $start.UseShellExecute = $false
    $start.RedirectStandardInput = $true
    $client = [Diagnostics.Process]::Start($start)
    $client.StandardInput.BaseStream.Write($key, 0, $key.Length)
    $client.StandardInput.Close()
    $client.WaitForExit()
    if ($client.ExitCode -ne 0) { throw 'Falló la transferencia privada de MFA' }
}
finally {
    if ($null -ne $key) { [Array]::Clear($key, 0, $key.Length) }
    if ($null -ne $plain) { [Array]::Clear($plain, 0, $plain.Length) }
    if ($null -ne $client) { $client.Dispose() }
    Remove-Variable data,key,plain -ErrorAction SilentlyContinue
}
```

En el VPS, con el inbox privado y bajo control del propietario:

```bash
sudo test ! -e /etc/gaming/mfa/keyring
test -s "$inbox/mfa.keyring"
test ! -L "$inbox/mfa.keyring"
sudo mv -T -- "$inbox/mfa.keyring" /etc/gaming/mfa/keyring
sudo chown gaming:gaming-delivery /etc/gaming/mfa/keyring
sudo chmod 0400 /etc/gaming/mfa/keyring
sudo -u "$worker" test ! -r /etc/gaming/mfa/keyring
timedatectl show -p NTPSynchronized
```

**Ruta de recuperación.** Si DPAPI falla o el llavero no desbloquea la semilla, crea un llavero nuevo. Si se instaló un llavero inválido, muévelo primero a un respaldo privado de root y revisa si el fallo es de permisos. Antes de continuar, el responsable confirma identidad, acceso a contraseña de la cuenta restaurada y control del nuevo autenticador. Con el preview activo, ejecuta `admin_mfa_recover` en una sesión SSH con TTY. La recuperación asistida revoca los códigos antiguos de esa cuenta y permite enrolar el dispositivo nuevo en un plazo de 15 minutos. El código provisional se genera con el gestor de secretos en formato de 12 caracteres hexadecimales en minúscula, guion y 24–64 caracteres URL-safe aleatorios. Se introduce dos veces en el prompt oculto y se entrega por canal privado separado. El administrador inicia sesión en el preview, usa el código y completa el registro. Registra la referencia y verifica TOTP en una sesión nueva. Repite para toda cuenta staff afectada. Una cuenta activa sin fila MFA requiere enrolamiento controlado previo bajo autorización, con ensayo aislado y comprobación final.

```bash
sudo "$release/.venv/bin/python" -c '
import os
from cryptography.fernet import Fernet
with os.fdopen(os.open("/etc/gaming/mfa/keyring", os.O_WRONLY|os.O_CREAT|os.O_EXCL, 0o400), "wb") as file:
    file.write(Fernet.generate_key() + b"\n")
'
sudo chown gaming:gaming-delivery /etc/gaming/mfa/keyring
# Ejecuta el siguiente comando una vez disponible el preview.
read -r -p 'Cuenta administrativa verificada: ' admin
read -r -p 'Referencia de auditoría (por ejemplo AUD-842): ' reference
sudo systemd-run --quiet --wait --collect --pty -p User=gaming -p Group=gaming-delivery \
  -p EnvironmentFile=/etc/gaming/gaming.env -p "WorkingDirectory=$release/backend" \
  "$release/.venv/bin/python" "$release/backend/manage.py" admin_mfa_recover \
  --user "$admin" --reference "$reference" --identity-verified
```

Conserva el llavero productivo en un respaldo cifrado separado del dump, con procedimiento de recuperación y acceso probado. Los operadores autorizados deben poder restaurar y leer esa copia sin depender de la máquina Windows original. Para el arranque se conserva la clave que protege las semillas existentes. Planifica su rotación y recifrado después de estabilizar el servicio. En ninguna etapa se desactiva MFA para publicar.

### G–I · Servicio y validación aislada

Gunicorn queda con un worker gthread y dos hilos, timeout 180 s, reciclado entre 1 000 y 1 100 solicitudes y socket `/run/gaming/gunicorn.sock` accesible al grupo dedicado. Django autoriza catálogo/instalador; Nginx entrega el cuerpo con `sendfile`, límite de un rango y ubicaciones `internal`. La comprobación de backup y lanzamiento usa SHA-256 completo. El servicio tiene filesystem de solo lectura, salvo almacenamiento administrado y el directorio de ejecución que gestiona systemd. La suite utiliza credenciales y base independientes. Conserva los logs de la suite con permisos privados.

```bash
gaming_manage() {
  sudo systemd-run --quiet --wait --collect --pipe \
    -p User=gaming -p Group=gaming-delivery -p EnvironmentFile=/etc/gaming/gaming.env \
    -p "WorkingDirectory=$release/backend" \
    "$release/.venv/bin/python" "$release/backend/manage.py" "$@"
}
gaming_manage check --database default
gaming_manage check --deploy --fail-level ERROR
gaming_manage makemigrations --check --dry-run
gaming_manage migrate --plan
gaming_manage migrate --noinput
gaming_manage showmigrations
sudo -u postgres psql -X -h /var/run/postgresql -p 5433 -d gaming_db -v ON_ERROR_STOP=1 -c 'TRUNCATE TABLE django_session'
gaming_manage collectstatic --noinput

sudo systemd-run --quiet --wait --collect --pipe \
  -p User=gaming -p Group=gaming-delivery -p EnvironmentFile=/etc/gaming/test.env \
  -p "WorkingDirectory=$release/backend" \
  "$release/.venv/bin/python" "$release/backend/manage.py" test --settings=config.settings \
  --keepdb --noinput

sudo systemd-run --quiet --wait --collect --pipe \
  -p User=gaming -p Group=gaming-delivery -p EnvironmentFile=/etc/gaming/gaming.env \
  -p "WorkingDirectory=$release/backend" \
  "$release/.venv/bin/gunicorn" --check-config -c "$release/deploy/gunicorn.conf.py" config.wsgi:application
sudo install -m 0644 "$release/deploy/systemd/gaming.service" /etc/systemd/system/gaming.service
sudo systemd-analyze verify /etc/systemd/system/gaming.service
sudo systemctl daemon-reload
sudo systemctl start gaming.service
sudo systemctl is-active gaming.service
sudo -u "$worker" curl --fail --silent --show-error --retry 3 --retry-connrefused --noproxy '*' \
  --unix-socket /run/gaming/gunicorn.sock -H "Host: $host" -H 'X-Forwarded-Proto: https' \
  http://localhost/ -o /dev/null

preflight() {
  gaming_manage shell --no-imports -v 0 -c \
    "exec(open('$release/deploy/ionos/preflight.py', encoding='utf-8').read()); verify(check_mfa=$1)"
}
download=$(preflight False)
[[ "$download" =~ ^/juegos/mishiro/descargas/[1-9][0-9]*/$ ]]
read -r -p 'Ruta del ssl_certificate vigente: ' certificate
read -r -p 'Ruta del ssl_certificate_key vigente: ' key
sudo openssl x509 -in "$certificate" -noout -checkhost "$host" -checkend 604800
sudo python3.13 "$release/deploy/ionos/prepare.py" nginx "$release/deploy" "$backup/nginx" \
  "$download" "$certificate" "$key" "$worker"
sudo install -m 0600 "$backup/nginx/preview-proxy.conf" /etc/gaming/preview/proxy.conf
sudo install -m 0600 "$backup/nginx/preview-nginx.conf" /etc/gaming/preview/nginx.conf
sudo nginx -t -c /etc/gaming/preview/nginx.conf
sudo systemd-run --unit=gaming-preview --collect -p Type=exec \
  /usr/sbin/nginx -c /etc/gaming/preview/nginx.conf -g 'daemon off;'
sudo systemctl is-active gaming-preview.service
sudo ss -ltnpH 'sport = :18443'
```

El listener de ensayo debe ser únicamente `127.0.0.1:18443`. El Nginx de ensayo usa PID, logs, temporales y proceso separados. El proxy de ensayo conserva `Host` con puerto para CSRF y sobrescribe protocolo e IP. En la estación administrativa, abre el túnel con el destino autorizado. Para navegador usa un perfil aislado con la regla de host solo en ese perfil y sin proxy, y accede a `https://gaming.novasoftsl.com:18443/admin/`. No uses un navegador configurado para ignorar certificados. Una URL HTTPS en el puerto estándar sigue apuntando al sitio estático hasta el cambio.

```bash
ssh -o StrictHostKeyChecking=yes -o ExitOnForwardFailure=yes -NT \
  -L 127.0.0.1:18443:127.0.0.1:18443 USUARIO@HOST_SSH_AUTORIZADO
```

Ejemplo de perfil en PowerShell, ajusta la ruta del navegador instalado:

```powershell
$chrome = 'C:\Program Files\Google\Chrome\Application\chrome.exe'
& $chrome '--no-proxy-server' '--host-resolver-rules=MAP gaming.novasoftsl.com 127.0.0.1' `
  "--user-data-dir=$env:LOCALAPPDATA\GamingNovaSoft\preview-8c-chrome" `
  'https://gaming.novasoftsl.com:18443/admin/'
```

Ejecuta estas pruebas HTTP en el VPS por loopback. Usa una copia descargada completa en el ensayo y otra tras el corte para verificar contenido de punta a punta.

```bash
sha=499fac964063421824cd095e1dbf4d837bd3960bda852055e3fe1c29849ea0ab
play='https://play.google.com/store/apps/details?id=com.pixelgames.mi_juego'
checks=$(mktemp -d)
tls_get() {
  curl --noproxy '*' --silent --show-error --connect-timeout 5 --max-time 180 \
    --resolve "$host:$port:127.0.0.1" "$@"
}
http_code() {
  tls_get -o /dev/null -w '%{http_code}' "$origin$1"
}
basic_checks() {
  test "$(http_code /)" = 200
  test "$(http_code /juegos/mishiro/)" = 200
  test "$(http_code /juegos/don-julio/)" = 200
  test "$(http_code /juegos/mishiro/portada/)" = 200
  test "$(http_code /admin/)" = 302
  tls_get --fail "$origin/robots.txt" -o "$checks/robots.txt"
  grep -Fxq "Disallow: /" "$checks/robots.txt"
  test "$(http_code /admin/login/)" = 200
  test "$(http_code /static/admin/css/base.css)" = 200
  test "$(http_code /static/portal/assets/Gaming-NovaSoft-logo.svg)" = 200
  test "$(http_code /_gaming_internal/installers/6ef40e7c22184f1daff55ed0492702d5.exe)" = 404
  test "$(http_code /private/installers/6ef40e7c22184f1daff55ed0492702d5.exe)" = 404
  test "$(http_code /juegos/mishiro/descargas/0/)" = 404
  tls_get --fail "$origin/juegos/mishiro/" -o "$checks/ficha.html"
  grep -Fq "$play" "$checks/ficha.html"
  grep -Fq "$download" "$checks/ficha.html"
  tls_get -D "$checks/apk.headers" -o /dev/null "$origin/MISHIRO.apk"
  grep -Fqi "location: $play" "$checks/apk.headers"
  tls_get -D "$checks/exe.headers" -o /dev/null "$origin/MISHIRO.exe"
  grep -Fqi "location: $origin$download" "$checks/exe.headers"
}
full_download() {
  test "$(tls_get -r 0-63 -o "$checks/range.bin" -w '%{http_code}' "$origin$download")" = 206
  test "$(stat -c %s "$checks/range.bin")" = 64
  tls_get --fail --location -D "$checks/file.headers" "$origin/MISHIRO.exe" -o "$checks/$1.exe"
  grep -Eiq '^Content-Disposition: attachment; filename="?MISHIRO_Demo\.exe"?' "$checks/file.headers"
  test "$(stat -c %s "$checks/$1.exe")" = 117976432
  printf '%s  %s\n' "$sha" "$checks/$1.exe" | sha256sum -c -
}
port=18443
origin=https://$host:$port
basic_checks
full_download preview
```

| Prueba de ensayo | Evidencia requerida |
| --- | --- |
| Plataforma y app | Versiones e imports en Debian, `pip check`, comprobaciones Django, migraciones aplicadas y suite completa aprobada contra PostgreSQL 18. Las 96 pruebas reportadas proceden de la validación previa. |
| Catálogo y descarga | Dos fichas, portadas, Google Play exacto, Don Julio en desarrollo, demo pendiente, HTTPS, nombre, tamaño, SHA y respuesta 206 en rango. Verifica mediante la suite que un instalador retirado pierde la descarga. |
| Admin | Sesión nueva mediante túnel. Contraseña sin TOTP queda en el desafío, segundo factor válido llega al panel, usuario sin permisos queda fuera y CSRF rechaza solicitudes inválidas. Revisa cookies Secure y control 429 con pocas solicitudes, idealmente desde la suite. Registra solo resultado, sin códigos, cookies ni datos administrativos. |
| Persistencia | Reinicia únicamente `gaming.service`, confirma `is-active` y repite `basic_checks` tras el arranque. Ejecuta `preflight True` y confirma que devuelve la misma ruta. |
| Capacidad | `free -h`, `vmstat -y 1 3`, `df -h /srv /var`, `systemctl show gaming.service -p MemoryCurrent -p TasksCurrent -p CPUUsageNSec` y logs acotados. Mide en reposo y durante una descarga controlada. Guarda línea base de mensajes críticos de Gaming y salud de aplicaciones ya activas. |

```bash
sudo systemctl restart gaming.service
sudo systemctl is-active gaming.service
basic_checks
test "$(preflight True)" = "$download"
free -h
vmstat -y 1 3
df -h /srv /var
sudo systemctl show gaming.service -p MemoryCurrent -p TasksCurrent -p CPUUsageNSec
sudo journalctl -u gaming.service -u gaming-preview.service --since '-15 minutes' -p warning --no-pager
```

Antes de autorizar el corte, revisa privadamente los warnings de Django, Nginx y registros de arranque. Una caída sostenida por debajo de 350 MiB disponibles, swap activo sostenido, OOM, 5xx repetidos, degradación visible de otros proyectos o I/O saturado son condiciones para detener el cambio. Usa 350 MiB como umbral operativo inicial sujeto a la línea base observada. Mantén un único worker y descarga por Nginx. La capacidad real depende de la actividad concurrente y del enlace de red.


### H · Nginx público y URLs antiguas

El renderizador usa los candidatos existentes. Genera el contexto HTTP con upstream Unix y zonas de límite, el snippet de cabeceras de confianza, el candidato público y la variante privada. Antes del corte, incorpora al candidato público la configuración **real** de escucha, TLS y ACME del vhost actual. El candidato base contiene escuchas 80/443 e IPv6. Hazlas coincidir con las escuchas existentes y conserva las excepciones de renovación. Si existe un `location /.well-known/acme-challenge/` en HTTP, una redirección `return` a nivel de servidor puede adelantarse a él. Conserva la lógica de renovación existente o coloca la redirección en `location /`. No ejecutes renovaciones que desplieguen certificados en esta intervención. Confirma el mecanismo y prueba la ruta local de ACME si aplica. [Documentación de Nginx](https://nginx.org/en/docs/http/ngx_http_core_module.html#internal)

- `/MISHIRO.exe` redirige 302 a la ruta de Django obtenida con `reverse()`. No se publica el EXE estático antiguo. El endpoint valida estado y archivo y devuelve 404 si la versión deja de estar disponible. Vuelve a generar el alias cuando cambie la versión autorizada.
- `/MISHIRO.apk` redirige 302 al Google Play autorizado. Verifica el destino sin seguirlo desde el VPS. Si el canal oficial cambia, actualiza también el alias. Se eligieron redirecciones temporales para permitir estos cambios y retirar la compatibilidad tras revisar su uso.
- El cuerpo HTTP general tiene 1 MiB, login y seguridad 32 KiB y formularios Admin 520 MiB para el límite Django de 512 MiB más multipart. El proxy limita dos POST administrativos concurrentes y aplica un límite independiente para login. La administración requiere staff, credenciales, CSRF y MFA. Si hay una política de IP o VPN en Gaming, consérvala al trasladar `/admin`, `/admin/login/` y `/admin/seguridad/`. GET y HEAD bastan en estáticos y ubicaciones internas.
- La entrega interna se limita a portadas e instaladores y los logs dedicados omiten consulta, referer y cookies en el access log. Acordar rotación y retención local de `/var/log/gaming-nginx/*.log` tras revisar el patrón vigente de logrotate y su reapertura controlada. Reserva espacio temporal en `/var` para subidas paralelas. Confirma que `www-data` obtiene el grupo que permite leer archivos finales, pero carece de acceso al llavero y a temporales Django. Mantén PostgreSQL fuera de Internet y la indexación desactivada durante esta fase. La demo seguirá pendiente hasta contar con una exportación real y origen HTTPS independiente.

### J · Respaldo final y cambio público

El dueño del servicio autoriza este bloque únicamente tras aprobar N. La ventana tiene dos pasos. El primero prepara respaldos, revisión manual de Nginx y consecución de evidencias. El segundo cambia solo archivos Gaming y recarga Nginx de forma gradual. Conserva el directorio estático original para reversión inmediata. Confirma que el vhost estático sigue sano antes de empezar.

```bash
# Cierra las sesiones de prueba y congela las escrituras de Gaming hasta completar los respaldos.
sudo systemctl stop gaming-preview.service
sudo install -d -m 0700 "$backup/old" "$backup/v2"
sudo cp -a -- "$site" "$backup/old/$host"
sudo tar -C /srv/novasoft -cf "$backup/old/gaming-static.tar" gaming
sudo tar -tf "$backup/old/gaming-static.tar" >/dev/null
sudo tar -C /srv/novasoft -df "$backup/old/gaming-static.tar"
sudo /usr/lib/postgresql/18/bin/pg_dump -h 127.0.0.1 -p 5433 -U gaming_app -W \
  -d gaming_db --format=custom --no-owner --no-privileges --file="$backup/v2/gaming_db.dump"
sudo /usr/lib/postgresql/18/bin/pg_restore --list "$backup/v2/gaming_db.dump" >/dev/null
sudo tar -C /var/lib/gaming -cf "$backup/v2/storage.tar" storage
sudo tar -C /var/lib/gaming -df "$backup/v2/storage.tar"
sudo sh -c 'cd "$1" && sha256sum -- "old/$2" old/gaming-static.tar v2/gaming_db.dump v2/storage.tar > SHA256SUMS' \
  sh "$backup" "$host"
sudo sh -c 'cd "$1" && sha256sum -c SHA256SUMS' sh "$backup"
sudo python3.13 "$release/deploy/ionos/prepare.py" backup "$backup/import"
test "$(preflight True)" = "$download"
```

Registra además una copia cifrada y restaurable de `/etc/gaming/gaming.env` y del llavero productivo por separado, ambos fuera del ZIP o dump. Confirma la restauración 8B.1 y comprueba que el dump de corte se puede restaurar en una base nueva de verificación. Usa `gaming_test` para restaurar únicamente en esa base. En virtud de la conexión a la instancia compartida, verifica el clúster, la ausencia del nombre y aplica la creación en la sesión exclusiva. Conserva la copia y la base de verificación hasta que se autorice su retirada.

```bash
sudo -u postgres psql -X -h /var/run/postgresql -p 5433 -d postgres -v ON_ERROR_STOP=1 \
  -c "CREATE DATABASE gaming_verify_8c OWNER gaming_test TEMPLATE template0 ENCODING 'UTF8'"
sudo -u postgres psql -X -h /var/run/postgresql -p 5433 -d postgres -v ON_ERROR_STOP=1 \
  -c 'REVOKE ALL ON DATABASE gaming_verify_8c FROM PUBLIC'
sudo /usr/lib/postgresql/18/bin/pg_restore -h 127.0.0.1 -p 5433 -U gaming_test -W \
  -d gaming_verify_8c --no-owner --no-privileges --exit-on-error --single-transaction "$backup/v2/gaming_db.dump"
sudo -u postgres psql -X -h /var/run/postgresql -p 5433 -d gaming_verify_8c -v ON_ERROR_STOP=1 \
  -c 'SELECT count(*) AS games FROM games_game' \
  -c 'SELECT count(*) AS mfa_devices FROM games_adminmfa'
```

El propietario revisa en un editor el candidato `$backup/nginx/$host` y aplica lo descrito en H. Se conservan los includes de renovación ACME efectivamente vigentes. Verifica que los snippets nuevos están disponibles para su nombre reservado, sin afectar otros vhosts. El origen anterior debe conservar su raíz durante todo el periodo de estabilización, incluso tras el cambio. Antes de activar, registra los resultados y abre una segunda terminal con el bloque K listo para revertir si la shell principal se detiene.

```bash
sudoedit "$backup/nginx/$host"
sudo nginx -t
test "$(sudo readlink -f "$enabled")" = "$site"
sudo cmp -s "$site" "$backup/old/$host"
sudo test ! -e /etc/nginx/conf.d/gaming-http.conf
sudo test ! -e /etc/nginx/snippets/gaming-proxy.conf
sudo test ! -e "$site.new-$id"
sudo install -m 0644 "$backup/nginx/gaming-http.conf" /etc/nginx/conf.d/gaming-http.conf
sudo install -m 0644 "$backup/nginx/gaming-proxy.conf" /etc/nginx/snippets/gaming-proxy.conf
sudo install -m 0644 "$backup/nginx/$host" "$site.new-$id"
sudo mv -T -- "$site.new-$id" "$site"
sudo nginx -t
# Si el test falla o hay conflictos de Gaming, ejecuta K antes de recargar.
sudo systemctl reload nginx
sudo systemctl is-active nginx
```

Comprueba que la activación se hizo efectiva con la primera respuesta dinámica y el encabezado de descarga. Este ejemplo usa el listener local de HTTPS. Si el vhost solo escucha en una IP concreta, usa la IP de escucha verificada en el argumento `--resolve` de `tls_get`. Revalida la navegación con sesión nueva usando el origen público normal y un administrador autorizado, así como una comprobación básica de los demás sitios desde sus rutas ordinarias. Los enlaces antiguos tienen código 302, el instalador 200 o 206 y la ruta interna 404.

```bash
port=443
origin=https://$host
basic_checks
full_download public
sudo journalctl -u nginx -u gaming.service --since '-10 minutes' -p warning --no-pager
sudo systemctl enable gaming.service
```

Tras estabilizar y verificar referencias, la raíz antigua puede quedar retirada del servicio sin eliminar sus archivos. Cualquier movimiento físico posterior exige revisar todos los roots/aliases y verificar que el destino privado esté en el mismo filesystem, fuera de raíces públicas, con espacio, permisos y respaldo verificado. No reutilices `/srv/novasoft/gaming` como destino de V2.

### K · Reversión del vhost

Aplica si falla la sintaxis, el catálogo, TLS, MFA, la descarga íntegra, la protección de una ruta interna o la salud del servidor. Una reversión restaura la página estática sin sobrescribir la base V2. Si el cambio no llegó a recargarse, restaura igualmente los archivos en disco y valida Nginx. Si el listener usa una IP de escucha específica, usa esa misma IP en el último `curl`. Mantén la unidad V2 y sus datos para el diagnóstico.

```bash
set -euo pipefail
id=8c-20261209
host=gaming.novasoftsl.com
backup=/var/backups/gaming/$id
site=/etc/nginx/sites-available/$host
sudo sh -c 'cd "$1" && sha256sum -c SHA256SUMS' sh "$backup"
sudo test -d /srv/novasoft/gaming
sudo test ! -e "$site.rollback-$id"
sudo cp -a -- "$backup/old/$host" "$site.rollback-$id"
sudo mv -T -- "$site.rollback-$id" "$site"
sudo install -d -m 0700 "$backup/reverted"
for path in /etc/nginx/conf.d/gaming-http.conf /etc/nginx/snippets/gaming-proxy.conf; do
  if sudo test -f "$path"; then
    sudo mv -T -- "$path" "$backup/reverted/${path##*/}"
  fi
done
sudo nginx -t
sudo systemctl reload nginx
sudo systemctl is-active nginx
curl --noproxy '*' --fail --silent --show-error --resolve "$host:443:127.0.0.1" \
  "https://$host/" -o /dev/null
```

Confirma el retorno de la página anterior, HTTPS, certificado y funcionamiento de otros sitios. Si hay sospecha de corrupción en V2, restaura el dump y los archivos en un entorno aparte y verifica primero sus huellas, junto con el llavero correspondiente. Establece un procedimiento separado antes de sobreescribir una base que ya contenga datos de producción.

### L–N · Riesgos pendientes y autorización

| Evidencia | Condición para aprobar |
| --- | --- |
| Debian real | Python 3.13, dependencias binarias, PostgreSQL 18, suite completa aprobada y unidad probada con reinicio. |
| Respaldos | Copia previa comparada y hasheada, dump V2 restaurado en base separada, almacenamiento verificado, clave MFA cifrada separadamente y plan de reversión ensayado. |
| Vhost | Identificados configuración TLS/ACME real, listeners, upstream, recurso ACME si corresponde, usuario worker y rutas necesarias. Ningún conflicto ni configuración ajena modificada. |
| Funcional | Portada, fichas, estáticos, Google Play, EXE completo de 117976432 bytes con SHA autorizado y respuesta a rangos. Demo pendiente y Don Julio en desarrollo. |
| Seguridad | Admin y CSRF probados por túnel, login público solo tras el corte, TOTP y control de permisos verificados, preflight de todas las cuentas staff, ruta interna denegada y PostgreSQL no expuesto. |
| Capacidad | Margen de RAM y disco sin presión sostenida, registros atendidos, sin aumento de errores en aplicaciones existentes. |
| Aprobación | Propietario aprueba fecha y ejecuta J. Operador de Nginx conoce K. Conservación del sitio estático, DNS intacto y seguimiento posterior. |

Anota el digest y tamaño de los artefactos, tiempos de cada tramo, comandos que fallaron, HTTP, memoria y resultado del segundo factor en un registro privado. Conserva una copia de las evidencias de restauración. Con los datos de la auditoría, la capacidad parece suficiente para iniciar el ensayo conservador. Se mantiene pendiente el resultado real de Debian, el reconocimiento de rutas TLS/ACME y el presupuesto de memoria medido durante el servicio.


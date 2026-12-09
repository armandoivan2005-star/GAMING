# Gaming NovaSoft V2 · Fase 7B

El catálogo de Django está en `http://127.0.0.1:8000/`. El panel local está en
`http://127.0.0.1:8000/admin/` y gestiona fichas, plataformas, canales y metadatos
de versiones. El portal HTML original se conserva en la raíz.

El perfil de producción es independiente del entorno local. Consulta el
[procedimiento para Debian 13](deploy/README.md) y los ejemplos de Gunicorn,
systemd y Nginx. La validación en Debian queda pendiente.

## Estructura y rutas

| Ubicación | Función |
| --- | --- |
| `backend/config/` | Configuración de Django, PostgreSQL y rutas principales. |
| `backend/games/` | Modelos, Django Admin, vistas y rutas del catálogo. |
| `backend/games/demo_*.py` y `demos.py` | Validación ZIP, origen, publicación y servidor local para demos Web. |
| `backend/games/templates/` | Plantilla base, catálogo, fichas y componentes. |
| `backend/games/static/games/` | Estilos adicionales del catálogo. |
| Raíz y `assets/` | Portal original, recursos promocionales e instaladores históricos. |

En `/` solo aparecen los juegos **Publicados**. `/juegos/<slug>/` muestra la ficha
individual y `/juegos/<slug>/portada/` devuelve su portada si tiene una asignada.
El borrador, el archivado y el slug inexistente devuelven HTTP 404 en ambas rutas.
Las portadas se comprueban por juego en cada solicitud. Al archivar un juego el
catálogo deja de servir su portada. Una portada compartida puede seguir visible
en otro juego publicado. En desarrollo, `/juegos/<slug>/descargas/<id>/` sirve una
versión Windows administrada cuando su juego y la versión están publicados.

Django reutiliza la hoja de estilos, el JavaScript, el logo y el favicon originales
mediante una lista explícita de recursos estáticos. Las imágenes de portal se
seleccionan por identificador de portada y se sirven por la ruta del juego.

## Requisitos

- Windows y PowerShell 5.1. Los comandos se ejecutan desde `C:\Develop\Gaming`.
- Python 3.14, verificado con 3.14.7.
- Django 5.2.20 LTS, Psycopg 3.3.9 con binarios, python-dotenv 1.2.4 y Pillow 13.0.0. Las versiones
  exactas están en `backend/requirements.txt`.
- PostgreSQL 18 y sus herramientas cliente, verificados con PostgreSQL 18.7.

## Iniciar PostgreSQL en este equipo

La instancia dedicada se aprovisionó en
`%LOCALAPPDATA%\GamingNovaSoft\PostgreSQL18-dev\data`. Escucha en
`127.0.0.1:55432` con autenticación SCRAM. El servicio existente de Windows usa
el puerto 5432. Usa estos comandos desde la misma cuenta de Windows que creó la
instancia:

```powershell
$pgBin = 'C:\Program Files\PostgreSQL\18\bin'
$pgRoot = Join-Path $env:LOCALAPPDATA 'GamingNovaSoft\PostgreSQL18-dev'
$pgData = Join-Path $pgRoot 'data'
& (Join-Path $pgBin 'pg_ctl.exe') status -D $pgData
if ($LASTEXITCODE -eq 3) {
    & (Join-Path $pgBin 'pg_ctl.exe') start -D $pgData -l (Join-Path $pgRoot 'postgres.log') -w
}
& (Join-Path $pgBin 'pg_isready.exe') -h 127.0.0.1 -p 55432
```

`pg_isready` comprueba que el servidor acepta conexiones. `manage.py check --database default`
comprueba la conexión con la configuración de Django.

## Preparar una instancia en otro equipo

Realiza este paso solo si vas a crear una instancia desde cero. Reutiliza las variables
`$pgBin`, `$pgRoot` y `$pgData` anteriores y ajusta la ruta de binarios si es distinta.
Comprueba que el puerto esté libre y que `$pgData` aún no exista. En PowerShell:

```powershell
if (Test-Path -LiteralPath $pgData) { throw 'El directorio de datos ya existe.' }
if (Get-NetTCPConnection -LocalPort 55432 -State Listen -ErrorAction SilentlyContinue) {
    throw 'El puerto 55432 ya está en uso.'
}
New-Item -ItemType Directory -Path $pgRoot -Force | Out-Null
& (Join-Path $pgBin 'initdb.exe') -D $pgData -U gaming_cluster_admin --pwprompt --auth=scram-sha-256 --encoding=UTF8 --locale=C --set=listen_addresses=127.0.0.1 --set=port=55432 --set=password_encryption=scram-sha-256
if ($LASTEXITCODE -ne 0) { throw 'No se pudo inicializar PostgreSQL.' }
& (Join-Path $pgBin 'pg_ctl.exe') start -D $pgData -l (Join-Path $pgRoot 'postgres.log') -w
if ($LASTEXITCODE -ne 0) { throw 'No se pudo iniciar PostgreSQL.' }
& (Join-Path $pgBin 'psql.exe') -h 127.0.0.1 -p 55432 -U gaming_cluster_admin -d postgres -W
```

Dentro de la consola de **psql**, ejecuta una sola vez estas instrucciones. Escribe
una contraseña propia para el rol de Django cuando `\password` la solicite.

```sql
CREATE ROLE gaming_dev_user LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
\password gaming_dev_user
CREATE DATABASE gaming_dev OWNER gaming_dev_user ENCODING 'UTF8';
CREATE DATABASE test_gaming_dev OWNER gaming_dev_user ENCODING 'UTF8';
REVOKE CONNECT, TEMPORARY ON DATABASE gaming_dev FROM PUBLIC;
REVOKE CONNECT, TEMPORARY ON DATABASE test_gaming_dev FROM PUBLIC;
\q
```

El rol de aplicación puede migrar sus dos bases y carece del privilegio global
`CREATEDB`. Reserva `test_gaming_dev` para Django TestCase.

## Preparar Python y el archivo de entorno

```powershell
Set-Location 'C:\Develop\Gaming\backend'
python --version
if (-not (Test-Path -LiteralPath '.\.venv\Scripts\python.exe')) { python -m venv .venv }
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip check
if (-not (Test-Path -LiteralPath '.env')) { Copy-Item -LiteralPath '.env.example' -Destination '.env' }
```

En este equipo el entorno virtual, las dependencias y `backend/.env` ya están
preparados. Para otro equipo, abastece los campos vacíos de `.env` con una clave
generada y la contraseña elegida para `gaming_dev_user`. Genera la clave en una
terminal privada con este comando y guárdala únicamente en `.env`:

```powershell
.\.venv\Scripts\python.exe -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"
```

`.env.example` documenta `DJANGO_SECRET_KEY`, `DJANGO_DEBUG`,
`DJANGO_ALLOWED_HOSTS` y las cinco variables `GAMING_DB_*`. Usa
`GAMING_DB_HOST=127.0.0.1` y `GAMING_DB_PORT=55432` para la instancia dedicada.
Las variables de la sesión de PowerShell tienen prioridad sobre `.env`. El archivo
real está excluido por `.gitignore` y debe quedar accesible solo para la cuenta local.

Activar el entorno es opcional. Si la política de ejecución de PowerShell bloquea
`Activate.ps1`, los comandos con la ruta explícita a Python funcionan sin cambiarla.

```powershell
.\.venv\Scripts\Activate.ps1
```

## Aplicar migraciones y abrir el panel

```powershell
Set-Location 'C:\Develop\Gaming\backend'
.\.venv\Scripts\python.exe manage.py check --database default
.\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py showmigrations
.\.venv\Scripts\python.exe manage.py createsuperuser
.\.venv\Scripts\python.exe manage.py seed_games
.\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000
```

`createsuperuser` pide tu usuario y contraseña de forma interactiva. Usa esa cuenta
para entrar en `http://127.0.0.1:8000/admin/`. Basta crearla una vez por instalación.

`seed_games` se puede repetir. Crea los registros faltantes y conserva las ediciones.
Google Play de MISHIRO se registra como disponible. Windows y la demo Web de
MISHIRO, y Windows de Don Julio, se inicializan como próximos. Un canal previo
marcado como disponible que aún carezca de destino se muestra como próximo.
Los juegos nuevos se crean como borradores, sin fecha de publicación ni versiones.

## Publicar un tercer juego desde Django Admin

1. En **Videojuegos**, añade una ficha con nombre, slug único, género, subtítulo y
   descripciones. Guarda como **Borrador** para prepararla.
2. En **Presentación**, elige un tema y una portada opcional. Puedes elegir el arte
   estático original, subir una imagen o usar la presentación sin portada.
   Escribe una descripción breve y útil como texto alternativo.
3. En **Plataformas**, crea o activa la plataforma necesaria. En **Canales de
   distribución**, agrega un registro que relacione el juego con esa plataforma
   y el tipo de distribución correcto. Puedes usar **Próximamente** para un
   destino aún pendiente.
4. En **Videojuegos**, cambia la ficha a **Publicado**, indica fecha y hora de
   publicación y guarda. Verifica la tarjeta en `/` y abre su ficha con
   **Explorar juego**.
5. Cambia la ficha a **Archivado** y guarda. Comprueba que desaparece del catálogo
   y que su ficha y portada devuelven HTTP 404. Elimina los datos de prueba desde
   el entorno de pruebas si la verificación fue manual.

## Canales de distribución

- Para Windows con instalador administrado, deja vacía la URL externa.
  La ficha calcula la disponibilidad desde la versión publicada y comprueba el
  tamaño y el SHA-256 del archivo. No hace falta cambiar el estado del canal
  cada vez que publicas, retiras o restauras una versión. El canal admite
  **Disponible** sin URL solo si existe un instalador publicado e íntegro.
  **Deshabilitado**, una plataforma inactiva o un juego sin publicar bloquean
  la descarga administrada, incluido el acceso directo por URL.
- Los canales externos disponibles requieren un destino HTTPS válido. Los próximos
  se muestran como texto. Los destinos externos se validan sin contactar con sus
  servidores.
- **Windows de MISHIRO.** El ejecutable original está en la raíz. Usa el
  procedimiento de registro de esta fase para gestionar su descarga desde el panel.
- **Android.** Usa un canal **Tienda externa** en la plataforma con código
  `android`. La URL debe apuntar a `https://play.google.com/store/apps/details`
  con el parámetro `id` del paquete. El catálogo V2 descarta descargas directas de
  Android y enlaces a archivos APK.
- **Demo Web de MISHIRO** permanece próxima hasta recibir, validar y publicar su
  exportación. Las acciones de demos se generan desde las revisiones publicadas.
  Windows de Don Julio sigue próximo.

## Ejecutar pruebas en PostgreSQL

Con PostgreSQL activo y `test_gaming_dev` provisionada, ejecuta lo siguiente desde
`backend/`:

```powershell
.\.venv\Scripts\python.exe manage.py test --keepdb --noinput --verbosity 2
```

La salida debe indicar `test_gaming_dev`. Django aplica las migraciones requeridas
en la base de pruebas y la conserva al finalizar. Los datos de desarrollo se guardan
en `gaming_dev`. Las pruebas de archivos usan directorios temporales independientes,
imágenes pequeñas, cabeceras PE inertes y ZIP de verificación sin juego. Las
pruebas de demos abren un puerto loopback temporal en `127.0.0.2`.

## Almacenamiento privado

En Windows, la raíz por defecto es `%LOCALAPPDATA%\GamingNovaSoft\storage`.
`GAMING_STORAGE_ROOT` permite usar una ruta absoluta fuera del proyecto. Elige un
volumen local NTFS con acceso de escritura limitado a la cuenta que ejecuta Django
y espacio suficiente. Todas las carpetas deben quedar en ese volumen para finalizar
cada archivo con un enlace físico que no pueda sobrescribir otro.

| Carpeta privada | Uso |
| --- | --- |
| `private/uploads/` | Transferencias que Django recibe por bloques y guarda temporalmente en disco. |
| `private/pending/` | Escritura y validación finales antes de registrar el archivo. |
| `private/covers/` | Portadas normalizadas con identificadores internos inmutables. |
| `private/installers/` | Instaladores inmutables, incluidos pendientes, publicados y retirados. |

Los directorios se crean al recibir la primera subida. PostgreSQL conserva los
metadatos, el historial y los permisos. La publicación cambia el estado en
PostgreSQL y autoriza una ruta de descarga; no mueve el instalador entre carpetas.
`staticfiles` solo recopila recursos del portal y de Django Admin.

| Variable | Valor inicial |
| --- | --- |
| `GAMING_COVER_MAX_BYTES` | 8 MiB tanto al subir como al guardar la imagen procesada. |
| `GAMING_COVER_MAX_PIXELS` | 16 millones de píxeles por portada. |
| `GAMING_INSTALLER_MAX_BYTES` | 512 MiB por instalador. |

Se procesa un archivo por petición. Durante la subida, reserva espacio para dos
copias temporales del instalador más los archivos históricos. El cálculo del hash
y la verificación previa a la publicación se realizan por bloques en la petición.

## Subir o recuperar una portada

1. Abre **Videojuegos** y usa **Presentación → Subir portada**. Selecciona PNG,
   JPG/JPEG o WebP estático y añade el texto alternativo.
2. Guarda para agregar el archivo al historial. Con permiso de activación, marca
   **Activar la portada que estoy subiendo** para seleccionarla en ese guardado,
   o elige una entrada de **Portada administrada activa** en un guardado posterior.
3. Publica el juego para que se vea la portada en la tarjeta y en la ficha.
4. Para revertir una sustitución, selecciona una entrada anterior del desplegable.
   Para volver al arte estático original, deja vacía **Portada administrada activa**
   y selecciona la **Portada local**.

Pillow comprueba el formato real, los límites y la decodificación. Vuelve a
codificar las portadas y descarta metadatos ajenos a la imagen. Los archivos corruptos
o de formato distinto al declarado se rechazan.

## Subir, publicar y retirar un instalador Windows

1. En **Versiones**, crea una versión en borrador y elige el videojuego y la
   plataforma Windows activa. Si el número de versión ya existe como registro
   publicado sin archivo, pásalo a **Borrador**, limpia su fecha de publicación
   y guarda. Vuelve a abrirlo y adjunta el EXE correspondiente en **Subir
   instalador Windows**. Comprueba antes el tamaño y la huella de esa versión.
2. Guarda y vuelve a abrir la versión. Revisa nombre, tamaño exacto, fecha de
   subida y SHA-256 en **Instalador**. El estado administrado es **Pendiente**.
3. En el listado de **Versiones**, selecciona una fila y ejecuta **Publicar o
   restaurar el instalador seleccionado**. La operación verifica de nuevo tamaño y
   SHA-256. Si está correcto, la versión anterior pasa a **Retirada**.
4. Abre el juego publicado como visitante y utiliza **Descargar para Windows**.
   Comprueba que el canal de descarga directa no esté **Deshabilitado**. La URL
   de una versión pendiente, retirada o con archivo ausente o alterado
   responde con HTTP 404, incluso cuando se conoce su identificador.
5. Para retirar una versión, usa **Retirar el instalador seleccionado**. Para
   recuperarla, selecciona su fila histórica y usa **Publicar o restaurar**. La
   recuperación vuelve a comprobar el archivo antes de reemplazar el vigente.

Un EXE ya asociado es inmutable. Las versiones anteriores conservan archivo,
identificador, SHA-256, notas y fecha de primera publicación. Operaciones de
subida, selección, publicación y retiro quedan en el historial de Django Admin.
El modelo anterior sigue admitiendo versiones con metadatos y sin instalador.
Esos registros no generan descargas administradas.

La comprobación del ejecutable lee cabeceras DOS y PE, comprueba arquitectura,
indicadores y límites de secciones, y rechaza el mismo SHA-256 repetido dentro
del juego. La verificación de formato e integridad no sustituye análisis
antimalware, revisión de procedencia o verificación de firma Authenticode.

Los permisos de Django incluyen subir o activar portadas y subir o publicar
instaladores. Asigna cada permiso a los usuarios o grupos autorizados junto con
los permisos de agregar/cambiar del modelo correspondiente. Para revisar o publicar
versiones existentes se requiere permiso de cambio. El panel conserva el registro
de la acción y CSRF.

## Registrar MISHIRO.exe

El instalador original se mantiene en `C:\Develop\Gaming\MISHIRO.exe`.
Su tamaño esperado es **125826912 bytes**. Usa el archivo que corresponda a
tu versión oficial. Si el tamaño o SHA-256 del registro difieren del original,
consigue el EXE correcto antes de subirlo. Desde **Versiones** elige **MISHIRO**
y **Windows**, adjunta el archivo y sigue el flujo anterior. El navegador copia
el archivo al almacenamiento privado. Para consultar la huella del original:

```powershell
$mishiroOriginal = 'C:\Develop\Gaming\MISHIRO.exe'
Get-Item -LiteralPath $mishiroOriginal | Select-Object Name, Length
$mishiroHash = (Get-FileHash -LiteralPath $mishiroOriginal -Algorithm SHA256).Hash.ToLowerInvariant()
$mishiroHash
'local-mishiro-' + $mishiroHash.Substring(0, 12)
```

Si tienes el número de versión oficial, regístralo. Si aún falta, usa en el campo
**Número de versión** el identificador interno del último comando y aclara en
**Notas de versión** que no representa un número comercial. La migración no importa
el ejecutable original.

## Respaldo local y recuperación

Inicia el clúster dedicado tal como se indica arriba. Detén Django, el servidor
de demos y cualquier otro proceso que pueda escribir datos o archivos de Gaming.
Espera a que terminen las operaciones en curso. Mantén PostgreSQL activo.
Ejecuta desde la raíz del proyecto:

~~~powershell
$pgBin = 'C:\Program Files\PostgreSQL\18\bin'
$backupRoot = Join-Path $env:LOCALAPPDATA 'GamingNovaSoft\backups'
& .\backend\.venv\Scripts\python.exe .\backend\manage.py backup_gaming --pg-bin $pgBin --output-root $backupRoot
if ($LASTEXITCODE -ne 0) { throw 'Falló el respaldo de Gaming.' }
~~~

El comando admite gaming_dev en 127.0.0.1:55432. Usa una instantánea compartida
entre pg_dump y las consultas de metadatos. Genera una carpeta nueva privada
con identificador UTC, revisa el índice con pg_restore --list, comprueba
tamaños y SHA-256 y escribe manifest.json al completar el respaldo. Incluye
portadas actuales e históricas, instaladores registrados, ZIP y exportaciones
validadas referenciadas. Las portadas guardan su tamaño en PostgreSQL y el
manifiesto registra el SHA-256 leído durante la copia. Inventaría los archivos
sin referencia por separado, incluidos restos de operaciones interrumpidas.
Conserva el volcado, el manifiesto y storage juntos con acceso restringido y
una copia cifrada en otro destino. Una carpeta sin manifiesto es incompleta.

Asigna a $backup la carpeta exacta indicada por el comando y verifica cada entrada.

~~~powershell
$manifest = Get-Content -LiteralPath (Join-Path $backup 'manifest.json') -Raw | ConvertFrom-Json
foreach ($entry in (@($manifest.archive) + @($manifest.files))) {
    $item = Join-Path $backup $entry.path
    if ((Get-Item -LiteralPath $item -ErrorAction Stop).Length -ne $entry.bytes -or
        (Get-FileHash -LiteralPath $item -Algorithm SHA256 -ErrorAction Stop).Hash -ne $entry.sha256) {
        throw 'La copia no coincide con el manifiesto.'
    }
}
$archive = Join-Path $backup 'gaming_dev.dump'
& (Join-Path $pgBin 'pg_restore.exe') --list $archive
if ($LASTEXITCODE -ne 0) { throw 'No se pudo leer el índice.' }
~~~

Antes de restaurar, confirma el puerto con inet_server_port(), espacio libre y
permisos de creación. Con psql conectado a postgres en 55432 comprueba que el
nombre elegido está libre en pg_database. El administrador del clúster crea
una base como gaming_restore_prueba, asigna como propietario a gaming_dev_user
y revoca los permisos de PUBLIC sobre esa base. Prepara una carpeta de
almacenamiento privada distinta y usa el aviso interactivo de contraseña:

~~~powershell
& (Join-Path $pgBin 'pg_restore.exe') -h 127.0.0.1 -p 55432 -U gaming_dev_user -W --no-owner --no-privileges --exit-on-error --single-transaction -d gaming_restore_prueba $archive
if ($LASTEXITCODE -ne 0) { throw 'Falló la restauración.' }
~~~

Verifica migraciones, tablas, restricciones y relaciones, así como recuentos
de juegos, plataformas, canales, versiones y administradores activos. Copia
storage a la carpeta alternativa y revisa archivos, tamaños y SHA-256 contra
el manifiesto y sus metadatos. Prueba el catálogo y las descargas en un
entorno aislado. Antes de volver a servir una base recuperada revoca sus
sesiones y confirma que existe acceso legítimo. Conserva el ensayo hasta
recibir autorización para retirarlo.

## Protección administrativa y recuperación

Nginx limita los POST a /admin/login/ por IP. Django comparte límites en
PostgreSQL: 12 intentos por IP y 24 por cuenta en 300 segundos, agrupando IPv6
por /64. Puedes ajustar GAMING_ADMIN_LOGIN_IP_LIMIT,
GAMING_ADMIN_LOGIN_ACCOUNT_LIMIT y GAMING_ADMIN_LOGIN_WINDOW. El HTTP 429 de Django
indica cuánto esperar mediante Retry-After. Los rechazos no extienden la
ventana y un acceso válido libera el cupo reservado. Las sesiones abiertas
siguen disponibles.

Tras un bloqueo, espera que venza la ventana. Un operador autorizado con
acceso local también puede restablecer solo el contador de la cuenta y la IP.

~~~powershell
& .\backend\.venv\Scripts\python.exe .\backend\manage.py admin_login_limits --clear-user OPERADOR --clear-ip 192.0.2.42
& .\backend\.venv\Scripts\python.exe .\backend\manage.py admin_login_limits --prune
~~~

Si se pierde la contraseña, confirma la identidad del operador por el canal
interno antes de usar manage.py changepassword de forma interactiva. El
segundo factor de una cuenta enrolada sigue siendo obligatorio.

### Autenticación multifactor

Instala requirements.txt en el entorno virtual y aplica las migraciones,
incluida games.0006_administrative_mfa. PyOTP valida TOTP, cryptography
protege el secreto y qrcode genera el QR localmente. Usa la clave Fernet
de la instalación. En Windows se busca por defecto en
%LOCALAPPDATA%/GamingNovaSoft/mfa/keyring. GAMING_MFA_KEY_FILE admite una
ruta absoluta privada fuera del proyecto. GAMING_MFA_KEYS admite una lista
separada por comas con la clave activa primero y claves anteriores después.
Las copias del archivo de claves deben ir cifradas en un destino separado
del respaldo PostgreSQL. Nunca copies claves a las plantillas .env.example.

1. En una cuenta administrativa de ensayo, entra al panel y abre Seguridad
   de la cuenta y autenticación multifactor.
2. Confirma la contraseña, escanea el QR en Google Authenticator o Microsoft
   Authenticator e introduce en ese momento el código de seis dígitos. La
   pantalla de configuración caduca a los 10 minutos.
3. Guarda los ocho códigos que se muestran al confirmar. Consérvalos en un
   gestor de contraseñas o en un respaldo personal cifrado fuera del teléfono.
4. Cierra la sesión. Prueba un inicio con el siguiente código TOTP y ensaya
   un inicio con un código de recuperación. Cada código de recuperación se
   consume una vez. El factor exige el intervalo vigente de 30 segundos.
5. Tras comprobar la recuperación, el propietario de la cuenta real puede
   repetir el enrolamiento voluntariamente. Conserva su sesión actual hasta
   comprobar otro inicio en un navegador separado.

Confirmar el dispositivo activa MFA para esa cuenta y rota la sesión.
Las anteriores quedan limitadas a la verificación o al cierre de sesión.
Si cambias de teléfono, verifica con el dispositivo anterior o con un código
de recuperación. Abre Seguridad de la cuenta, confirma la contraseña, escanea
el QR nuevo y verifica el código. Al confirmar, caducan el dispositivo, los
códigos y las sesiones verificadas con la generación previa. Para renovar
solo los códigos usa la opción de renovación y vuelve a confirmar la
contraseña con una verificación reciente.

Si pierdes teléfono y códigos, un operador autorizado verifica tu identidad
por el canal interno y registra un identificador de incidente. Genera en un
gestor seguro un código provisional con 12 dígitos hexadecimales aleatorios
en minúsculas, un guion y entre 24 y 64 caracteres aleatorios de A–Z, a–z,
0–9, guion o guion bajo. Ejecuta desde una terminal interactiva, que oculta
la entrada del código:

~~~powershell
& .\backend\.venv\Scripts\python.exe .\backend\manage.py admin_mfa_recover --user OPERADOR --reference INC-1234 --identity-verified
~~~

El operador entrega el código por un canal privado autorizado, previa
comprobación de identidad. El código dura 15 minutos y, tras verificar la
contraseña y consumirlo, la cuenta solo puede registrar un dispositivo.
Una cuenta asistida continúa protegida hasta terminar ese enrolamiento.
Consulta la [guía de despliegue](deploy/README.md#seguridad-del-panel)
para restauración de claves y verificación en Debian.

## Demos Web de Godot

`GameDemo` conserva revisiones asociadas a un juego. El identificador de demo se
mantiene entre revisiones, por ejemplo `primer-nivel`. El campo de revisión
identifica un ZIP concreto. PostgreSQL admite una sola revisión publicada por
juego e identificador. La URL pública es calculada y se muestra en el panel
cuando el juego y la revisión están publicados.

### Preparar la exportación

Solicita un **ZIP de la exportación Web real** del nivel. Conserva los nombres y
rutas relativos generados por Godot. Indica la versión del motor, el renderizador,
si usa hilos y los controles. La pantalla de finalización y el flujo de reinicio
deben formar parte del proyecto exportado.

- Incluye un HTML de entrada identificable, JavaScript y WebAssembly. Si hay
  varios HTML, se prefiere un `index.html` inequívoco. Se admiten subcarpetas,
  PCK, imágenes y otros recursos; se conservan sus rutas.
- Usa un ZIP32 de un solo archivo, sin cifrado, con Deflate o modo almacén.
  Incluye únicamente los archivos de la exportación Web.
- La pila local sirve `.wasm` como `application/wasm`, `.pck` como
  `application/octet-stream` y los scripts como JavaScript. Comprueba los
  requisitos concretos de WebGL y del renderizador en la versión de Godot
  utilizada. En Godot 4 la exportación Web requiere WebGL 2 y el renderizador
  de compatibilidad.
- Si el exportador permite elegir, considera una exportación sin hilos para
  simplificar la distribución y verifica su audio y rendimiento. Los builds
  con hilos requieren un contexto seguro y aislamiento entre orígenes. Omite
  el modo PWA sin conexión para esta integración, que bloquea service workers.

### Subir, validar, publicar y retirar

1. En **Demostraciones Web**, crea una revisión. Elige el videojuego, el
   identificador, la revisión interna y, si la conoces, la versión de Godot.
   Completa la descripción y los controles. Adjunta el ZIP y guarda.
2. En el listado, selecciona la revisión y ejecuta **Validar el ZIP de la revisión
   seleccionada**. El panel muestra tamaño comprimido, SHA-256, HTML de entrada,
   tamaño descomprimido y cantidad de archivos. La revisión validada sigue privada.
3. Abre ambos servidores locales y, con el permiso correspondiente, ejecuta
   **Publicar o restaurar la revisión seleccionada**. La ficha del juego publicado
   ofrece **Jugar demo** y abre la página de inicio del origen independiente.
   La página muestra la descripción, los controles, el enlace al HTML exportado
   y el regreso a la ficha. La exportación controla la carga, el audio y la
   pantalla completa.
4. Publica una nueva revisión con el mismo identificador para retirar la vigente
   de forma atómica. Si la verificación de la nueva falla, la anterior sigue
   disponible. Puedes retirar una revisión o restaurar una anterior desde sus
   acciones del listado. Los paquetes y archivos de revisiones anteriores se
   conservan. La URL de una revisión retirada devuelve HTTP 404.

Las altas y ediciones usan los permisos de modelo de Django. Asigna por separado
`upload_demo`, `validate_demo`, `publish_demo` y `retire_demo`. Las acciones de
revisión exigen también permiso de cambio del modelo. Django Admin registra
las operaciones.

### Almacenamiento y validaciones

`private/demo-archives/` guarda el ZIP por UUID. `private/demo-validated/`
contiene un directorio inmutable por ZIP, con sus archivos y un manifiesto
privado de tamaños y huellas. La extracción se realiza por bloques dentro de
una carpeta temporal y solo se renombra cuando está completa. La publicación
cambia la revisión vigente en PostgreSQL sin mover ni sobrescribir archivos.

La inspección verifica cabeceras y metadatos antes de extraer, rechaza rutas
absolutas, segmentos de ruta peligrosos, enlaces simbólicos, tipos especiales,
colisiones y nombres reservados de Windows. La validación verifica CRC, tamaño
real y cabecera WebAssembly y registra SHA-256 de cada recurso. Los ZIP y
manifiestos quedan privados. El código del paquete se trata como contenido
activo y se valida sin ejecutarlo.

| Variable | Valor inicial |
| --- | --- |
| `GAMING_DEMO_MAX_ZIP_BYTES` | 256 MiB comprimidos. |
| `GAMING_DEMO_MAX_EXPANDED_BYTES` | 768 MiB descomprimidos en total. |
| `GAMING_DEMO_MAX_ENTRY_BYTES` | 512 MiB por archivo. |
| `GAMING_DEMO_MAX_FILES` | 2 000 entradas, incluidos directorios. |
| `GAMING_DEMO_MAX_DEPTH` | 12 componentes de ruta. |
| `GAMING_DEMO_MAX_RATIO` | 200:1 por archivo. |

Mide el tamaño almacenado con los campos del panel. Para medir la transferencia
real, revisa **Red** en las herramientas de Chrome con caché deshabilitada y
registra bytes transferidos, tiempo hasta que se puede jugar y errores. El
volcado y respaldo descritos antes incluyen los ZIP, los recursos validados y
los manifiestos cuando se copia la raíz privada completa.

### Iniciar ambos orígenes en PowerShell 5.1

Con PostgreSQL activo, abre dos terminales.

```powershell
# Terminal 1: catálogo y administración
Set-Location 'C:\Develop\Gaming\backend'
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000
```

```powershell
# Terminal 2: recursos y lanzador de demostraciones
Set-Location 'C:\Develop\Gaming\backend'
.\.venv\Scripts\python.exe manage.py run_demo_server
```

El servidor de desarrollo de demos solo acepta el host `127.0.0.2`. El catálogo
y Django Admin siguen en `127.0.0.1:8000`. Usa `GAMING_DEMO_ORIGIN` y
`GAMING_DEMO_ALLOWED_ORIGINS` para declarar el origen exacto autorizado. Dejar
vacío el origen oculta las acciones de juego y bloquea nuevas publicaciones.
Mantén activo el segundo proceso para abrir las revisiones publicadas.

El servidor de demos utiliza conexiones de lectura a la base para comprobar la
publicación al servir cada recurso. Solo transmite rutas declaradas en el
manifiesto de la revisión vigente y establece COOP, COEP, CORP, CSP, protección
contra detección de tipos y `Cache-Control: no-store`. No carga la aplicación
HTTP de Django, no abre el panel ni establece cookies. El host distinto evita
compartir las cookies de administración. El juego abre como navegación de
nivel superior, sin iframe.

### Preparación para producción

Usa HTTPS y un dominio registrable independiente del catálogo para las demos.
Mantén las cookies de administración limitadas a su host, con `Secure`,
`HttpOnly` y `SameSite` apropiados. Evita reglas CORS que permitan credenciales
entre ambos orígenes. Configura tipos MIME, CSP, COOP, COEP y CORP en el servidor
de demos y conserva el bloqueo de service workers.

Entrega WASM y PCK con un servidor estático o almacenamiento de objetos. Prevé
compresión HTTP y rutas inmutables por revisión. Aplica verificación de
publicación al servir o una política de caché con purga que respete el retiro.
Verifica la experiencia de juego, el funcionamiento con y sin hilos según el
exportador, la compatibilidad móvil y la carga real antes del lanzamiento.

## Errores frecuentes

| Síntoma | Comprobación |
| --- | --- |
| `psql` no está disponible como comando | Usa la ruta completa a `psql.exe` de `$pgBin`. |
| Conexión rechazada o sin respuesta | Revisa `pg_ctl status`, `pg_isready` y `GAMING_DB_PORT`. Si el inicio falla, consulta `postgres.log` de la instancia dedicada. |
| Fallo de autenticación | Comprueba el rol y la contraseña guardados en `.env`. Revisa si la sesión de Windows define variables que tengan prioridad. |
| Base inexistente o falta permiso para crear la base de pruebas | Confirma los nombres `gaming_dev` y `test_gaming_dev` y que su propietario sea `gaming_dev_user`. Usa `--keepdb` para conservar la base de pruebas. |
| Tablas pendientes | Ejecuta `manage.py showmigrations` y `manage.py migrate` con la configuración local. |
| Puerto 8000 en uso | Cierra tu proceso de desarrollo o usa `runserver 127.0.0.1:8001` y cambia el puerto en la URL del navegador. |
| La subida supera el límite | Revisa las variables de tamaño y píxeles, y reinicia Django si las cambias. |
| Error al escribir o finalizar la subida | Revisa la ruta privada, el espacio libre, los permisos y que el volumen admita enlaces físicos. Reintenta desde el formulario. |
| La publicación no se completa | Revisa que el instalador esté presente y que coincidan tamaño y SHA-256. La versión anterior permanece disponible. |
| Archivos huérfanos tras un corte del proceso | Con Django detenido, revisa temporales y contrasta los identificadores finales con PostgreSQL antes de decidir qué retirar. Nunca limpies el historial por fecha o por estado. |
| La demo figura como próxima | Valida el ZIP, publica la revisión y el juego, y comprueba el origen autorizado. |
| El navegador no conecta con la demo | Comprueba que `run_demo_server` esté activo y usa `127.0.0.2`, sin sustituirlo por `localhost`. |
| El ZIP se rechaza | Revisa la estructura, los nombres de Windows y los límites. Usa una exportación Web sin cifrado. |

## Detener el entorno

Presiona **Ctrl+C** en las terminales de Django y del servidor de demos. Para detener la instancia dedicada
cuando termines de trabajar, usa PowerShell:

```powershell
$pgBin = 'C:\Program Files\PostgreSQL\18\bin'
$pgData = Join-Path $env:LOCALAPPDATA 'GamingNovaSoft\PostgreSQL18-dev\data'
& (Join-Path $pgBin 'pg_ctl.exe') stop -D $pgData -m fast -w
```

## Limitaciones de la fase

Django usa HTTP en loopback para desarrollo. El panel exige un usuario de personal
activo y aplica permisos por modelo. La demo real de MISHIRO queda pendiente hasta
recibir su exportación Web y verificarla. Los paquetes de las pruebas contienen
material inerte. La entrega de archivos grandes en producción, el análisis
antimalware y el despliegue corresponden a fases posteriores.

## Preparación del lanzamiento

- MISHIRO mantiene Google Play como opción disponible. Windows queda pendiente
  hasta contar con una versión aprobada o con un destino válido administrado.
  La demo Web queda pendiente de la exportación real. El EXE histórico se
  conserva para referencia y requiere aprobación antes de registrarse o publicarse.
- Don Julio se presenta como **En desarrollo** mientras su canal Windows siga
  pendiente y carezca de destinos disponibles.
- Las copias WebP de 480 y 960 px se guardan en `backend/games/cover_variants/`.
  Se generaron con Pillow, remuestreo Lanczos y calidad 88, conservando
  proporciones. El catálogo ofrece estas imágenes con `srcset`. La URL raíz de
  la portada conserva su formato original para compatibilidad y compartición.
  Una portada nueva seleccionada en Django Admin tiene prioridad. Las portadas
  siguen sujetas al estado del juego y conservan su política de caché.
  En Chrome, a 1440 px y sin caché, los recursos transferidos bajaron de
  2.92 MB a aproximadamente 0.28 MB. El catálogo siguió usando dos consultas SQL.
- La indexación queda desactivada. El perfil de producción admite
  `GAMING_ENABLE_INDEXING=true` para `gaming.novasoftsl.com` después del
  lanzamiento. En ese perfil y con la bandera activada, Django genera el
  canonical, Open Graph y un sitemap de juegos publicados. En desarrollo y
  durante los ensayos el portal indica `noindex` y `robots.txt` bloquea el rastreo.
- El propietario retiró los fragmentos de descargas y `downloads.json`.
  V2 obtiene la distribución de PostgreSQL y de los archivos administrados.


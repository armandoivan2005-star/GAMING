# Preparación de Gaming NovaSoft V2 para Debian 13

Esta guía describe una futura instalación. La Fase 5 verificó el código en
Windows y PostgreSQL local. Quedan por ensayar el servicio, el proxy, los permisos
de Linux y la reversión en un entorno Debian 13 separado.

## Arquitectura y recursos

| Pieza | Responsabilidad |
| --- | --- |
| Nginx | HTTPS, límites del panel, recursos estáticos y entrega interna de portadas, EXE y demos. |
| Gunicorn WSGI | Django por el socket Unix `/run/gaming/gunicorn.sock`. Un worker `gthread` de dos hilos como punto de partida. |
| PostgreSQL 18 | `gaming_db` y el rol propio `gaming_app`. Conexión por `127.0.0.1:5433`, según el inventario del VPS. |
| Almacenamiento | `/var/lib/gaming/storage` para archivos privados. `/srv/gaming/shared/static` para los resultados de `collectstatic`. |
| Demos | Vhost HTTPS en un dominio registrable independiente. Django valida la revisión y Nginx entrega los recursos autorizados. |

El perfil `config.settings_production` requiere variables explícitas, usa
cookies seguras, desactiva depuración y confía en la marca HTTPS que el proxy
sobrescribe. El socket no tiene escucha TCP. El dominio de demos no procesa
sesiones ni el panel. Conserva sus propios COOP, COEP, CORP y CSP y bloquea
service workers. Se puede preparar el catálogo con el origen de demos vacío.

`X-Accel-Redirect` solo se emite para recursos autorizados. Las rutas
`/_gaming_internal/` existen como ubicaciones `internal` de Nginx. Los ZIP,
el manifiesto privado, los temporales y el directorio raíz del proyecto no
tienen alias web. La entrega de EXE grandes queda a cargo de Nginx en el perfil
de producción. [Documentación de Nginx](https://nginx.org/en/docs/http/ngx_http_proxy_module.html)

Confirma el uso real de CPU, memoria disponible, swap activa, IOPS, espacio en
el volumen de temporales y ancho de banda saliente. Mide RSS de Gunicorn,
latencia y conexiones de PostgreSQL, y duración de validación de portadas y ZIP.
Vacía las muestras entre pruebas para distinguir arranque en frío y régimen
estable. Con 2 CPU, 1.8 GiB de RAM y otros servicios en el mismo VPS, comienza
con el worker y los dos hilos propuestos. La configuración de Nginx limita
también los POST administrativos simultáneos. Revisa presupuesto de memoria y
tráfico antes de aumentar concurrencia. Gunicorn deja de ocupar el hilo cuando
Nginx recibe la autorización de descarga.

Para dimensionar el disco, cuenta el catálogo privado e histórico, las copias
de respaldo y las transferencias concurrentes. Una subida máxima de 512 MiB
puede ocupar temporalmente espacio en Nginx y dos copias de la aplicación
mientras se escribe y finaliza. Un ZIP validado ocupa su tamaño comprimido
más los recursos descomprimidos. La medición de 75 GB libres corresponde al
inventario previo y requiere verificación.

Cada descarga completa de MISHIRO transfiere 125 826 912 bytes. Cien descargas
completas serían aproximadamente 12.6 GB decimales de transferencia. Esa
estimación no determina la concurrencia admisible. Si el ancho de banda o la
demanda lo requieren, evalúa almacenamiento de objetos o CDN con URLs de vida
corta y revocación acorde con el retiro de versiones.

## Seguridad del panel

Conserva cuentas individuales y permisos diferenciados de subida, validación,
publicación y retiro. Nginx limita los POST a /admin/login/ a 6 por minuto por
IP con ráfaga de 5. Django comparte contadores entre procesos mediante
PostgreSQL. Configura GAMING_ADMIN_LOGIN_IP_LIMIT (12),
GAMING_ADMIN_LOGIN_ACCOUNT_LIMIT (24) y GAMING_ADMIN_LOGIN_WINDOW (300).
Aplica las migraciones antes de activar el código. Revisa el efecto sobre IP
compartidas. Un ataque sostenido aún puede llevar al límite cada nueva ventana.
Un operador autorizado puede liberar contadores específicos con
admin_login_limits. Programa admin_login_limits --prune a diario. Revisa los
HTTP 429, accesos válidos e intentos desde varias IP. Django registra ediciones
y publicaciones en el historial de Admin, y last_login registra el inicio
correcto más reciente. Queda pendiente una auditoría dedicada de autenticación.

El perfil de producción toma la IP de X-Gaming-Client-IP, que Nginx
sobrescribe con $remote_addr. Comprueba que solo el proxy de confianza
pueda alcanzar el socket de Gunicorn. Si hay un CDN o proxy delante, valida
los rangos confiables antes de configurar real_ip. En Debian, prueba que
el encabezado recibido del cliente no cambie la IP efectiva y que el socket
carezca de escucha TCP. Confirma nginx -t, certificados, redirección a HTTPS,
cookies, CSRF, páginas 400/403/404/500 y registro de errores. Verifica
que los recursos internos devuelvan 404 al acceder directamente y que Nginx
solo lea los subdirectorios delegados.
[Autenticación de Django](https://docs.djangoproject.com/en/5.2/topics/auth/default/)
· [Límite de solicitudes en Nginx](https://nginx.org/en/docs/http/ngx_http_limit_req_module.html)

HSTS empieza en 300 segundos. Django avisa con security.W005 y security.W021
porque includeSubDomains y preload están desactivados. Antes de ampliar HSTS,
valida HTTPS, renovación e inventario de subdominios. Mantén
GAMING_ENABLE_INDEXING desactivado durante la validación.

### MFA y recuperación

GAMING_MFA_ENROLLMENT está desactivado por defecto en el perfil de producción.
Actívalo únicamente para una ventana de enrolamiento autorizada con la clave
de cifrado configurada. Cada administrador confirma su dispositivo y se
activa individualmente. Desactivar el enrolamiento inicial conserva el
segundo factor de las cuentas ya habilitadas. Haz el ensayo con un usuario
piloto y comprueba recuperación y sustitución antes de enrolar la cuenta real.

Instala requirements-production.txt e incluye games.0006_administrative_mfa
en el plan de migraciones. Proporciona GAMING_MFA_KEYS mediante el entorno
del servicio o GAMING_MFA_KEY_FILE mediante un archivo fuera de código,
estáticos y almacenamiento. Conserva un respaldo cifrado del llavero por
separado del volcado de PostgreSQL, con acceso del operador autorizado.
Documenta las versiones de llavero que corresponden a cada respaldo. En un
entorno aislado restaura ambos componentes y prueba una cuenta piloto. Si
falta una clave, conserva las filas MFA e instala un llavero autorizado antes
de volver a enrolar mediante códigos existentes o recuperación asistida. Para una rotación, coloca la
clave nueva primero y mantén las anteriores mientras existan dispositivos
o respaldos que las necesiten.

Django verifica el intervalo actual de 30 segundos y evita la reutilización
mediante un contador transaccional. Sincroniza el reloj del host. El intento
se limita por IP y por cuenta en PostgreSQL, tanto para TOTP como para
recuperación, alta y sustitución. Los valores iniciales son 20 por IP y
8 por cuenta en 300 segundos. Superar el límite no prolonga la ventana.
La sesión administrativa verificada dura hasta ocho horas, limitada por la
sesión normal de Django. Las operaciones sensibles requieren un segundo
factor verificado en los últimos cinco minutos y contraseña.

El acceso por contraseña, errores y límites se registran mediante
gaming.security. Cambios de dispositivo, uso de códigos y recuperación
asistida persisten en games_adminsecurityevent, con tipo de evento, cuenta,
fecha y referencia de incidente cuando corresponda. Mantén los registros
accesibles solo para operadores, revisa la retención cada mes y usa 90 días
como punto de partida para ambas fuentes según la política de auditoría.
El historial de Django Admin sigue registrando cambios del catálogo.

En Debian verifica Gunicorn con la misma clave en todos los procesos,
permisos de lectura del archivo de claves, TLS, cookies Secure/HttpOnly,
CSRF, expiración y cierre de sesión. Comprueba que el QR y los códigos se
entreguen solo en las pantallas autorizadas con Cache-Control: no-store.
El candidato limita el cuerpo de las solicitudes de MFA a 32 KiB. Verifica que el acceso directo a
listas, objetos y acciones desde una sesión antigua dispare el desafío.
Consulta el [procedimiento Debian](FASE8A-DEBIAN13.md).
[PyOTP](https://pypi.org/project/pyotp/2.12.4/)
· [Fernet](https://cryptography.io/en/stable/fernet/)

## Procedimiento de despliegue futuro

### 1. Respaldo y revisión previa

Conserva una copia del vhost anterior, configuración TLS y ACME, raíz estática,
permisos y archivos originales. Registra rutas, versión y checksums. Mantén activo
el vhost que sirve la página estática hasta completar la prueba del candidato.
Confirma el clúster que escucha en `5433`, dónde escribe Nginx sus temporales
y que cuentas, rutas y nombres propuestos pertenecen a Gaming.

### 2. Directorios y proceso Linux

En Debian 13 usa Python 3.13 y su módulo `venv` del sistema. Comprueba en el
Debian de pruebas que las dependencias tienen ruedas para su arquitectura.
Gunicorn 27.0.1 se fija únicamente en `backend/requirements-production.txt`
para servir WSGI en Linux. No se usa en el entorno local de Windows.
[Python de Debian 13](https://packages.debian.org/trixie/python3)
· [Gunicorn 27.0.1](https://pypi.org/project/gunicorn/27.0.1/)

Prepara el usuario de servicio y un grupo dedicado a la entrega. Verifica
identidades existentes antes de crearlos. Para una instalación nueva:

```bash
sudo groupadd --system gaming-delivery
sudo useradd --system --gid gaming-delivery --home-dir /var/lib/gaming --shell /usr/sbin/nologin gaming
sudo usermod -aG gaming-delivery www-data
sudo install -d -o root -g gaming-delivery -m 0750 /srv/gaming /srv/gaming/releases /srv/gaming/shared
sudo install -d -o gaming -g gaming-delivery -m 2750 /srv/gaming/shared/static
sudo install -d -o gaming -g gaming-delivery -m 2710 /var/lib/gaming /var/lib/gaming/storage /var/lib/gaming/storage/private
for area in covers installers demo-validated; do
    sudo install -d -o gaming -g gaming-delivery -m 2750 "/var/lib/gaming/storage/private/$area"
done
for area in uploads pending demo-archives; do
    sudo install -d -o gaming -g gaming-delivery -m 0700 "/var/lib/gaming/storage/private/$area"
done
```

Valida que el worker de Nginx reciba el grupo durante la recarga planificada.
La cuenta de aplicación escribe en su almacenamiento. Nginx necesita lectura
de los archivos finales y tránsito por sus rutas, sin acceso a los temporales
ni ZIP. Verifica permisos de cada padre con `namei -l` y ensaya las ACL si
existen. Los archivos finales usan enlaces físicos para publicar una escritura
completa sin sobrescribir el destino. Mantén las áreas privadas en un mismo
volumen compatible con enlaces y renombres atómicos.

Transfiere mediante un canal autorizado a un directorio nuevo, por ejemplo
`/srv/gaming/releases/<id>`. Incluye código, plantillas, estilos y las imágenes
originales usadas por las portadas. Excluye entornos virtuales, secretos, archivos
de pruebas, descargas privadas y el estado local de Windows. Conserva los
instaladores legítimos por separado para el registro explícito. Crea un venv
por versión:

```bash
release=/srv/gaming/releases/ID_CANDIDATO
python3 -m venv "$release/.venv"
"$release/.venv/bin/python" -m pip install -r "$release/backend/requirements-production.txt"
"$release/.venv/bin/python" -m pip check
```

### 3. PostgreSQL independiente

Confirma el clúster con las herramientas de PostgreSQL antes de crear recursos.
Desde una sesión de administración autorizada del puerto 5433:

```sql
SET password_encryption = 'scram-sha-256';
CREATE ROLE gaming_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
\password gaming_app
CREATE DATABASE gaming_db OWNER gaming_app ENCODING 'UTF8' TEMPLATE template0;
REVOKE CONNECT, TEMPORARY ON DATABASE gaming_db FROM PUBLIC;
```

El rol tiene DDL para migrar su propia base. Restringe en el `pg_hba.conf` de ese
clúster antes de reglas generales. La configuración siguiente solo afecta al
rol de Gaming. Valida los cambios con el responsable del clúster:

```conf
local   all        gaming_app                      reject
host    gaming_db  gaming_app  127.0.0.1/32          scram-sha-256
host    all        gaming_app  all                  reject
```

Prueba la conexión del rol a su propia base con solicitud interactiva de clave:

```bash
psql -h 127.0.0.1 -p 5433 -U gaming_app -d gaming_db -W -c 'select current_database(), current_user'
```

### 4. Entorno, migraciones y estáticos

Usa `gaming.env.example` como base para `/etc/gaming/gaming.env`. Limita su
lectura al administrador del sistema. Genera una `DJANGO_SECRET_KEY` aleatoria
y una contraseña exclusiva de PostgreSQL. Deja vacío el origen de demos durante
el arranque inicial si aún falta su dominio. Gunicorn recibe las variables
mediante systemd.

En una prueba controlada puedes ejecutar comandos con ese contexto mediante un
servicio transitorio. Usa un directorio candidato y el entorno de la base
correcta. Antes de cada migración respalda la base que vas a modificar:

```bash
gaming_manage() {
    sudo systemd-run --quiet --wait --collect --pipe \
        -p User=gaming -p Group=gaming-delivery \
        -p EnvironmentFile=/etc/gaming/gaming.env \
        -p "WorkingDirectory=$release/backend" \
        "$release/.venv/bin/python" "$release/backend/manage.py" "$@"
}
gaming_manage check --deploy --fail-level ERROR
gaming_manage migrate --plan
gaming_manage migrate --noinput
gaming_manage showmigrations
gaming_manage collectstatic --noinput
gaming_manage seed_games
```

Para crear el primer administrador usa el mismo entorno con `--pty` en lugar
de `--pipe` y ejecuta `createsuperuser`. Usa una cuenta individual y una clave
propia. Verifica los registros creados por `seed_games` y publica solo los que
estén listos. Registra el EXE de MISHIRO desde el panel únicamente tras verificar
su procedencia y huella. La exportación real de la demo sigue pendiente.

### 5. Gunicorn, Nginx y activación

1. Comprueba Gunicorn con `--check-config` en Debian. Instala el ejemplo
   `systemd/gaming.service` cuando existan el entorno, directorios y enlace
   `/srv/gaming/current` a la versión candidata. Comprueba con
   `systemd-analyze verify /etc/systemd/system/gaming.service`.
2. Arranca el candidato por su socket manteniendo el vhost estático actual.
   Puedes verificar Django usando `curl --unix-socket /run/gaming/gunicorn.sock`
   con `Host: gaming.novasoftsl.com` y `X-Forwarded-Proto: https` en
   `http://localhost/admin/login/`. Ese ensayo local no publica el sitio.
3. Revisa los ejemplos de Nginx. `gaming-http.conf` pertenece al contexto
   `http`, `gaming-proxy.conf` es un snippet incluido en los locations con
   proxy y `gaming.conf` es el nuevo vhost. Conserva la configuración vigente
   de certificados y renovación ACME. Prueba en Debian con
   `nginx -t` y un vhost local o de staging antes de sustituir el actual.
   Verifica el presupuesto de `client_body_temp_path` y ajusta el límite de
   solicitud si cambias las variables de subida.
4. Verifica en el proxy las redirecciones, cookies, CSRF, 429, acceso interno
   denegado directamente, portadas y `Content-Disposition`. Prueba Range para
   un archivo autorizado y que una versión retirada devuelva 404. Verifica
   métricas de proceso, Nginx y PostgreSQL con tráfico moderado. Prueba
   restauración y cambio de vhost antes de cortar tráfico.
5. En la ventana de cambio, conserva la configuración estática anterior,
   activa un solo vhost para `gaming.novasoftsl.com`, vuelve a ejecutar
   `nginx -t` y recarga Nginx solo si la prueba termina correctamente. Comprueba
   portada, fichas, admin, estáticos y enlaces. Mantén
   `GAMING_ENABLE_INDEXING=false` durante el ensayo. Activa ese valor como
   `true` para el dominio final cuando se confirme el lanzamiento y verifica
   `/robots.txt`, `/sitemap.xml` y el canonical desde el proxy.
   Registra la versión y conserva los respaldos. El ejemplo de demos se incorpora por separado cuando estén
   el dominio, el certificado y la autorización de origen.

## Acceso administrativo desde la portada

El catálogo V2 muestra «Iniciar sesión» y usa la ruta nombrada de Django
Admin. El rótulo «Panel de administración» solo se muestra si el Admin
considera válida esa sesión, incluido el segundo factor cuando corresponda.
La copia estática conserva el enlace relativo /admin/login/ con el atributo
hidden. Retíralo exclusivamente de una copia de despliegue autorizada,
después de comprobar el acceso en el mismo host. El HTML estático siempre
mantiene el rótulo «Iniciar sesión». Verifica la versión que se vaya a usar:
la cabecera estática local tenía los estilos del indicador de descargas,
y esta revisión incorporó su texto al HTML. No se inspeccionó el vhost activo.

**Opción preferida: publicar V2 completo.** El vhost candidato gaming.conf
ya dirige el catálogo y el administrador al mismo backend. Tras ensayar el
candidato en Debian, abre la ventana de cambio indicada arriba. El acceso
se habilita al servir la portada Django y se evita mantener dos fuentes
distintas de disponibilidad y enlaces de descarga.

**Alternativa temporal: conservar la portada estática.** Usa el vhost existente
como base y añade únicamente las ubicaciones de la tabla. El candidato de
V2 sirve Django en location /, por lo que no se incorpora entero a un
vhost híbrido. Conserva los certificados, la renovación ACME y las rutas
estáticas vigentes. Reserva los prefijos del administrador antes del fallback
de la portada y verifica qué regla gana si existen ubicaciones con regex.

| Ruta | Destino y controles |
| --- | --- |
| /admin | Redirección a /admin/ conservando consulta. |
| /admin/login/ | Gunicorn. Conserva la ubicación exacta, la zona de límite por IP y las respuestas 429 del candidato. |
| /admin/seguridad/verificar/ | Gunicorn mediante /admin/seguridad/. Verifica TOTP y recuperación por código en esta misma vista. |
| /admin/seguridad/dispositivo/ y /admin/seguridad/recuperacion/ | Gunicorn mediante /admin/seguridad/. Registro, sustitución, QR y renovación de códigos. Conserva CSRF y el límite de cuerpo del candidato. |
| /admin/ y resto de /admin/ | Gunicorn. Incluye logout, cambio de contraseña, listas, acciones y recursos dinámicos del administrador. Conserva los controles de solicitudes y subidas. |
| /static/admin/ | Alias de solo lectura al subdirectorio admin de STATIC_ROOT tras collectstatic. Confirma CSS, JS, fuentes e iconos y que las dependencias nuevas queden en rutas explícitas si las hubiera. |
| /static/portal/assets/Gaming-NovaSoft-logo.svg | Alias exacto y de solo lectura al logotipo que usa la nueva cabecera administrativa, desde STATIC_ROOT. |
| / y archivos del portal original | Portada y recursos de la copia estática autorizada. Comprueba /styles.css, /script.js, /favicon.ico y /assets/. Usa una raíz web separada del árbol de código y sirve únicamente archivos autorizados. |

Reutiliza gaming-http.conf para las zonas y el upstream, y gaming-proxy.conf
para transmitir Host, HTTPS e IP desde el proxy de confianza. Gunicorn debe
escuchar por socket Unix. Conserva cookies seguras y CSRF en el mismo
origen, sin caché de respuestas autenticadas ni del formulario de acceso.
Comprueba que la política de contenido de las páginas de seguridad permite
el QR PNG en línea mediante data: cuando exista CSP. Las rutas internas de
descarga y las fichas Django pertenecen a V2. En modo híbrido, «Ver sitio»
puede regresar a la portada estática y los cambios hechos en Admin no se
reflejarán en ella. Restringe la raíz estática a los archivos aprobados:
el directorio de trabajo contiene instaladores, el backend, configuración y
código que no deben copiarse como parte de este cambio.

### Puerta de salida a producción

1. En el laboratorio Debian, instala el candidato y recopila estáticos.
   Revisa logs y ejecuta nginx -t. Con el host final simulado dentro del
   entorno de prueba verifica que CSS y JS de Admin respondan con su tipo
   correcto y que las rutas reservadas no devuelvan el HTML de la portada.
2. Comprueba login legítimo, MFA con cuenta de ensayo, registro, recuperación,
   logout por POST, rechazo sin CSRF, 429, acceso directo a rutas protegidas
   y retorno a la portada. Mantén las demos y archivos sujetos a su aprobación
   e identifica cualquier colisión de prefijos o cabeceras.
3. Tras autorización y antes de mostrar el enlace, verifica el destino final
   detrás del proxy en el entorno publicado autorizado. Con V2, aplica la
   secuencia de cambio de vhost descrita arriba. Con modo híbrido, activa
   primero el enrutamiento, valida en el mismo dominio y entonces retira
   hidden de la copia estática desplegada. Comprueba la portada a 1440, 390
   y 320 px y refresca la caché del HTML y CSS si corresponde.
4. Para revertir un despliegue híbrido, sirve primero la portada con el
   enlace oculto y luego restaura las ubicaciones anteriores del vhost.
   Si se revierte V2 completo, recupera la portada estática de respaldo
   con el enlace oculto incluido en esta revisión.

[Ubicaciones de Nginx](https://nginx.org/en/docs/http/ngx_http_core_module.html#location)
· [Estáticos de Django](https://docs.djangoproject.com/en/5.2/howto/static-files/deployment/)

## Respaldo y reversión

Pausa los escritores de Gaming y espera a que terminen las subidas,
validaciones y publicaciones. Mantén PostgreSQL en línea. Ejecuta en una
sesión con acceso autorizado al clúster y a todo el almacenamiento de Gaming.
Comprueba espacio, propietarios y destino. El directorio padre debe ser privado.

~~~bash
set -eu
umask 077
backup=$(mktemp -d /var/backups/gaming/backup.XXXXXXXX)
date -u +%FT%TZ > "$backup/started-utc.txt"
pg_dump -h 127.0.0.1 -p 5433 -U gaming_app -W --format=custom --no-owner \
    --no-privileges --file="$backup/gaming_db.dump" gaming_db
test -s "$backup/gaming_db.dump"
tar -C /var/lib/gaming -cf "$backup/storage.tar" storage
pg_restore --list "$backup/gaming_db.dump" > "$backup/contents.txt"
(cd "$backup" && sha256sum gaming_db.dump storage.tar > SHA256SUMS)
wc -c "$backup/gaming_db.dump" "$backup/storage.tar" > "$backup/sizes.txt"
~~~

La copia completa incluye revisiones y archivos sin referencia. Verifica
tamaño y SHA-256 de instaladores y ZIP contra PostgreSQL, los recursos de demos
contra su manifiesto y los tamaños de portadas. Revisa los archivos sin
referencia por UUID, historial y estado transaccional. Conserva otra copia
cifrada junto con la configuración, permisos y etiqueta de código. Guarda
las credenciales fuera de la copia y los respaldos fuera del vhost.

En un entorno aislado comprueba puerto, espacio, permisos y disponibilidad
de un nombre exclusivo. Crea una base de ensayo con propietario gaming_app
y permisos de conexión restringidos. Prepara un directorio privado separado.
Ejecuta la verificación y restaura:

~~~bash
(cd "$backup" && sha256sum -c SHA256SUMS)
pg_restore -h 127.0.0.1 -p 5433 -U gaming_app -W --exit-on-error \
    --single-transaction --no-owner --no-privileges -d gaming_restore_check "$backup/gaming_db.dump"
~~~

Revisa el índice de tar antes de extraerlo en el directorio alternativo.
Comprueba migraciones, restricciones, relaciones, recuentos, archivos y
permisos. Ensaya el acceso administrativo. Revoca las sesiones restauradas
antes de usar la base en servicio. Conserva la base de ensayo hasta aprobar
su retiro.
[Respaldo de PostgreSQL](https://www.postgresql.org/docs/18/app-pgdump.html)

**Si falla el estreno de V2**, restaura el vhost estático guardado, valida con
`nginx -t` y recarga. Detén únicamente `gaming.service` cuando el vhost anterior
ya atienda tráfico. Mantén `gaming_db`, sus datos y archivos privados para
diagnóstico y recuperación. Si V2 ya recibió datos, pausa sus escrituras y
toma un respaldo adicional antes de decidir qué recuperar.

**Si falla una actualización posterior de V2**, vuelve al enlace de código
anterior solo si su esquema es compatible con los datos actuales. Recupera la
copia de estáticos asociada a esa versión o vuelve a ejecutar `collectstatic`
desde el código anterior hacia un directorio candidato y verifica el alias del
vhost. Si requiere
un esquema anterior, restaura una copia en una base separada y concilia los
datos posteriores con el equipo antes de cambiar conexiones. Confirma permisos
de archivos, configuración y certificados en cada reversión.

## Evidencia local de Fase 5

- 61 pruebas en PostgreSQL 18.7. Se añadieron tres para la entrega y aislamiento
  en el perfil candidato. `makemigrations --check --dry-run` no detectó cambios.
- `check --deploy` terminó con las dos advertencias HSTS indicadas. Una
  recopilación local generó 132 archivos estáticos. El perfil comprobó la
  redirección HTTPS y la cookie CSRF segura en el cliente de Django.
- Chrome confirmó cabecera, foco, login, portadas, estados Windows y Web y el
  enlace de Google Play a 1440, 390 y 320 px. El catálogo se mantuvo visible
  a 390 y 320 px con JavaScript desactivado. Google Play se comprobó como enlace,
  sin medir un servicio externo.
- El HTML del catálogo real midió 5060 bytes. Chrome sin caché registró
  2.92 MB de recursos, de los cuales 2.84 MB correspondieron a las dos portadas.
  En 20 solicitudes HTTP por condición, el catálogo local midió p50/p95 de
  51.6/153.1 ms en serie y 84.1/128.4 ms con cuatro en paralelo. La ficha de
  MISHIRO en serie midió 48.4/56.0 ms. Son muestras pequeñas del servidor de
  desarrollo en Windows.
- En el cliente Django con PostgreSQL y datos sintéticos revertidos, el
  catálogo y la ficha mantuvieron 2 consultas con 2, 10 y 50 juegos. Las listas
  de juegos y versiones en Admin mantuvieron 5 y 6. El p50 del catálogo pasó
  de 8.5 a 17.1 ms entre 2 y 50 juegos. El proceso Python pasó de 63.2 MiB
  iniciales a 72.2 MiB después del recorrido. Esa memoria excluye Chrome,
  PostgreSQL, Gunicorn y Nginx.
- El archivo histórico MISHIRO.exe tiene 125 826 912 bytes y pasó la comprobación
  de cabecera PE en modo lectura. En la Fase 5 coincidieron los 25 SHA-256
  inventariados. El propietario retiró después los fragmentos históricos y
  `downloads.json`. La aprobación de la versión Windows y la exportación Web
  de Godot permanecen pendientes.

La sintaxis de Nginx, el socket y los permisos reales de systemd, la entrega
interna X-Accel, el restablecimiento desde respaldos y la capacidad del VPS son
puertas de verificación para Debian. La revisión local no se conectó al VPS.

# Gaming NovaSoft V2 · Fase 8A

## Resultado del 8 de diciembre de 2026

**Confirmado en Windows.** El respaldo final de Fase 7, carpeta
20261209T051913Z-4027aa75, pesa 59 765 bytes. Su SHA-256 coincide con
07dea4e96945142ed603db5f2c4331e2b94ab856ca4a0409792000b2b67c0a5c.
La restauración con pg_restore se ejecutó en
gaming_restore_8a_20261209_052709_1fbad8, dentro del clúster dedicado
127.0.0.1:55432. Se comprobaron 17 tablas, 23 migraciones, 163 restricciones
validadas, 60 índices y la migración games.0005_admin_login_bucket.

Se restauraron dos juegos publicados, tres plataformas, cuatro canales y
una cuenta administrativa activa. MISHIRO conserva Google Play disponible,
Windows y la demo Web pendientes. Don Julio sigue en desarrollo. El volcado
contiene cero portadas, instaladores o demos administrados. Con Django Test
Client conectado a la copia se comprobaron redirección anónima, CSRF,
autenticación, permisos diferenciados, 429 por IP y por cuenta, y continuidad
de una sesión administrativa. Los usuarios, sesiones y contadores de la
prueba se revirtieron en una transacción. La aplicación Windows sigue
configurada para gaming_dev.

**Inventario local.** Windows 11 Pro x64, compilación 26300.9974, i7-1255U
con 12 procesadores lógicos, unos 15,7 GiB de RAM física y 3,2 GiB disponibles
durante la medición. La unidad C: tenía unos 261 GiB libres. El inventario
detectó ocupados 5432, 8000, 8080 y 55432. En la revisión no había escucha
en 18080, 18443 o 55438. Verifica de nuevo los puertos en el invitado
antes del ensayo.

El lanzador wsl.exe informó que WSL no está instalado y devolvió código 1.
WSL, la plataforma de máquina virtual y Hyper-V figuran deshabilitados.
El inventario de comandos, servicios y programas instalados no encontró
Docker, Podman, VirtualBox, VMware Workstation ni QEMU. Windows reporta un
hipervisor activo, dato que por sí solo no demuestra que exista un gestor
de máquinas virtuales habilitado. Debian 13 y systemd en ejecución siguen
**pendientes de verificación**.
[Estados de características de Windows](https://learn.microsoft.com/en-us/windows/win32/cimwin32prov/win32-optionalfeature)

## Elegir el entorno antes de instalar

| Opción | Implicación |
| --- | --- |
| Máquina virtual Debian 13 con systemd | Permite validar systemd real y permisos de un sistema de archivos Linux. Usa red NAT sin puertos reenviados o ejecuta las pruebas desde la consola del invitado. Requiere un gestor de virtualización autorizado. Como punto de partida usa 2 vCPU, 2 GiB de RAM y un disco dinámico de 25 GiB, y vuelve a comprobar la memoria disponible antes de arrancar. |
| WSL 2 con Debian 13 | Requiere habilitar WSL y su plataforma, posiblemente reiniciar y verificar la versión de la distribución antes de usarla. Comprueba PID 1 y habilita systemd dentro de la distribución si hace falta. Usa el sistema de archivos Linux para código, socket y almacenamiento. Controla el reenvío de localhost y evita exponer los puertos a la red. |
| Contenedor Debian 13 | Sirve para probar dependencias, PostgreSQL y el proxy en redes aisladas. Para certificar la unidad systemd y sus restricciones conviene completar también el ensayo en una VM con systemd como PID 1. Docker o Podman requerirían autorización y una instalación previa en este equipo. |

El ensayo prioriza una VM Debian 13 por la validación de systemd. Se deja
la elección de plataforma y cualquier cambio de Windows para una decisión
posterior autorizada.
[systemd en WSL](https://learn.microsoft.com/en-us/windows/wsl/systemd)

## Procedimiento en el invitado autorizado

### 1. Aislamiento y código

Verifica /etc/os-release (Debian, VERSION_ID=13), uname -m, PID 1 con
ps -p 1 -o comm=, systemctl --version, espacio con df -h y RAM con free -h.
Consulta ss -lnt antes de elegir puertos. Usa 127.0.0.1:55438 para PostgreSQL,
127.0.0.1:18080 y 127.0.0.1:18443 para Nginx, y un socket Unix dedicado
para Gunicorn. Mantén el invitado sin puente de red, sin publicación de
puertos y sin DNS nuevo. Ejecuta las pruebas HTTP desde el propio invitado.

Copia una revisión del proyecto a /srv/gaming8a/current. Incluye backend,
deploy, assets, favicon.ico, styles.css y script.js. Excluye las carpetas
generadas, backend/.venv, backend/.env, respaldos, instaladores y archivos
de juego. El buscador de estáticos usa los nombres y mayúsculas de los
archivos originales. El respaldo real ya quedó validado en Windows, así
que el laboratorio puede partir de una base limpia y cuentas exclusivas.

### 2. Python y dependencias

Debian 13 incorpora Python 3.13, systemd 257 y PostgreSQL 17 de serie.
Usa Python 3.13 para el ensayo y PostgreSQL 18 desde PGDG para reproducir la
versión mayor del destino. Confirma las versiones instaladas en el invitado.
[Notas de Debian 13](https://www.debian.org/releases/trixie/release-notes/whats-new.en.html)
· [Repositorio oficial PostgreSQL para Debian](https://www.postgresql.org/download/linux/debian/)

| Dependencia fijada | Compatibilidad documental con CPython 3.13 en Debian amd64 |
| --- | --- |
| Django 5.2.20 | Declara Python 3.13 y publica un paquete independiente de plataforma. [Django](https://pypi.org/project/Django/5.2.20/) |
| Psycopg 3.3.9 con extra binary | Tiene wheel CPython 3.13 manylinux x86-64. [Psycopg binary](https://pypi.org/project/psycopg-binary/3.3.9/) |
| Pillow 13.0.0 | Tiene wheel CPython 3.13 manylinux x86-64. [Pillow](https://pypi.org/project/pillow/13.0.0/) |
| python-dotenv 1.2.4 | Publica wheel universal y requiere Python 3.10 o superior. [python-dotenv](https://pypi.org/project/python-dotenv/1.2.4/) |
| Gunicorn 27.0.1 | Requiere Python 3.10 o superior. La ejecución WSGI y el socket deben probarse en Linux. [Gunicorn](https://pypi.org/project/gunicorn/27.0.1/) |

Dentro del invitado, instala python3.13-venv y crea el entorno con la cuenta
que prepara el código. En producción del laboratorio, el usuario del servicio
solo necesita lectura y ejecución del código y escritura de su almacenamiento.

~~~bash
cd /srv/gaming8a/current
python3.13 -m venv .venv
.venv/bin/python -m pip install --only-binary=:all: -r backend/requirements-production.txt
.venv/bin/python -m pip check
.venv/bin/python -m django --version
.venv/bin/gunicorn --version
~~~

Registra cualquier error de resolución, importación o librería nativa.
La matriz anterior comprueba publicaciones y metadatos. Instalar y ejecutar
la lista de requisitos sigue pendiente en Debian.

### 3. PostgreSQL del laboratorio

Solo en el invitado, configura PGDG y PostgreSQL 18. Para un invitado nuevo,
evita crear el clúster predeterminado configurando create_main_cluster=false
en /etc/postgresql-common/createcluster.conf antes de instalar el servidor.
Confirma con pg_lsclusters que no existe 18/gaming8a. Crea y arranca el
clúster nombrado específicamente. Ajusta listen_addresses a 127.0.0.1,
autenticación local por socket peer y conexiones IPv4 por SCRAM. Restringe
las entradas host a la cuenta y las bases de ensayo. Confirma la escucha
con ss -lnt y revisa las reglas cargadas con pg_hba_file_rules.

~~~bash
sudo pg_createcluster --port=55438 --start-conf=manual 18 gaming8a -- \
    --locale=C --encoding=UTF8 --auth-local=peer --auth-host=scram-sha-256
# Ajustar postgresql.conf y pg_hba.conf antes de arrancar.
sudo pg_ctlcluster 18 gaming8a start
~~~

Desde psql por socket, conectado como administrador local al puerto 55438,
crea una cuenta LOGIN dedicada gaming8a_app con NOSUPERUSER, NOCREATEDB
y NOCREATEROLE, y asígnale una contraseña exclusiva con
\password gaming8a_app. Crea gaming8a y test_gaming8a con esa cuenta como
propietaria y revoca los permisos de PUBLIC sobre ambas. Permite a la cuenta
conectar además a postgres para que Django detecte la base de pruebas
precreada. Usa SCRAM para estas conexiones TCP y mantén el acceso por socket
para la administración. Verifica usuario, base y puerto usando 127.0.0.1,
y verifica que el rol no pueda crear otras bases o roles.

Crea un archivo de entorno exclusivo fuera del código, con permisos 0600,
el perfil config.settings_production, valores generados para DJANGO_SECRET_KEY
y GAMING_DB_PASSWORD, GAMING_PORTAL_HOST=gaming-8a.novasoftsl.com,
GAMING_DB_HOST=127.0.0.1, GAMING_DB_PORT=55438, GAMING_DB_NAME=gaming8a,
GAMING_DB_USER=gaming8a_app, rutas absolutas de almacenamiento y estáticos,
GAMING_ENABLE_INDEXING=false y origen de demos vacío.
Ejecuta con la identidad y el entorno del servicio.

~~~bash
cd /srv/gaming8a/current/backend
../.venv/bin/python manage.py check --database default
../.venv/bin/python manage.py check --deploy --fail-level ERROR
../.venv/bin/python manage.py makemigrations --check --dry-run
../.venv/bin/python manage.py migrate --noinput
../.venv/bin/python manage.py showmigrations games
env -u GAMING_DEMO_ORIGIN -u GAMING_DEMO_ALLOWED_ORIGINS ../.venv/bin/python manage.py test --settings=config.settings --keepdb --noinput
../.venv/bin/python manage.py collectstatic --noinput
~~~

La suite usa config.settings porque Django Test Client simula HTTP por defecto. Conserva las variables del clúster aislado para que la prueba use test_gaming8a. Los chequeos de despliegue y HTTP por Nginx usan el perfil de producción del laboratorio.

Para una comprobación visual, seed_games deja el catálogo inicial en borrador.
En el laboratorio aislado se pueden habilitar desde el Admin los dos juegos
existentes con su contenido gráfico, y verificar que Google Play está
disponible mientras Windows y la demo siguen pendientes. Crea únicamente
una cuenta de laboratorio mediante createsuperuser interactivo.

### 4. Gunicorn, systemd y Nginx

Adapta copias locales de deploy/systemd/gaming.service y deploy/gunicorn.conf.py
para el usuario de servicio de laboratorio, su grupo de entrega y las rutas
dedicadas. Usa el mismo socket en el bind de Gunicorn y en el upstream de
Nginx. Verifica propietario y modo de /run/gaming8a y del socket. Limita
el acceso de la identidad de Nginx al socket y a los directorios de entrega.
Los archivos privados de respaldo y ZIP originales quedan fuera de esos
permisos. Comprueba systemd-analyze verify, arranque, reinicio y los registros
de la unidad en journalctl. Confirma ausencia de listener TCP de Gunicorn.

Usa un Nginx de laboratorio con los snippets del proyecto y un vhost en
loopback. En la copia local cambia certificado, host, puertos, rutas y socket.
Para el puerto HTTPS 18443 conserva el puerto en el encabezado Host enviado
a Django mediante proxy_set_header Host $http_host dentro del vhost validado.
Así coincide con el Origin del navegador en los POST con CSRF. Conserva
X-Gaming-Client-IP sobrescrito por el proxy. Usa un certificado local con SAN
gaming-8a.novasoftsl.com y revisa que ningún vhost predeterminado escuche
en interfaces externas. Ejecuta nginx -t antes de arrancar.

~~~bash
host=gaming-8a.novasoftsl.com
curl -sSI --resolve "$host:18080:127.0.0.1" "http://$host:18080/"
curl -sSI --cacert /ruta/ca-laboratorio.crt \
    --resolve "$host:18443:127.0.0.1" "https://$host:18443/admin/login/"
~~~

Verifica redirección 308 al HTTPS de laboratorio, cookies Secure, formulario y
CSRF, permisos, 429 en Nginx y en Django por separado, portada y estáticos,
robots sin indexación, 404 directo para rutas internas y ausencia de descargas
o demos no publicadas. Deja el vhost de demos apagado hasta disponer de su
origen y material autorizado. Registra resultados, versiones, listeners,
estado del servicio y caducidad del certificado local.

## Conservación de restauraciones en Windows

Se conservaron gaming_restore_20261209_051250_45290b (Fase 7) y
gaming_restore_8a_20261209_052709_1fbad8 (Fase 8A). Para retirar una base,
obtén autorización expresa que indique su nombre exacto. Verifica por separado
en 127.0.0.1:55432 que el nombre corresponde a un ensayo y que no tiene
conexiones ni servicios asociados. Conserva el volcado y el resultado de la
prueba. Solo entonces un administrador del clúster puede retirar esa base
por su nombre exacto, sin forzar conexiones ni operar sobre otras bases.
Registra la fecha y el resultado. Esta fase no ejecutó esa retirada.

**Estado final:** recuperación del respaldo final y controles confirmados en
Windows. Ejecución de Python, PostgreSQL, Gunicorn, systemd y Nginx en Debian
pendiente de disponer de un invitado autorizado. Producción y Windows no
requirieron cambios de configuración para estas verificaciones.

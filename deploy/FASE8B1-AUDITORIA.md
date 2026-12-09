# Gaming NovaSoft V2 · Fase 8B.1

## Alcance y respaldo de referencia

Esta guía prepara la auditoría del VPS para una sesión autorizada por el
propietario. En esta fase las operaciones se limitaron a Windows y a la
instancia de Gaming en 127.0.0.1:55432. Los comandos de la guía están
pendientes de ejecución en IONOS.

La copia local del 9 de diciembre de 2026, a las 08:09 de Ciudad de México,
está en %LOCALAPPDATA%\GamingNovaSoft\backups\20261209T140954Z-98beb7fd.
Conserva juntos gaming_dev.dump, storage, Gaming-project.zip y los
manifiestos. El ZIP del proyecto conserva también los binarios históricos
que estaban en la raíz. Úsalo como respaldo privado y selecciona por separado
qué recursos se aprueban para un despliegue.

El manifiesto integral indica la carpeta correspondiente de recovery-keys.
Ese directorio contiene el archivo gaming-private.dpapi, separado del volcado
y protegido mediante los permisos de Windows. Contiene la configuración local
y el llavero activo. Los manifiestos contienen tamaños y huellas, sin copiar
los valores secretos. La recuperación DPAPI se verifica con la cuenta de
Windows del respaldo. Para una pérdida total del equipo, prepara además una
copia portable cifrada en un destino independiente y custodia su clave en un
canal separado. El inventario local encontró solo la unidad C:.

La restauración de ensayo quedó conservada en
gaming_restore_8b1_20261209_141556_f80105. El JSON verification-restore.json
informa 20 tablas, 24 migraciones, 182 restricciones validadas, 68 índices,
una cuenta administrativa activa, un dispositivo MFA descifrado con la
copia del llavero y ocho hashes de recuperación reconocidos. El instalador
gestionado del respaldo tiene formato PE válido y coincide en tamaño y
SHA-256. El inventario encontró un instalador administrado y ningún
archivo privado sin referencia.

## Verificar y recuperar una copia local

1. Verifica cada tamaño y SHA-256 de manifest.json y manifest-integral.json.
   Inspecciona el índice con pg_restore --list. Comprueba que cada archivo
   administrado corresponda a su fila PostgreSQL. Cualquier archivo de
   unreferenced requiere revisión antes de importarlo.
2. Usa una base nueva cuyo nombre empiece con gaming_restore_ en el
   clúster local 55432. Confirma antes el puerto, nombre libre, permisos y
   espacio. Restaura el volcado del origen propio con pg_restore
   --no-owner --no-privileges --exit-on-error --single-transaction.
   Conserva las bases de ensayo hasta recibir autorización para retirarlas.
3. Si recuperas en Windows, usa la cuenta que protegió la configuración.
   Protege previamente con ACL la carpeta destino. El archivo DPAPI se
   codifica en Base64 y se abre con ProtectedData.Unprotect y
   DataProtectionScope.CurrentUser. El resultado UTF-8 es un documento JSON.
   Cada entrada de files está en Base64. Extrae a destinos privados concretos.
   Usa effective para verificar la configuración efectiva si había variables
   de entorno. Evita enviar el resultado de Unprotect a la consola o al
   historial. El valor del llavero se restaura fuera del árbol y de estáticos.
4. Con una copia aislada del almacenamiento, valida relaciones, estados,
   entrega y MFA. Los códigos existentes están en forma de hash. La prueba
   de recuperación debe usar una cuenta de ensayo para obtener códigos nuevos.
   Antes de conectar una restauración real a una aplicación, revoca las
   sesiones recuperadas y asegura el acceso administrativo autorizado.

[Restauración de PostgreSQL](https://www.postgresql.org/docs/18/app-pgrestore.html)
· [Protección de datos en Windows](https://learn.microsoft.com/en-us/dotnet/api/system.security.cryptography.protecteddata)

## Auditoría de solo lectura del VPS · revisión 8B.2

### Revisión de los seis bloques de 8B.1

| Bloque original | Se conserva | Corrección y motivo |
| --- | --- | --- |
| 1. Sistema y capacidad | Versión, CPU, RAM, swap, disco, procesos y estado de unidades. | Retira sudo y ss -p. Las escuchas numéricas bastan para colisiones. Limita df a destinos locales confirmados y sustituye lsblk por espacio e inodos en esos destinos. Añade tres muestras de vmstat y contadores por unidad. |
| 2. PostgreSQL | pg_lsclusters y propiedades de systemd. | Retira pg_isready y sudo -u postgres psql. Abren conexiones y pueden producir registros y estadísticas. BEGIN READ ONLY evita escrituras SQL ordinarias, pero no evita esos efectos de la conexión. Observa los sockets del puerto confirmado y cuenta conexiones TCP existentes. |
| 3. Nginx | nginx -v, estado del servicio y temporizadores seleccionados. | Elimina el barrido con sudo awk por todos los vhosts. Usa el archivo de Gaming que ya identificó el propietario y consulta solo sus metadatos. |
| 4. TLS | Fechas, emisor y nombres del certificado público. | Sustituye s_client por openssl x509 sobre un PEM confirmado como público. Así se inspecciona el certificado en disco sin abrir una sesión TLS. |
| 5. Firewall | Identificación del gestor y políticas de cadenas base. | Sustituye sudo nft -j list ruleset por estado de unidades y, si existe acceso privilegiado previo y nftables ya está cargado, nft list chains. Filtra la salida a metadatos de cadenas base. |
| 6. Directorios y copias | Metadatos de permisos, propietario, tamaño y fecha. | Elimina sudo find y el recorrido del directorio. Pide una ruta local exacta de Gaming y un archivo de respaldo confirmado. Consulta stat, namei y, si está disponible, getfacl. |

### Condiciones y clasificación

Ejecuta cada bloque en Bash, desde una sesión que el propietario haya
autorizado, después de revisar los destinos. Los comandos consultan datos
existentes. No incluyen instalación, elevación, cambios de configuración,
escrituras explícitas, reinicios, SQL, descargas ni tráfico de prueba. Un
sistema con auditoría o actualización de tiempos de acceso puede registrar
la consulta. Los comandos tampoco certifican una ausencia absoluta de
efectos del sistema operativo. Evita rutas remotas o automontadas.

- **Bajo (B)** indica una consulta local y acotada. La cuenta habitual suele bastar.
- **Moderado (M)** indica metadatos de infraestructura que deben mantenerse
  privados o una consulta que requiere privilegio. Se ejecuta solo dentro
  del alcance confirmado.
- Los comandos usan la identidad de la sesión existente. Si un permiso o
  una herramienta falta, anota el resultado como **pendiente**. Evita sudo
  incluso en modo no interactivo, porque puede generar auditoría o actualizar
  su caché de credenciales.
- Comparte solo el resumen. Conserva IP, topología, nombres de unidades y
  UID/GID en el entorno autorizado. Mantén fuera de la auditoría archivos
  .env, claves privadas, dumps de configuración, argumentos completos de
  procesos y propiedades Environment o ExecStart de systemd.

[Registro y caché de sudo](https://manpages.debian.org/trixie/sudo/sudoers.5.en.html)
· [Sondas pg_isready](https://www.postgresql.org/docs/18/app-pg-isready.html)

### Bloque 1 · Debian, recursos y servicios existentes

Entrega una muestra del sistema, el margen de CPU/RAM, el uso de swap,
disco e inodos, y las escuchas TCP/UDP. Usa primero el inventario de
unidades para reconocer los nombres efectivos de NovaSoft, Gaming, Fiscalix,
Pliegoluz, Divisas, Matego y Portafolio. El contador de memoria por unidad
y el de CPU complementan el resumen de procesos.

| Comando | Riesgo | Root |
| --- | --- | --- |
| awk sobre os-release, uname, date, nproc, uptime y lscpu filtrado | B | No |
| free, swapon --show y vmstat con tres muestras de un segundo | B | No |
| df -l para espacio e inodos en puntos locales confirmados | B | No |
| ps con comm y límite de 20 procesos | B | No |
| systemctl list-units y show con propiedades explícitas | B | No |
| ss -lntu con direcciones numéricas, sin PIDs | M por topología | No |

~~~bash
date -Is
awk -F= '$1 == "PRETTY_NAME" || $1 == "VERSION_ID" {print}' /etc/os-release
uname -r
nproc
uptime
LC_ALL=C lscpu | awk -F: '$1 ~ /^(Architecture|CPU[(]s[)]|Model name)$/ {print}'

free -h
swapon --show=TYPE,SIZE,USED,PRIO
vmstat -y 1 3

df -lhT -- / /var /srv
df -li -- / /var /srv

ps -eo pid,comm,pcpu,pmem,rss --sort=-rss | head -n 21
systemctl list-units --type=service --state=running --no-pager --no-legend |
  awk '{print $1, $3, $4}'
ss -lntu

read -r -p 'Unidad .service confirmada para medir (vacío para omitir): ' gaming_unit
if [[ $gaming_unit =~ ^[[:alnum:]_][[:alnum:]_.@-]*[.]service$ ]]; then
  systemctl show --no-pager \
    -p Id -p LoadState -p ActiveState -p SubState \
    -p MemoryCurrent -p CPUUsageNSec -p TasksCurrent \
    -- "$gaming_unit"
fi
~~~

Ejecuta la consulta de unidad una vez por servicio identificado. Si la
unidad aloja varias aplicaciones, sus contadores son agregados. Registra
n/d cuando systemd no tenga la métrica. CPUUsageNSec es acumulado. Para
obtener el promedio de CPU, compara dos lecturas con hora conocida.
El RSS de varios procesos puede contar páginas compartidas más de una vez.
Repite las lecturas ligeras manualmente en un horario representativo,
sin crear tráfico adicional. Omite de df cualquier ruta que no hayas
confirmado como local.
[Interpretación de vmstat](https://manpages.debian.org/trixie/procps/vmstat.8.en.html)

### Bloque 2 · PostgreSQL sin iniciar sesiones

Identifica clústeres, puertos y estado registrado. La escucha y el número
de sockets TCP establecidos son señales operativas. El conteo omite
conexiones por socket Unix y no permite conocer max_connections, el total
real de sesiones SQL ni la existencia de gaming_db. Conserva esos datos
como pendientes de una comprobación separada autorizada.

| Comando | Riesgo | Root |
| --- | --- | --- |
| pg_lsclusters con proyección de versión, clúster, puerto y estado | B | No, con permisos de lectura habituales |
| systemctl show de PostgreSQL con propiedades de estado | B | No |
| ss -lnt y conteo con ss -Hnt y awk, filtrados por un puerto | M por topología | No |

~~~bash
if command -v pg_lsclusters >/dev/null; then
  pg_lsclusters --no-header | awk '{print $1, $2, $3, $4}'
fi
systemctl show --no-pager -p LoadState -p ActiveState -p SubState postgresql.service

read -r -p 'Puerto PostgreSQL confirmado (vacío para omitir): ' gaming_pg_port
if [[ $gaming_pg_port =~ ^[0-9]{1,5}$ ]] &&
   (( 10#$gaming_pg_port >= 1 && 10#$gaming_pg_port <= 65535 )); then
  gaming_pg_port=$((10#$gaming_pg_port))
  ss -lnt "( sport = :$gaming_pg_port )"
  (
    set -o pipefail
    ss -Hnt state established "( sport = :$gaming_pg_port )" |
      awk 'END {print "Sockets TCP establecidos:", NR}'
  )
fi
~~~

Si ss devuelve un error, registra n/d aunque el contador muestre cero.
El estado del servicio paraguas puede ser active/exited. Contrástalo con
pg_lsclusters y con la escucha. No supongas el puerto 5433.  
[Inventario de clústeres Debian](https://manpages.debian.org/trixie/postgresql-common/pg_lsclusters.1.en.html)

### Bloque 3 · Nginx y renovación

Informa versión, estado, escuchas HTTP/HTTPS y temporizadores con nombres
habituales de renovación. La ruta del vhost se suministra desde un
inventario ya conocido del propietario y solo se consulta su metadato.
Conserva como pendientes la raíz efectiva y la precedencia de ubicaciones
si el operador no puede confirmarlas a partir de documentación existente.

| Comando | Riesgo | Root |
| --- | --- | --- |
| nginx -v y systemctl show | B | No |
| ss para 80 y 443 | M por topología | No |
| systemctl list-timers filtrado por nombre de unidad | B | No |
| stat de un archivo identificado por el propietario | B | Solo si el directorio lo exige |

~~~bash
if [[ -x /usr/sbin/nginx ]]; then
  /usr/sbin/nginx -v
fi
systemctl show --no-pager -p LoadState -p ActiveState -p SubState nginx.service
ss -lnt '( sport = :80 or sport = :443 )'
systemctl list-timers --all --no-legend --no-pager |
  awk 'NF >= 2 && $(NF-1) ~ /(certbot|acme)/ {print}'

read -r -p 'Archivo del vhost de Gaming ya identificado (vacío para omitir): ' gaming_vhost
if [[ $gaming_vhost == /* && -f $gaming_vhost ]]; then
  stat -Lc '%F %a %u:%g %s bytes %y %n' -- "$gaming_vhost"
fi
~~~

Un cron, un temporizador con otro nombre o un gestor externo podría
renovar certificados. La ausencia de un temporizador coincidente no
prueba que la renovación esté deshabilitada. La auditoría deja fuera
nginx -T, nginx -t y las recargas.  
[Opciones de Nginx](https://nginx.org/en/docs/switches.html)

### Bloque 4 · Certificado TLS público en disco

Lee solo un PEM identificado previamente como **certificado público**,
por ejemplo el cert.pem derivado del inventario del vhost. Nunca uses
privkey.pem ni un PEM que combine certificado y clave. Verifica emisor,
vigencia, SAN y coincidencia del dominio en ese certificado. El certificado
realmente servido, la cadena y la renovación efectiva quedan sin verificar
en esta auditoría pasiva.

| Comando | Riesgo | Root |
| --- | --- | --- |
| test de ruta y openssl x509 -noout sobre PEM público | B | Solo si el archivo público o sus directorios lo exigen |

~~~bash
read -r -p 'Ruta local confirmada del certificado público PEM (vacío para omitir): ' gaming_cert
case "${gaming_cert##*/}" in
  cert.pem|fullchain.pem)
    if [[ $gaming_cert == /* && -f $gaming_cert && -r $gaming_cert ]]; then
      openssl x509 -in "$gaming_cert" -noout -issuer -dates \
        -ext subjectAltName -checkhost gaming.novasoftsl.com
    fi
    ;;
esac
~~~

Si la instalación usa otro nombre o si la ruta pública es inaccesible,
déjala pendiente hasta confirmar el archivo permitido y la identidad de
lectura. Un fullchain.pem se acepta únicamente si contiene certificados
públicos.  
[Opciones de openssl x509](https://docs.openssl.org/3.5/man1/openssl-x509/)

### Bloque 5 · Firewall del host

Identifica el gestor visible y, solo desde una sesión root autorizada ya
abierta con nf_tables cargado, obtiene el hook, la prioridad y la política
de las cadenas base. La topología queda bajo custodia del propietario.
La consulta no determina si cada puerto está permitido por sus reglas
ni confirma el firewall perimetral de IONOS.

| Comando | Riesgo | Root |
| --- | --- | --- |
| systemctl show de nftables, ufw y firewalld | B | No |
| Verificación de /sys/module/nf_tables | B | No |
| nft -j -n list chains y filtro Python con -B | M por privilegio y topología | Sí para este bloque opcional |

~~~bash
systemctl show --no-pager -p Id -p LoadState -p ActiveState -p SubState \
  nftables.service ufw.service firewalld.service

if [[ $EUID -eq 0 && -d /sys/module/nf_tables ]] &&
   command -v nft >/dev/null && command -v python3 >/dev/null; then
  (
    set -o pipefail
    nft -j -n list chains | python3 -I -B -c '
import json, sys
for item in json.load(sys.stdin).get("nftables", []):
    chain = item.get("chain", {})
    if "hook" in chain:
        print(*(chain.get(k, "-") for k in ("family", "table", "name", "hook", "prio", "policy")))
'
  )
fi
~~~

Si no se cumplen las condiciones, registra las cadenas como pendientes.
El estado de las unidades no basta para concluir si hay filtrado activo.
La política perimetral se anotará cuando el propietario la revise en IONOS.  
[Manual de nftables en Debian](https://manpages.debian.org/trixie/nftables/nft.8.en.html)

### Bloque 6 · Directorios, permisos y respaldo de configuración

Usa rutas exactas, locales y confirmadas de Gaming. Cada ejecución registra
los permisos de un directorio y los metadatos de un archivo de respaldo de
configuración identificado por el propietario. No abre el archivo ni
recorre el árbol de respaldos.

| Comando | Riesgo | Root |
| --- | --- | --- |
| namei -m, stat con UID/GID numéricos y df local | B | Solo si faltan permisos sobre la ruta |
| getfacl -n de una sola ruta conocida | M por reglas de acceso internas | Solo si faltan permisos |
| test -r y test -x en la sesión actual | B | No. Root no representa los permisos del servicio |

~~~bash
read -r -p 'Directorio local de Gaming confirmado (vacío para omitir): ' gaming_dir
if [[ $gaming_dir == /* && $gaming_dir != / && -d $gaming_dir ]]; then
  namei -m -- "$gaming_dir"
  stat -Lc '%F %a %u:%g %n' -- "$gaming_dir"
  df -lhT -- "$gaming_dir"
  if command -v getfacl >/dev/null; then
    getfacl -cn -- "$gaming_dir"
  fi
  if [[ -r $gaming_dir ]]; then printf '%s\n' 'La identidad actual puede leer el directorio.'; fi
  if [[ -x $gaming_dir ]]; then printf '%s\n' 'La identidad actual puede atravesar el directorio.'; fi
fi

read -r -p 'Archivo exacto de respaldo de configuración de Gaming (vacío para omitir): ' gaming_config_backup
if [[ $gaming_config_backup == /* && -f $gaming_config_backup ]]; then
  namei -m -- "$gaming_config_backup"
  stat -Lc '%F %a %u:%g %s bytes %y %n' -- "$gaming_config_backup"
fi
~~~

Repite el bloque solo para las rutas propias que se hayan confirmado, por
ejemplo raíz web y almacenamiento previsto. Contrasta los UID/GID y ACL con
la identidad de servicio ya conocida. Una comprobación efectiva requiere
una sesión ya autorizada como esa identidad. Montajes y políticas del
servicio también pueden limitar el acceso. Los metadatos prueban existencia,
tamaño y fecha de una copia. Su integridad y restauración se registran como
pendientes si el propietario carece de evidencia verificable.

### Registro de resultados

| Medida o comprobación | Resultado | Hora, fuente o observación |
| --- | --- | --- |
| Debian, kernel, vCPU y carga de 1/5/15 min | Pendiente | |
| MemAvailable, RAM, swap usada, si/so y CPU id/wa/st | Pendiente | |
| Espacio e inodos en raíz, estáticos, temporales, datos y respaldo | Pendiente | |
| Unidad y MemoryCurrent, CPUUsageNSec y TasksCurrent por aplicación | Pendiente | |
| Puertos ocupados y direcciones de escucha | Pendiente | |
| PostgreSQL, clústeres y TCP establecidos | Pendiente | Sesiones totales, límite y nombre de base requieren otra autorización |
| Nginx, vhost y rutas confirmadas | Pendiente | |
| TLS en disco, vigencia y evidencia de renovación | Pendiente | Certificado realmente servido sin verificar |
| Firewall del host y perímetro IONOS | Pendiente | Distinguir políticas de cadenas y reglas efectivas |
| Directorios, lectura y recorrido del usuario de servicio | Pendiente | Indicar identidad usada y alcance |
| Copia de configuración, tamaño, fecha y evidencia de restauración | Pendiente | |
| Salud de las siete aplicaciones existentes | Pendiente | Identificar cuáles son estáticas y cuáles comparten procesos |

Usa esta tabla por aplicación. Si comparten el mismo proceso, anota
«compartido» y registra sus métricas una sola vez.

| Aplicación | Unidad o estático | Memoria de la unidad | CPU en el intervalo | Observación |
| --- | --- | --- | --- | --- |
| NovaSoft principal | Pendiente | | | |
| Gaming estático | Pendiente | | | |
| Fiscalix | Pendiente | | | |
| Pliegoluz | Pendiente | | | |
| Divisas | Pendiente | | | |
| Matego | Pendiente | | | |
| Portafolio | Pendiente | | | |

### Criterio para decidir si cabe Gaming V2

- **CPU y RAM.** Compara muestras de actividad habitual y de horario
  ocupado con el consumo de Gunicorn, Django y el PostgreSQL que realmente
  se usaría, medido antes en el laboratorio Debian. El margen en producción
  debe cubrir ese consumo adicional y dejar reserva para los servicios
  actuales. Si la cola sigue alta, el porcentaje de espera o robo de CPU
  es sostenido, o hay paginación activa sostenida, aplaza el cambio. Swap
  configurada y una instantánea de RAM no garantizan capacidad.
- **Disco y red.** Presupuesta estáticos, base, WAL, temporales de subida,
  versiones previas y espacio para copia y reversión. Comprueba también
  inodos y margen de almacenamiento por volumen. Una descarga completa de
  MISHIRO transfiere 117 976 432 bytes. Usa el tráfico conocido del portal
  y el margen de subida de la conexión, sin hacer pruebas de carga en IONOS.
- **Servicios compartidos.** Confirma puertos y sockets libres, identidad
  del servicio, límites de conexiones PostgreSQL y un destino exclusivo.
  La capacidad es **indeterminada** mientras falte evidencia de un recurso
  crítico, de aislamiento o de reversión. Si compite por memoria, disco o
  conectividad con servicios actuales, ajusta el candidato o elige otro
  entorno antes de intervenir.
- **Ensayo anterior al VPS.** Usa una VM Debian 13 con PostgreSQL y un rol
  propios, Gunicorn en socket Unix y Nginx ligado a loopback. Ensaya con
  material y cuentas de prueba, MFA y entrega privada. Mide CPU, RAM,
  conexiones y espacio de temporales en ese entorno. Mantén la portada
  estática y las demás aplicaciones fuera del ensayo.

Las secciones de arquitectura y reversión que siguen describen una fase
futura autorizada. Durante la auditoría 8B.2 solo se aplican los seis
bloques de diagnóstico de este apartado.

## Arquitectura, riesgos y ensayo futuro

| Componente | Candidato y condición |
| --- | --- |
| Django y Gunicorn | Unidad exclusiva de Gaming, usuario de servicio propio y socket Unix. Comienza con el candidato existente de un worker y dos hilos si el inventario confirma margen. |
| PostgreSQL 18 | Base y rol exclusivos de Gaming, con SCRAM y acceso local. Si se requiere un clúster por separado, confirma puerto, memoria y autorización antes de crearlo. Las aplicaciones actuales conservan sus credenciales y conexiones. |
| Nginx y HTTPS | Vhost de Gaming con certificados del dominio, cabeceras de confianza y límites de acceso. La portada definitiva sería / y el panel /admin/. |
| Estáticos y archivos | collectstatic en una raíz separada. Instaladores privados con validación Django, alias internal y entrega X-Accel-Redirect. El alias muestra solo los directorios delegados. |
| MFA y recuperación | Llavero y credenciales propios del destino protegidos fuera del código. Enrolamiento explícito después de ensayar recuperación con un usuario autorizado de pruebas. |

Los riesgos a medir son memoria y swap compartidas, disponibilidad de
conexiones, espacio temporal de subidas y capacidad de disco para
archivos históricos. Un archivo del tamaño de MISHIRO 1.0.0 consume
unos 118 MB por descarga completa. Verifica el presupuesto de ancho de banda
y que Nginx entregue el archivo tras la autorización del backend.
[Integración del proxy de Nginx](https://nginx.org/en/docs/http/ngx_http_proxy_module.html#proxy_ignore_headers)

1. Completa primero el ensayo de Debian 13 documentado en FASE8A-DEBIAN13.md.
   Usa PostgreSQL, Gunicorn y Nginx aislados y un juego de credenciales de
   ensayo. Verifica TLS, MFA, 429, estáticos y descarga con tamaño y SHA-256.
2. Con la auditoría autorizada, registra salud de cada aplicación y confirma
   capacidad, rutas y certificado. Selecciona puertos y directorios tras comprobar
   colisiones. Haz una copia protegida de la configuración efectiva de Gaming
   y de su raíz estática antes de una ventana de cambio.
3. En una fase posterior autorizada, ensaya V2 por su socket y por loopback
   mediante el host de prueba. Mantén el sitio estático publicado durante ese
   ensayo. Usa una base de destino separada y documenta la importación que se
   apruebe. Revisa los nombres mapeados y conserva desactivada la indexación.
4. Solo tras aprobar las comprobaciones anteriores, prepara el cambio del
   vhost de Gaming. Valida la configuración completa y el retorno al portal
   anterior antes de la ventana. Comprueba las otras aplicaciones con
   verificaciones puntuales acordadas. Evita pruebas de carga en producción.

## Reversión

Conserva el vhost anterior, su raíz de archivos estáticos, la revisión de
V2 y respaldos verificables. Si falla el cambio, pausa escrituras de Gaming
V2 y conserva sus datos para conciliación. Reinstala la configuración anterior
de Gaming en la ventana autorizada, valida la sintaxis y recarga de forma
controlada. Confirma que la portada estática y el resto de aplicaciones
responden. Detén solo el proceso de Gaming V2 después de verificar que el
vhost anterior atiende tráfico. Las bases de datos y los recursos históricos
se mantienen para diagnóstico y recuperación.


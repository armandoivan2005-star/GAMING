"""Prepare and verify the Gaming V2 launch artifacts on Debian."""
import argparse
import getpass
import hashlib
import json
import os
import re
import secrets
import shutil
import sys
import warnings
from pathlib import Path
from tempfile import NamedTemporaryFile

DB_SHA = "50d069514e19ce8ac06eae754c23a8e6a8800d604b147306c48f2ed5fc28e972"
EXE_SHA = "499fac964063421824cd095e1dbf4d837bd3960bda852055e3fe1c29849ea0ab"
EXE = "storage/private/installers/6ef40e7c22184f1daff55ed0492702d5.exe"
SIZE = 117976432
PLAY = "https://play.google.com/store/apps/details?id=com.pixelgames.mi_juego"


def require(condition, message):
    if not condition:
        raise SystemExit(message)


def verify_file(root, relative, size, sha):
    path = root / relative
    require(path.resolve() == path and path.is_file(), f"Falta un archivo regular: {relative}")
    with path.open("rb") as stream:
        require(os.fstat(stream.fileno()).st_size == size, f"Tamaño incorrecto: {relative}")
        require(hashlib.file_digest(stream, "sha256").hexdigest() == sha, f"SHA-256 incorrecto: {relative}")
    return path


def verify_backup(args):
    root = args.source.absolute()
    manifest = root / "manifest.json"
    require(manifest.is_file() and manifest.resolve() == manifest, "Manifiesto inaccesible.")
    data = json.loads(manifest.read_text(encoding="utf-8"))
    require(data["database"] == "gaming_dev" and data["port"] == 55432, "Base de origen inesperada.")
    require(data["archive"] == {"path": "gaming_dev.dump", "bytes": 70331, "sha256": DB_SHA}, "Dump distinto de 8B.1.")
    require(data["files"] == [{"path": EXE, "bytes": SIZE, "sha256": EXE_SHA}], "Inventario distinto de 8B.1.")
    verify_file(root, "gaming_dev.dump", 70331, DB_SHA)
    source = verify_file(root, EXE, SIZE, EXE_SHA)
    if args.install:
        destination = Path("/var/lib/gaming") / EXE
        require(destination.parent.resolve() == destination.parent, "Directorio de destino inesperado.")
        if not destination.exists():
            with NamedTemporaryFile(dir=destination.parent, suffix=".part") as temporary:
                with source.open("rb") as stream:
                    shutil.copyfileobj(stream, temporary, 1024 * 1024)
                temporary.flush()
                os.fsync(temporary.fileno())
                os.chmod(temporary.name, 0o640)
                try:
                    os.link(temporary.name, destination)
                except FileExistsError:
                    pass
        verify_file(Path("/var/lib/gaming"), EXE, SIZE, EXE_SHA)
    print("Respaldo 8B.1 e instalador verificados.")


def secret_file(path, content):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o400)
    with os.fdopen(fd, "w", encoding="ascii") as output:
        output.write(content)


def make_env(args):
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        password = getpass.getpass("Contraseña del rol indicado: ")
        confirm = getpass.getpass("Confirma la contraseña: ")
    require(password == confirm and re.fullmatch(r"[A-Za-z0-9_-]{32,128}", password),
            "Usa la misma contraseña aleatoria del gestor de secretos, con 32 a 128 caracteres URL-safe.")
    template = (args.deploy / "gaming.env.example").read_text(encoding="utf-8")
    values = {
        "DJANGO_SECRET_KEY": secrets.token_urlsafe(64),
        "GAMING_DB_PASSWORD": password,
        "GAMING_MFA_KEY_FILE": "" if args.database == "gaming_test_base" else "/etc/gaming/mfa/keyring",
        "GAMING_DB_NAME": args.database,
        "GAMING_DB_USER": "gaming_test" if args.database == "gaming_test_base" else "gaming_app",
    }
    if args.database == "gaming_test_base":
        values["GAMING_STORAGE_ROOT"] = "/var/lib/gaming/test/storage"
        values["GAMING_STATIC_ROOT"] = "/var/lib/gaming/test/static"
    for name, value in values.items():
        template, count = re.subn(rf"^{name}=.*$", f"{name}={value}", template, flags=re.MULTILINE)
        require(count == 1, f"Plantilla inválida para {name}.")
    secret_file(args.output, template)


def render_nginx(args):
    uri = args.download_path
    require(re.fullmatch(r"/juegos/mishiro/descargas/[1-9][0-9]*/", uri), "Ruta de descarga inesperada.")
    for path in (args.certificate, args.key):
        require(re.fullmatch(r"/[A-Za-z0-9_./-]+", path), "Ruta TLS inválida.")
    require(re.fullmatch(r"[a-z_][a-z0-9_-]*", args.worker), "Usuario Nginx inválido.")
    source = args.deploy / "nginx"
    snippets = [name.read_text(encoding="utf-8") for name in
                (source / "gaming-http.conf", source / "gaming-proxy.conf", source / "gaming.conf")]
    http, proxy, vhost = snippets
    vhost = vhost.replace("/etc/letsencrypt/live/gaming.novasoftsl.com/fullchain.pem", args.certificate)
    vhost = vhost.replace("/etc/letsencrypt/live/gaming.novasoftsl.com/privkey.pem", args.key)
    proxy = proxy.replace('proxy_set_header Forwarded "";',
                          'proxy_set_header Forwarded "";\nproxy_set_header X-Forwarded-Port "";')
    _, marker, tls = vhost.partition("server {\n    listen 443 ssl;")
    require(marker and tls.count("    location / {") == 1, "Cambió el formato del vhost base.")
    locations = """    client_max_body_size 1m;
    client_body_temp_path /var/cache/gaming-nginx/body;
    proxy_temp_path /var/cache/gaming-nginx/proxy;

    location = /MISHIRO.exe {
        add_header Cache-Control "no-store" always;
        return 302 DOWNLOAD_URI;
    }

    location = /MISHIRO.apk {
        add_header Cache-Control "no-store" always;
        return 302 "PLAY_URL";
    }

"""
    tls = tls.replace("    location / {", locations.replace("DOWNLOAD_URI", uri).replace("PLAY_URL", PLAY)
                      + "    location / {")
    tls = tls.replace("    ssl_protocols", "    access_log /var/log/gaming-nginx/access.log gaming_minimal;\n"
                      "    error_log /var/log/gaming-nginx/error.log warn;\n    ssl_protocols")
    http += "\nlog_format gaming_minimal '$remote_addr $request_method $uri $status $body_bytes_sent $request_time';\n"
    args.output.mkdir(mode=0o750)
    (args.output / "gaming-http.conf").write_text(http, encoding="utf-8")
    (args.output / "gaming-proxy.conf").write_text(proxy, encoding="utf-8")
    public = vhost.partition(marker)[0] + marker + tls
    (args.output / "gaming.novasoftsl.com").write_text(public, encoding="utf-8")

    preview = "server {\n    listen 127.0.0.1:18443 ssl;" + tls.replace("    listen [::]:443 ssl;\n", "")
    preview = preview.replace("    if ($host != gaming.novasoftsl.com) { return 421; }",
                              "    if ($http_host != gaming.novasoftsl.com:18443) { return 421; }")
    preview = preview.replace("/etc/nginx/snippets/gaming-proxy.conf", "/etc/gaming/preview/proxy.conf")
    preview = preview.replace("/var/cache/gaming-nginx/", "/var/cache/gaming-nginx/preview-")
    preview = preview.replace("/var/log/gaming-nginx/", "/var/log/gaming-nginx/preview-")
    (args.output / "preview-proxy.conf").write_text(
        proxy.replace("proxy_set_header Host $host;", "proxy_set_header Host $http_host;"), encoding="utf-8",
    )
    config = (
        f"user {args.worker};\nworker_processes 1;\npid /run/gaming-preview.pid;\n"
        "error_log /var/log/gaming-nginx/preview-master.log warn;\n"
        "events { worker_connections 128; }\nhttp {\n"
        "    include /etc/nginx/mime.types;\n"
        "    default_type application/octet-stream;\n"
        "    client_body_temp_path /var/cache/gaming-nginx/preview-body;\n"
        "    proxy_temp_path /var/cache/gaming-nginx/preview-proxy;\n"
        "    fastcgi_temp_path /var/cache/gaming-nginx/preview-fastcgi;\n"
        "    uwsgi_temp_path /var/cache/gaming-nginx/preview-uwsgi;\n"
        "    scgi_temp_path /var/cache/gaming-nginx/preview-scgi;\n"
        + http + preview + "}\n"
    )
    (args.output / "preview-nginx.conf").write_text(config, encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(required=True)
    backup = commands.add_parser("backup")
    backup.add_argument("source", type=Path)
    backup.add_argument("--install", action="store_true")
    backup.set_defaults(action=verify_backup)
    env = commands.add_parser("env")
    env.add_argument("deploy", type=Path)
    env.add_argument("output", type=Path)
    env.add_argument("--database", choices=["gaming_db", "gaming_test_base"], default="gaming_db")
    env.set_defaults(action=make_env)
    nginx = commands.add_parser("nginx")
    nginx.add_argument("deploy", type=Path)
    nginx.add_argument("output", type=Path)
    nginx.add_argument("download_path")
    nginx.add_argument("certificate")
    nginx.add_argument("key")
    nginx.add_argument("worker")
    nginx.set_defaults(action=render_nginx)
    args = parser.parse_args()
    try:
        args.action(args)
    except (OSError, KeyError, ValueError, getpass.GetPassWarning) as error:
        sys.exit(f"No se pudo completar {args.action.__name__} ({type(error).__name__}).")


if __name__ == "__main__":
    main()

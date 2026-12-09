param(
    [Parameter(Mandatory = $true)][string] $Project,
    [Parameter(Mandatory = $true)][string] $Archive
)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.IO.Compression
Add-Type -AssemblyName System.IO.Compression.FileSystem
$root = (Resolve-Path -LiteralPath $Project).Path
$output = [IO.Path]::GetFullPath($Archive)
if ($output.StartsWith($root + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase)) {
    throw 'Guarda el paquete fuera del proyecto.'
}
if (Test-Path -LiteralPath $output) { throw 'El paquete ya existe.' }
$paths = @(
    'styles.css', 'script.js', 'favicon.ico',
    'assets/Gaming-NovaSoft-logo.svg', 'assets/mishiro-hero.png', 'assets/don-julio-poster.jpg',
    'backend/manage.py', 'backend/requirements.txt', 'backend/requirements-production.txt',
    'deploy/gunicorn.conf.py', 'deploy/gaming.env.example', 'deploy/systemd/gaming.service',
    'deploy/nginx/gaming.conf', 'deploy/nginx/gaming-http.conf', 'deploy/nginx/gaming-proxy.conf',
    'deploy/ionos/prepare.py', 'deploy/ionos/preflight.py', 'deploy/FASE8C-IONOS.md'
)
$rootLength = $root.Length + 1
$extensions = @('.py', '.html', '.xml', '.css', '.js', '.gif', '.jpg', '.png', '.svg', '.webp', '.ico', '.woff', '.woff2')
foreach ($prefix in @('backend/config', 'backend/games')) {
    $paths += Get-ChildItem -LiteralPath (Join-Path $root $prefix) -Recurse -File |
        Where-Object {
            $_.Extension -in $extensions -and
            $_.FullName -notmatch '[\\/]__pycache__[\\/]' -and
            ($_.Attributes -band [IO.FileAttributes]::ReparsePoint) -eq 0
        } | ForEach-Object { $_.FullName.Substring($rootLength).Replace('\', '/') }
}
$paths = $paths | Sort-Object -Unique
foreach ($relative in $paths) {
    $entry = Get-Item -LiteralPath (Join-Path $root $relative)
    if ($entry.PSIsContainer -or ($entry.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw "El origen no es un archivo regular: $relative"
    }
}
$zip = [IO.Compression.ZipFile]::Open($output, [IO.Compression.ZipArchiveMode]::Create)
try {
    foreach ($relative in $paths) {
        [void][IO.Compression.ZipFileExtensions]::CreateEntryFromFile(
            $zip, (Join-Path $root $relative), $relative, [IO.Compression.CompressionLevel]::Optimal
        )
    }
}
finally {
    $zip.Dispose()
}
Get-FileHash -Algorithm SHA256 -LiteralPath $output

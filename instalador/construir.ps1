# Crea "Instalar PC Local Tracker.exe". No descarga nada: usa el Python de .venv y el compilador de Windows.
$ErrorActionPreference = 'Stop'
$raiz = Split-Path $PSScriptRoot
$tmp  = Join-Path $env:TEMP ('panelpc_' + [guid]::NewGuid().ToString('N'))
$prog = Join-Path $tmp 'programa'
$csc  = "$env:SystemRoot\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
$py   = (Get-Content "$raiz\.venv\pyvenv.cfg" | Where-Object { $_ -match '^home = ' }) -replace '^home = '

function Copy-Carpeta($origen, $destino, $mas) {
    & robocopy $origen $destino /E /NFL /NDL /NJH /NJS /NP /MT:8 @mas | Out-Null
    if ($LASTEXITCODE -ge 8) { throw "No se pudo copiar $origen" }
}
function New-Icono($ruta) {
    Add-Type -AssemblyName System.Drawing
    $pngs = foreach ($n in 16, 24, 32, 48, 256) {
        $b = New-Object Drawing.Bitmap $n, $n
        $g = [Drawing.Graphics]::FromImage($b); $g.SmoothingMode = 'AntiAlias'; $g.ScaleTransform($n / 32, $n / 32)
        $p = New-Object Drawing.Drawing2D.GraphicsPath
        foreach ($c in @(0, 0, 180), @(18, 0, 270), @(18, 18, 0), @(0, 18, 90)) { $p.AddArc([single]($c[0] + 0.5), [single]($c[1] + 0.5), 13, 13, $c[2], 90) }
        $p.CloseFigure()
        $g.FillPath((New-Object Drawing.SolidBrush ([Drawing.Color]::FromArgb(24, 95, 165))), $p)
        $l = New-Object Drawing.Pen ([Drawing.Color]::White), 3
        $l.LineJoin = 'Round'; $l.StartCap = $l.EndCap = 'Round'
        $g.DrawLines($l, [Drawing.PointF[]]@('5,18', '10,18', '14,8', '19,24', '22,16', '27,16' | ForEach-Object { $x, $y = $_ -split ','; New-Object Drawing.PointF $x, $y }))
        $m = New-Object IO.MemoryStream; $b.Save($m, [Drawing.Imaging.ImageFormat]::Png); $g.Dispose(); $b.Dispose()
        , @($n, $m.ToArray())
    }
    $w = New-Object IO.BinaryWriter ([IO.File]::Create($ruta))
    $w.Write([uint16]0); $w.Write([uint16]1); $w.Write([uint16]$pngs.Count); $pos = 6 + 16 * $pngs.Count
    foreach ($i in $pngs) { $t = [byte]($i[0] % 256); $w.Write($t); $w.Write($t); $w.Write([uint16]0); $w.Write([uint16]1); $w.Write([uint16]32); $w.Write([uint32]$i[1].Length); $w.Write([uint32]$pos); $pos += $i[1].Length }
    foreach ($i in $pngs) { $w.Write([byte[]]$i[1]) }
    $w.Close()
}
function Invoke-Csc { & $csc /nologo /utf8output /codepage:65001 /optimize /target:winexe /platform:x64 "/win32icon:$tmp\panel.ico" @args; if ($LASTEXITCODE) { throw 'No se pudo compilar.' } }

try {
    New-Item -ItemType Directory -Force "$prog\python" | Out-Null
    # Python propio, sin lo que el panel no usa
    foreach ($f in 'pythonw.exe', 'python3.dll', "python3$((Get-Content "$raiz\.venv\pyvenv.cfg" | Where-Object { $_ -match '^version' }) -replace '.*= 3\.(\d+).*', '$1').dll", 'vcruntime140.dll', 'vcruntime140_1.dll', 'LICENSE.txt') { Copy-Item "$py\$f" "$prog\python" }
    Copy-Carpeta "$py\DLLs" "$prog\python\DLLs" @('/XF', '_test*', 'tcl*.dll', 'tk*.dll', '_tkinter.pyd', '*.ico', '_ctypes_test.pyd')
    Copy-Carpeta "$py\Lib" "$prog\python\Lib" @('/XD', 'site-packages', 'test', 'tests', 'idlelib', 'tkinter', 'turtledemo', 'ensurepip', '__pycache__')
    Copy-Carpeta "$raiz\.venv\Lib\site-packages" "$prog\python\Lib\site-packages" @('/XD', 'pip', 'pip-*', '__pycache__')
    foreach ($d in 'app', 'presentmon') { Copy-Carpeta "$raiz\$d" "$prog\$d" @('/XD', '__pycache__') }
    # El panel enseña la versión: sale de Comun.cs, como la del instalador
    if ((Get-Content "$raiz\instalador\Comun.cs" -Raw) -notmatch 'Version = "([0-9.]+)"') { throw 'No se encuentra la versión.' }
    [IO.File]::WriteAllText("$prog\app\version.txt", $Matches[1])
    # De LibreHardwareMonitor solo hace falta la biblioteca, no su programa con ventanas
    Copy-Carpeta "$raiz\lhm" "$prog\lhm" @('/LEV:1', '/XF', 'LibreHardwareMonitor.exe*', 'Aga.Controls.*', 'OxyPlot*.dll', 'Microsoft.Win32.TaskScheduler.dll', '*.pdb', '*.xml')
    Copy-Item "$raiz\GUIA.md" $prog
    Copy-Carpeta "$raiz\licencias\windows" "$prog\licencias" @()
    Copy-Item "$raiz\licencias\LEEME.txt" "$prog\licencias"
    # -s: sin él, los .pyc guardarían la carpeta (y el nombre de usuario) de quien lo compila
    & "$py\python.exe" -m compileall -q -j 4 -s "$prog" --invalidation-mode unchecked-hash "$prog\app" "$prog\python\Lib" | Out-Null
    if (-not (Get-ChildItem "$prog\app\__pycache__\recolector*.pyc")) { throw 'No se pudo preparar el código.' }

    New-Icono "$tmp\panel.ico"
    $s = $PSScriptRoot
    Invoke-Csc "/win32manifest:$s\normal.manifest" /r:System.Windows.Forms.dll /r:System.Drawing.dll "/out:$prog\PCLocalTracker.exe" "$s\Comun.cs" "$s\PCLocalTracker.cs"
    $refs = '/r:System.Windows.Forms.dll', '/r:System.Drawing.dll', '/r:System.IO.Compression.dll', '/r:System.IO.Compression.FileSystem.dll'
    Invoke-Csc "/win32manifest:$s\admin.manifest" @refs "/out:$prog\Desinstalar.exe" "$s\Comun.cs" "$s\Instalador.cs"
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    [IO.Compression.ZipFile]::CreateFromDirectory($prog, "$tmp\programa.zip")
    Invoke-Csc "/win32manifest:$s\admin.manifest" @refs "/resource:$tmp\programa.zip,programa.zip" "/out:$raiz\Instalar PC Local Tracker.exe" "$s\Comun.cs" "$s\Instalador.cs"
    Write-Host ('Listo: {0} ({1:N0} MB)' -f "$raiz\Instalar PC Local Tracker.exe", ((Get-Item "$raiz\Instalar PC Local Tracker.exe").Length / 1MB))
    if ($args -contains '-conservar') { Write-Host $tmp }
} finally {
    if ($args -notcontains '-conservar') { Remove-Item $tmp -Recurse -Force -ErrorAction SilentlyContinue }
}

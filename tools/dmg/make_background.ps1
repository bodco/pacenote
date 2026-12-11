# PB-244: draws the disk image background, 1x (72 dpi) and 2x (144 dpi), in the Roadbook light colours.
# A developer tool, run on Windows (System.Drawing) when the picture or the layout numbers change; the PNGs are
# committed and the release build only reads them. The numbers below must equal tools/make_dmg.py (a test checks it).
#
#   powershell -NoProfile -File tools/dmg/make_background.ps1
Add-Type -AssemblyName System.Drawing

$W = 640; $H = 440
$AppX = 170; $AppsX = 470; $RowY = 190; $IconSize = 96
$LineEn = 'Drag Pacenote to Applications'
$LineUk = 'Перетягніть Pacenote в Applications'

function Rgb($hex) { [System.Drawing.ColorTranslator]::FromHtml($hex) }
$paper = Rgb '#F3EFE4'; $ink = Rgb '#14120E'; $ink2 = Rgb '#47423A'; $rule = Rgb '#D3CBB8'; $accent = Rgb '#FFD60A'

foreach ($s in 1, 2) {
    $bmp = New-Object System.Drawing.Bitmap ($W * $s), ($H * $s)
    $bmp.SetResolution(72 * $s, 72 * $s)
    $g = [System.Drawing.Graphics]::FromImage($bmp)
    $g.ScaleTransform($s, $s)
    $g.SmoothingMode = 'AntiAlias'
    $g.TextRenderingHint = 'AntiAliasGridFit'
    $g.Clear($paper)

    # yellow header band with the instruction (square corners, Roadbook)
    $g.FillRectangle((New-Object System.Drawing.SolidBrush $accent), 0, 0, $W, 92)
    $g.FillRectangle((New-Object System.Drawing.SolidBrush $ink), 0, 92, $W, 3)
    $fmt = New-Object System.Drawing.StringFormat
    $fmt.Alignment = 'Center'; $fmt.LineAlignment = 'Center'
    $big = New-Object System.Drawing.Font 'Arial Narrow', 30, ([System.Drawing.FontStyle]::Bold), 'Pixel'
    $small = New-Object System.Drawing.Font 'Arial Narrow', 19, ([System.Drawing.FontStyle]::Regular), 'Pixel'
    $g.DrawString($LineEn.ToUpper(), $big, (New-Object System.Drawing.SolidBrush $ink), (New-Object System.Drawing.RectangleF 0, 10, $W, 46), $fmt)
    $g.DrawString($LineUk, $small, (New-Object System.Drawing.SolidBrush $ink), (New-Object System.Drawing.RectangleF 0, 54, $W, 30), $fmt)

    # arrow from the app to Applications
    $x0 = $AppX + $IconSize / 2 + 34; $x1 = $AppsX - $IconSize / 2 - 34
    $ib = New-Object System.Drawing.SolidBrush $ink
    $g.FillRectangle($ib, $x0, $RowY - 4, ($x1 - $x0 - 14), 8)
    $head = [System.Drawing.PointF[]]@((New-Object System.Drawing.PointF ($x1 - 26), ($RowY - 20)), (New-Object System.Drawing.PointF $x1, $RowY), (New-Object System.Drawing.PointF ($x1 - 26), ($RowY + 20)))
    $g.FillPolygon($ib, $head)

    # thin rule above the Read me first icon
    $g.FillRectangle((New-Object System.Drawing.SolidBrush $rule), 60, 296, ($W - 120), 1)

    $out = Join-Path $PSScriptRoot ($(if ($s -eq 1) { 'background.png' } else { 'background@2x.png' }))
    $bmp.Save($out, [System.Drawing.Imaging.ImageFormat]::Png)
    $g.Dispose(); $bmp.Dispose()
    Write-Output "wrote $out"
}

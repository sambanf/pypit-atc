param(
    [string]$SourcePath = "$PSScriptRoot\logo.jpg",
    [string]$IcoPath = "$PSScriptRoot\pypit_atc.ico",
    [string]$UiLogoPath = "$PSScriptRoot\pypit_atc_logo.png",
    [string]$PreviewPath = "$PSScriptRoot\pypit_atc_256.png"
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

Add-Type -AssemblyName System.Drawing

function New-CircularLogoBitmap {
    param(
        [System.Drawing.Image]$Src,
        [int]$Size
    )

    # Crop square tightly around the pipit bird + radar badge, above the bottom text
    $cropSize = [int]([Math]::Round($Src.Width * 0.665))
    $cropX = [int]([Math]::Round(($Src.Width - $cropSize) / 2.0))
    $cropY = [int]([Math]::Round($Src.Height * 0.076))

    $bmp = New-Object System.Drawing.Bitmap($Size, $Size, [System.Drawing.Imaging.PixelFormat]::Format32bppArgb)
    $g = [System.Drawing.Graphics]::FromImage($bmp)
    try {
        $g.SmoothingMode = [System.Drawing.Drawing2D.SmoothingMode]::HighQuality
        $g.InterpolationMode = [System.Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
        $g.PixelOffsetMode = [System.Drawing.Drawing2D.PixelOffsetMode]::HighQuality
        $g.CompositingQuality = [System.Drawing.Drawing2D.CompositingQuality]::HighQuality
        $g.Clear([System.Drawing.Color]::Transparent)

        $path = New-Object System.Drawing.Drawing2D.GraphicsPath
        $pad = [Math]::Max(1, [int]([Math]::Round($Size * 0.02)))
        $path.AddEllipse($pad, $pad, $Size - 2 * $pad, $Size - 2 * $pad)
        $g.SetClip($path)

        $destRect = New-Object System.Drawing.Rectangle(0, 0, $Size, $Size)
        $srcRect = New-Object System.Drawing.Rectangle($cropX, $cropY, $cropSize, $cropSize)
        $g.DrawImage($Src, $destRect, $srcRect, [System.Drawing.GraphicsUnit]::Pixel)

        # Clean glowing cyan border ring matching the radar aesthetic
        $g.ResetClip()
        $ringWidth = [Math]::Max(1.2, $Size * 0.028)
        $ringPen = New-Object System.Drawing.Pen([System.Drawing.Color]::FromArgb(230, 145, 232, 255), $ringWidth)
        $ringInset = $pad + ($ringWidth / 2.0)
        $g.DrawEllipse($ringPen, [float]$ringInset, [float]$ringInset, [float]($Size - 2 * $ringInset), [float]($Size - 2 * $ringInset))
        $ringPen.Dispose()
        $path.Dispose()
    } finally {
        $g.Dispose()
    }
    return $bmp
}

$src = [System.Drawing.Image]::FromFile($SourcePath)
try {
    # 1. Build UI header logo PNG (48x48)
    $uiBmp = New-CircularLogoBitmap -Src $src -Size 48
    $uiBmp.Save($UiLogoPath, [System.Drawing.Imaging.ImageFormat]::Png)
    $uiBmp.Dispose()

    # 2. Build multi-resolution PNG-in-ICO (16, 32, 48, 64, 128, 256)
    $sizes = @(16, 32, 48, 64, 128, 256)
    $pngChunks = @()
    foreach ($sz in $sizes) {
        $b = New-CircularLogoBitmap -Src $src -Size $sz
        $ms = New-Object System.IO.MemoryStream
        $b.Save($ms, [System.Drawing.Imaging.ImageFormat]::Png)
        $pngChunks += ,($sz, $ms.ToArray())
        $ms.Dispose()
        $b.Dispose()
    }

    $fs = [System.IO.File]::Open($IcoPath, [System.IO.FileMode]::Create)
    $bw = New-Object System.IO.BinaryWriter($fs)
    try {
        # ICONDIR header
        $bw.Write([UInt16]0)
        $bw.Write([UInt16]1)
        $bw.Write([UInt16]$pngChunks.Count)

        $offset = [UInt32](6 + 16 * $pngChunks.Count)
        foreach ($item in $pngChunks) {
            $sz = [int]$item[0]
            $bytes = [byte[]]$item[1]
            $dim = if ($sz -ge 256) { [byte]0 } else { [byte]$sz }
            $bw.Write($dim)              # width
            $bw.Write($dim)              # height
            $bw.Write([byte]0)           # color palette
            $bw.Write([byte]0)           # reserved
            $bw.Write([UInt16]1)         # color planes
            $bw.Write([UInt16]32)        # bits per pixel
            $bw.Write([UInt32]$bytes.Length)
            $bw.Write($offset)
            $offset += [UInt32]$bytes.Length
        }

        foreach ($item in $pngChunks) {
            $bw.Write([byte[]]$item[1])
        }
    } finally {
        $bw.Dispose()
        $fs.Dispose()
    }
} finally {
    $src.Dispose()
}

Write-Output "Generated: $IcoPath, $UiLogoPath, $PreviewPath"

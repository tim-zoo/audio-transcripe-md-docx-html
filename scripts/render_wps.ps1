param(
    [Parameter(Mandatory=$true)][string]$InputDocx,
    [Parameter(Mandatory=$true)][string]$OutputPdf
)

$ErrorActionPreference = 'Stop'
$source = (Resolve-Path -LiteralPath $InputDocx).ProviderPath
$target = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutputPdf)
if ([IO.Path]::GetExtension($source) -ne '.docx' -or [IO.Path]::GetExtension($target) -ne '.pdf') {
    throw 'Pass a DOCX input and a PDF output.'
}
$folder = Join-Path ([IO.Path]::GetTempPath()) ('audio-transcribe-' + [Guid]::NewGuid().ToString('N'))
$null = New-Item -ItemType Directory -Path $folder
$activeWps = @(Get-Process -Name 'wps' -ErrorAction SilentlyContinue).Count -gt 0
$app = $null
$document = $null
$documents = $null
try {
    $copy = Join-Path $folder 'input.docx'
    $preview = Join-Path $folder 'preview.pdf'
    Copy-Item -LiteralPath $source -Destination $copy
    $app = New-Object -ComObject KWPS.Application
    if (-not $activeWps) {
        $app.Visible = $false
        $app.DisplayAlerts = 0
    }
    $documents = $app.Documents
    try {
        $document = $documents.Open($copy, $false, $true, $false)
        $document.Repaginate()
        $document.ExportAsFixedFormat($preview, 17)
    } finally {
        if ($null -ne $document) {
            try { $document.Close(0) }
            finally { [void][Runtime.InteropServices.Marshal]::ReleaseComObject($document) }
        }
    }
    $null = [IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($target))
    Copy-Item -LiteralPath $preview -Destination $target -Force
    Write-Output $target
} finally {
    try {
        if ($null -ne $app -and -not $activeWps -and $null -ne $documents -and $documents.Count -eq 0) {
            $app.Quit()
        }
    } finally {
        if ($null -ne $documents) { [void][Runtime.InteropServices.Marshal]::ReleaseComObject($documents) }
        if ($null -ne $app) { [void][Runtime.InteropServices.Marshal]::ReleaseComObject($app) }
        Remove-Item -LiteralPath $folder -Recurse -Force
    }
}

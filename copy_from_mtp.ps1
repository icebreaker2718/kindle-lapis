# Copies system\vocabulary\vocab.db from a Kindle without a drive letter (MTP) into -Dest.
# Exit code: 0 copied, 2 no Kindle, 3 a Kindle whose vocab.db can't be seen.
param([Parameter(Mandatory = $true)][string]$Dest)
$ErrorActionPreference = 'Stop'
$shell = New-Object -ComObject Shell.Application

function Get-Children($folder) {
    $items = $folder.Items()
    try { $items.Filter(0x20 -bor 0x40 -bor 0x80, '*') } catch { }  # folders, files, hidden ones too
    return @($items)
}

function Get-Child($folder, [string[]]$names) {
    foreach ($item in (Get-Children $folder)) {
        if ($names -contains $item.Name) { return $item }
    }
    foreach ($name in $names) {
        try { $item = $folder.ParseName($name); if ($item) { return $item } } catch { }
    }
    return $null
}

$seen = $false
foreach ($device in @($shell.NameSpace(17).Items())) {  # 17: This PC
    if ($device.IsFileSystem -or -not $device.IsFolder) { continue }
    $isKindle = $device.Name -match 'kindle'
    if ($isKindle) { $seen = $true }
    try { $stores = Get-Children $device.GetFolder } catch { continue }
    foreach ($store in $stores) {
        if (-not $store.IsFolder) { continue }
        $system = Get-Child $store.GetFolder @('system')
        if (-not $system) { continue }
        $vocabulary = Get-Child $system.GetFolder @('vocabulary')
        if (-not $vocabulary) { continue }
        $file = Get-Child $vocabulary.GetFolder @('vocab.db', 'vocab')  # without .db when Explorer hides extensions
        if (-not $file) { continue }

        $target = Join-Path $Dest 'vocab.db'
        $shell.NameSpace($Dest).CopyHere($file, 4 + 16 + 1024)  # no progress window, no questions, no error window
        $last = -1
        for ($i = 0; $i -lt 240; $i++) {  # CopyHere returns before the copy is done
            Start-Sleep -Milliseconds 250
            if (-not (Test-Path -LiteralPath $target)) { continue }
            $size = (Get-Item -LiteralPath $target).Length
            if ($size -gt 0 -and $size -eq $last) {
                try { [IO.File]::Open($target, 'Open', 'Read', 'None').Close(); exit 0 } catch { }
            }
            $last = $size
        }
        Write-Error 'Copying vocab.db from the Kindle took too long.'
    }
}
if ($seen) { exit 3 }
exit 2

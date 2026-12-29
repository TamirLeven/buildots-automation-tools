@echo off
setlocal enabledelayedexpansion
title Name Classification Groups

rem ===================================================================
rem  NAME CLASSIFICATION GROUPS - self-contained, safe to copy anywhere.
rem  Needs nothing installed: the engine below is PowerShell, which
rem  ships with Windows.
rem
rem  Everything after line 74 is the engine. Rebuild with
rem  .claude/scripts/build_standalone_bat.py - never hand-edit it here.
rem ===================================================================

set "PATHFILE=%TEMP%\ncg_out_%RANDOM%.txt"
set "TMPPS=%TEMP%\ncg_engine_%RANDOM%.ps1"

where powershell >nul 2>&1
if errorlevel 1 (
  echo.
  echo   ERROR: Windows PowerShell was not found on this computer.
  echo   It normally lives in
  echo     %SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe
  echo.
  pause
  exit /b 9
)

rem ---- unpack the embedded engine -----------------------------------
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "Get-Content -LiteralPath '%~f0' -Encoding UTF8 | Select-Object -Skip 74 | Set-Content -LiteralPath '%TMPPS%' -Encoding UTF8" >nul 2>&1

if not exist "%TMPPS%" (
  echo.
  echo   ERROR: could not unpack the engine to %TMPPS%
  echo   Check that you can write to your TEMP folder.
  echo.
  pause
  exit /b 8
)

cls
powershell -NoProfile -ExecutionPolicy Bypass -File "%TMPPS%" -ConfirmFirst -PromptForFiles -PathFile "%PATHFILE%" %*
set "RC=%ERRORLEVEL%"

echo.
if "%RC%"=="2" (
  echo  ####################################################################
  echo  #   NOT FINISHED - some groups are still unnamed.                  #
  echo  #   You are missing some of the project's CU / zone row configs.   #
  echo  #   Run this again with ALL of them, plus the classification.      #
  echo  #   A file was still saved so you can compare - do NOT upload it.  #
  echo  ####################################################################
) else if "%RC%"=="0" (
  echo   Done - see SAVED TO above for the file name.
) else if "%RC%"=="1" (
  echo   Stopped. Nothing was saved.
) else (
  echo   Something went wrong - see the message above. Nothing was saved.
)

if exist "%PATHFILE%" (
  set /p "OUTFILE="<"%PATHFILE%"
  if exist "!OUTFILE!" (
    echo.
    echo   Opening the folder with the file selected...
    explorer /select,"!OUTFILE!"
  )
  del "%PATHFILE%" >nul 2>&1
)
del "%TMPPS%" >nul 2>&1

echo.
pause
exit /b %RC%
<#
Name SystemClassificationGroupDefinitions groups after their model filenames.

A PowerShell port of name_classification_groups.py, for machines with no Python.
Windows PowerShell 5.1 only - no modules, no installs.

Behaviour must stay identical to the Python engine; the two are parity-tested by
.claude/scripts/parity_test.py. Change both, or neither.
#>

# PositionalBinding=$false matters: without it -Output (and every other named
# parameter) quietly swallows the first dropped file path as a positional value.
[CmdletBinding(PositionalBinding = $false)]
param(
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]] $InputPaths,
    [string] $Output,
    [string] $PathFile,
    [switch] $PromptForFiles,
    [switch] $ConfirmFirst,
    [switch] $DryRun,
    [switch] $RenameExisting,
    [switch] $WriteAnyway,
    [switch] $AllowIncomplete,
    [switch] $OverwriteOutput
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version 2.0

$CLASSIFICATION_BASENAME = 'SystemClassificationGroupDefinitions.json'
$RULE = '=' * 68
$THIN = '-' * 68

# ----------------------------------------------------------------- JSON output

# Python's json.dumps(indent=2, ensure_ascii=False), reproduced exactly: only
# ", \ and control characters are escaped, and empty containers stay on one line.
function ConvertTo-JsonText {
    param($Value, [System.Text.StringBuilder] $Sb, [int] $Level = 0)

    $pad = ' ' * (2 * $Level)
    $padIn = ' ' * (2 * ($Level + 1))

    if ($null -eq $Value) { [void]$Sb.Append('null'); return }

    if ($Value -is [bool]) {
        [void]$Sb.Append($(if ($Value) { 'true' } else { 'false' })); return
    }
    if ($Value -is [string]) { [void]$Sb.Append((Format-JsonString $Value)); return }
    if ($Value -is [int] -or $Value -is [long] -or $Value -is [int16] -or $Value -is [byte]) {
        [void]$Sb.Append($Value.ToString([cultureinfo]::InvariantCulture)); return
    }
    if ($Value -is [double] -or $Value -is [single] -or $Value -is [decimal]) {
        $d = [double]$Value
        $text = if ($d -eq [math]::Floor($d) -and [math]::Abs($d) -lt 1e15) {
            $d.ToString('0.0', [cultureinfo]::InvariantCulture)
        } else {
            $d.ToString('R', [cultureinfo]::InvariantCulture)
        }
        [void]$Sb.Append($text); return
    }

    if ($Value -is [System.Collections.IList]) {
        if ($Value.Count -eq 0) { [void]$Sb.Append('[]'); return }
        [void]$Sb.Append("[`n")
        for ($i = 0; $i -lt $Value.Count; $i++) {
            [void]$Sb.Append($padIn)
            ConvertTo-JsonText -Value $Value[$i] -Sb $Sb -Level ($Level + 1)
            if ($i -lt $Value.Count - 1) { [void]$Sb.Append(',') }
            [void]$Sb.Append("`n")
        }
        [void]$Sb.Append($pad); [void]$Sb.Append(']'); return
    }

    if ($Value -is [System.Management.Automation.PSCustomObject]) {
        $props = @($Value.PSObject.Properties)
        if ($props.Count -eq 0) { [void]$Sb.Append('{}'); return }
        [void]$Sb.Append("{`n")
        for ($i = 0; $i -lt $props.Count; $i++) {
            [void]$Sb.Append($padIn)
            [void]$Sb.Append((Format-JsonString $props[$i].Name))
            [void]$Sb.Append(': ')
            ConvertTo-JsonText -Value $props[$i].Value -Sb $Sb -Level ($Level + 1)
            if ($i -lt $props.Count - 1) { [void]$Sb.Append(',') }
            [void]$Sb.Append("`n")
        }
        [void]$Sb.Append($pad); [void]$Sb.Append('}'); return
    }

    [void]$Sb.Append((Format-JsonString ([string]$Value)))
}

function Format-JsonString {
    param([string] $Text)
    $sb = New-Object System.Text.StringBuilder
    [void]$sb.Append('"')
    foreach ($ch in $Text.ToCharArray()) {
        switch ($ch) {
            '"'  { [void]$sb.Append('\"'); continue }
            '\'  { [void]$sb.Append('\\'); continue }
            "`n" { [void]$sb.Append('\n'); continue }
            "`r" { [void]$sb.Append('\r'); continue }
            "`t" { [void]$sb.Append('\t'); continue }
            "`b" { [void]$sb.Append('\b'); continue }
            "`f" { [void]$sb.Append('\f'); continue }
            default {
                if ([int]$ch -lt 0x20) {
                    [void]$sb.AppendFormat('\u{0:x4}', [int]$ch)
                } else {
                    [void]$sb.Append($ch)
                }
            }
        }
    }
    [void]$sb.Append('"')
    return $sb.ToString()
}

# ----------------------------------------------------------------- loading

function Read-JsonFile {
    param([string] $Path)
    $text = [System.IO.File]::ReadAllText($Path, [System.Text.Encoding]::UTF8)
    if ($text.Length -gt 0 -and $text[0] -eq [char]0xFEFF) { $text = $text.Substring(1) }
    return $text | ConvertFrom-Json
}

function Test-Classification {
    param($Obj)
    if ($null -eq $Obj -or -not ($Obj -is [System.Management.Automation.PSCustomObject])) { return $false }
    $gd = $Obj.PSObject.Properties['group_definitions']
    if ($null -eq $gd -or $null -eq $gd.Value) { return $false }
    if (-not ($gd.Value -is [System.Management.Automation.PSCustomObject])) { return $false }
    $pv = $gd.Value.PSObject.Properties['property_values']
    if ($null -eq $pv) { return $false }
    return ($pv.Value -is [System.Collections.IList])
}

function Expand-InputPath {
    param([string] $Path, [string] $WorkDir, [string] $Tag)
    if (Test-Path -LiteralPath $Path -PathType Container) {
        return @(Get-ChildItem -LiteralPath $Path -Filter *.json -Recurse -File | Sort-Object FullName | ForEach-Object { $_.FullName })
    }
    $ext = [System.IO.Path]::GetExtension($Path).ToLowerInvariant()
    if ($ext -eq '.zip') {
        $dest = Join-Path $WorkDir $Tag
        New-Item -ItemType Directory -Force -Path $dest | Out-Null
        Add-Type -AssemblyName System.IO.Compression.FileSystem
        [System.IO.Compression.ZipFile]::ExtractToDirectory($Path, $dest)
        return @(Get-ChildItem -LiteralPath $dest -Filter *.json -Recurse -File | Sort-Object FullName | ForEach-Object { $_.FullName })
    }
    if ($ext -eq '.json') { return @($Path) }
    throw "Unsupported input (expected .json, .zip or a folder): $Path"
}

# ----------------------------------------------------------------- mapping

# Row configs are only harvested for document_id/filename pairs, so the fast
# .NET deserializer is used here: order does not matter and dictionaries walk
# far quicker than PSCustomObjects.
function Add-DocMapFromFile {
    param([string] $Path, $Map, $Candidates, $Conflicts)

    Add-Type -AssemblyName System.Web.Extensions
    $ser = New-Object System.Web.Script.Serialization.JavaScriptSerializer
    $ser.MaxJsonLength = [int]::MaxValue
    $ser.RecursionLimit = 2000
    $root = $ser.DeserializeObject([System.IO.File]::ReadAllText($Path, [System.Text.Encoding]::UTF8))

    $added = 0
    $stack = New-Object System.Collections.Stack
    $stack.Push($root)
    while ($stack.Count -gt 0) {
        $x = $stack.Pop()
        if ($x -is [System.Collections.IDictionary]) {
            # Dictionary<string,object> exposes ContainsKey, not Contains.
            if ($x.ContainsKey('document_id') -and $x.ContainsKey('filename')) {
                $docId = $x['document_id']; $fileName = $x['filename']
                if ($null -ne $docId -and $null -ne $fileName) {
                    $key = [string]$docId; $value = [string]$fileName
                    if (-not $Candidates.ContainsKey($key)) {
                        $Candidates[$key] = New-Object 'System.Collections.Generic.HashSet[string]'
                    }
                    [void]$Candidates[$key].Add($value)
                    if (-not $Map.ContainsKey($key)) {
                        $Map[$key] = $value
                        $added++
                    } elseif ($Map[$key] -ne $value) {
                        [void]$Conflicts.Add([pscustomobject]@{ document_id = $key; kept = $Map[$key]; ignored = $value })
                    }
                }
            }
            foreach ($v in $x.Values) { $stack.Push($v) }
        } elseif ($x -is [System.Collections.IList]) {
            foreach ($v in $x) { $stack.Push($v) }
        }
    }
    return $added
}

function Get-ExportDate {
    param([string] $Name)
    $m = [regex]::Match($Name, '(\d{2})[_-](\d{2})[_-](\d{4})')
    if ($m.Success) { return "$($m.Groups[3].Value)-$($m.Groups[2].Value)-$($m.Groups[1].Value)" }
    return $null
}

function Get-CuName {
    param([string] $Path)
    # Only the first part of the file is needed for these two keys.
    $head = ''
    $reader = New-Object System.IO.StreamReader($Path, [System.Text.Encoding]::UTF8)
    try { $buf = New-Object char[] 4096; $n = $reader.Read($buf, 0, 4096); $head = -join $buf[0..([math]::Max($n - 1, 0))] }
    finally { $reader.Dispose() }
    $cu = [regex]::Match($head, '"cu_name"\s*:\s*"([^"]*)"')
    $pr = [regex]::Match($head, '"project_name"\s*:\s*"([^"]*)"')
    return [pscustomobject]@{
        cu_name      = $(if ($cu.Success) { $cu.Groups[1].Value } else { $null })
        project_name = $(if ($pr.Success) { $pr.Groups[1].Value } else { $null })
    }
}

function Test-Unresolved {
    param($Entry)
    $nameProp = $Entry.PSObject.Properties['group_name']
    $name = if ($null -eq $nameProp -or $null -eq $nameProp.Value) { '' } else { [string]$nameProp.Value }
    if ([string]::IsNullOrEmpty($name)) { return $true }
    $matchProp = $Entry.PSObject.Properties['match']
    if ($null -eq $matchProp -or $null -eq $matchProp.Value) { return $false }
    foreach ($m in @($matchProp.Value)) { if ([string]$m -eq $name) { return $true } }
    return $false
}

# ----------------------------------------------------------------- console

function Read-DroppedPaths {
    param([string] $Line)
    $out = New-Object System.Collections.ArrayList
    $buffer = New-Object System.Collections.ArrayList
    $flush = {
        if ($buffer.Count -gt 0) { [void]$out.Add(($buffer -join ' ')); $buffer.Clear() }
    }
    foreach ($m in [regex]::Matches($Line, '"([^"]+)"|(\S+)')) {
        if ($m.Groups[1].Success) {
            & $flush
            [void]$out.Add($m.Groups[1].Value)
        } else {
            $tok = $m.Groups[2].Value
            if ($tok -match '^(?:[A-Za-z]:[\\/]|\\\\)' -or $buffer.Count -eq 0) { & $flush }
            [void]$buffer.Add($tok)
        }
    }
    & $flush
    $junk = [char]0xFEFF, [char]0x200B, '"', "'", ' '
    return @($out | ForEach-Object { $_.Trim($junk) } | Where-Object { $_ })
}

function Request-Files {
    Write-Host ''
    Write-Host $RULE
    Write-Host '  NAME CLASSIFICATION GROUPS'
    Write-Host $RULE
    Write-Host ''
    Write-Host '  DRAG YOUR FILES INTO THIS WINDOW, then press ENTER.'
    Write-Host ''
    Write-Host '    - Drag the project classification (the config .zip or'
    Write-Host '      SystemClassificationGroupDefinitions.json) and ALL of the'
    Write-Host "      project's CU / zone row config .json files."
    Write-Host '    - You can drop them all at once, or a few at a time.'
    Write-Host '    - When the list is complete, press ENTER on an empty line.'
    Write-Host ''

    $collected = New-Object System.Collections.ArrayList
    while ($true) {
        Write-Host '  drop files here > ' -NoNewline
        $line = [Console]::In.ReadLine()
        if ($null -eq $line) { break }
        $line = $line.Trim()
        if (-not $line) {
            if ($collected.Count -gt 0) { break }
            Write-Host '     Nothing dropped yet - drag the files into this window first.'
            continue
        }
        $found = Read-DroppedPaths -Line $line
        $added = @($found | Where-Object { $collected -notcontains $_ })
        foreach ($a in $added) { [void]$collected.Add($a) }
        Write-Host "     + $($added.Count) file(s), $($collected.Count) in total.  Press ENTER when done."
        foreach ($a in $added) {
            if (-not (Test-Path -LiteralPath $a)) { Write-Host "     !! not found: $a" }
        }
    }
    return @($collected)
}

function Confirm-Files {
    param([string[]] $Paths)
    Write-Host ''
    Write-Host $RULE
    Write-Host '  NAME CLASSIFICATION GROUPS'
    Write-Host $RULE
    Write-Host ''
    Write-Host '  Files you dropped:'
    Write-Host ''
    $missing = 0
    for ($i = 0; $i -lt $Paths.Count; $i++) {
        $p = $Paths[$i]
        if (Test-Path -LiteralPath $p) {
            Write-Host ('    {0,2}. {1}' -f ($i + 1), [System.IO.Path]::GetFileName($p))
        } else {
            $missing++
            Write-Host ('    {0,2}. [MISSING] {1}' -f ($i + 1), $p)
        }
    }
    Write-Host ''
    Write-Host "  $($Paths.Count) file(s): 1 classification + the CU / zone row configs."
    Write-Host '  Remember: EVERY zone''s row config, or some groups stay unnamed.'
    if ($missing -gt 0) {
        Write-Host "  !! $missing of them could not be found - check the list above."
    }
    Write-Host ''
    Write-Host $THIN
    Write-Host ''
    Write-Host '  Press ENTER to start, or type N then ENTER to cancel: ' -NoNewline
    $answer = [Console]::In.ReadLine()
    if ($null -eq $answer) { return $true }
    return ($answer.Trim().ToLowerInvariant() -ne 'n')
}

# ----------------------------------------------------------------- output path

function Get-DownloadsDir {
    param([string] $Fallback)
    foreach ($c in @(
        (Join-Path $env:USERPROFILE 'Downloads'),
        (Join-Path $env:USERPROFILE 'OneDrive\Downloads'),
        (Join-Path $env:USERPROFILE 'OneDrive - Buildots\Downloads'))) {
        if (Test-Path -LiteralPath $c -PathType Container) { return $c }
    }
    if ($Fallback) { return $Fallback }
    $t = Join-Path $env:USERPROFILE 'Downloads'
    New-Item -ItemType Directory -Force -Path $t | Out-Null
    return $t
}

function Get-SafeName {
    param([string] $Text)
    $s = [regex]::Replace($Text, '[^A-Za-z0-9._-]+', '-').Trim('-')
    if ($s.Length -gt 60) { $s = $s.Substring(0, 60) }
    return $s
}

function Get-UniquePath {
    param([string] $Path)
    if (-not (Test-Path -LiteralPath $Path)) { return $Path }
    $dir = [System.IO.Path]::GetDirectoryName($Path)
    $stem = [System.IO.Path]::GetFileNameWithoutExtension($Path)
    $ext = [System.IO.Path]::GetExtension($Path)
    $n = 2
    while ($true) {
        $candidate = Join-Path $dir "${stem}_$n$ext"
        if (-not (Test-Path -LiteralPath $candidate)) { return $candidate }
        $n++
    }
}

function Write-Result {
    param($Classification, [string] $OutPath, [string] $SourceZip)

    $sb = New-Object System.Text.StringBuilder
    ConvertTo-JsonText -Value $Classification -Sb $sb -Level 0
    $text = $sb.ToString()

    $dir = [System.IO.Path]::GetDirectoryName($OutPath)
    if ($dir -and -not (Test-Path -LiteralPath $dir)) {
        New-Item -ItemType Directory -Force -Path $dir | Out-Null
    }

    $utf8 = New-Object System.Text.UTF8Encoding($false)
    if ([System.IO.Path]::GetExtension($OutPath).ToLowerInvariant() -ne '.zip') {
        [System.IO.File]::WriteAllText($OutPath, $text, $utf8)
        return
    }

    Add-Type -AssemblyName System.IO.Compression
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    if (Test-Path -LiteralPath $OutPath) { Remove-Item -LiteralPath $OutPath -Force }

    $zipOut = [System.IO.Compression.ZipFile]::Open($OutPath, [System.IO.Compression.ZipArchiveMode]::Create)
    try {
        $wrote = $false
        if ($SourceZip -and (Test-Path -LiteralPath $SourceZip)) {
            $zipIn = [System.IO.Compression.ZipFile]::OpenRead($SourceZip)
            try {
                foreach ($entry in $zipIn.Entries) {
                    $isClassification = ([System.IO.Path]::GetFileName($entry.FullName) -eq $CLASSIFICATION_BASENAME)
                    $newEntry = $zipOut.CreateEntry($entry.FullName)
                    $outStream = $newEntry.Open()
                    try {
                        if ($isClassification -and -not $wrote) {
                            $bytes = $utf8.GetBytes($text)
                            $outStream.Write($bytes, 0, $bytes.Length)
                            $wrote = $true
                        } else {
                            $inStream = $entry.Open()
                            try { $inStream.CopyTo($outStream) } finally { $inStream.Dispose() }
                        }
                    } finally { $outStream.Dispose() }
                }
            } finally { $zipIn.Dispose() }
        }
        if (-not $wrote) {
            $newEntry = $zipOut.CreateEntry($CLASSIFICATION_BASENAME)
            $outStream = $newEntry.Open()
            try {
                $bytes = $utf8.GetBytes($text)
                $outStream.Write($bytes, 0, $bytes.Length)
            } finally { $outStream.Dispose() }
        }
    } finally { $zipOut.Dispose() }
}

# ----------------------------------------------------------------- main

function Invoke-Main {
    $paths = @()
    if ($InputPaths) { $paths = @($InputPaths | Where-Object { $_ }) }
    if ($paths.Count -eq 0 -and $PromptForFiles) { $paths = Request-Files }
    if ($paths.Count -eq 0) {
        Write-Host ''
        Write-Host '  No input files given.'
        Write-Host ''
        return 1
    }
    if ($ConfirmFirst -and -not (Confirm-Files -Paths $paths)) {
        Write-Host ''
        Write-Host '  Cancelled. Nothing was changed.'
        Write-Host ''
        return 1
    }

    $workDir = Join-Path $env:TEMP ("classgroups_" + [System.IO.Path]::GetRandomFileName())
    New-Item -ItemType Directory -Force -Path $workDir | Out-Null
    try {
        $classification = $null
        $classificationPath = $null
        $sourceZip = $null
        $rowFiles = New-Object System.Collections.ArrayList

        for ($i = 0; $i -lt $paths.Count; $i++) {
            $raw = $paths[$i]
            if (-not (Test-Path -LiteralPath $raw)) { throw "Input not found: $raw" }
            $isZip = ([System.IO.Path]::GetExtension($raw).ToLowerInvariant() -eq '.zip')
            foreach ($jf in (Expand-InputPath -Path $raw -WorkDir $workDir -Tag "in$i")) {
                if ($null -eq $classification) {
                    $candidate = $null
                    try { $candidate = Read-JsonFile -Path $jf } catch { $candidate = $null }
                    if ($null -ne $candidate -and (Test-Classification $candidate)) {
                        $classification = $candidate
                        $classificationPath = $jf
                        if ($isZip) { $sourceZip = $raw }
                        continue
                    }
                }
                [void]$rowFiles.Add($jf)
            }
        }

        if ($null -eq $classification) {
            throw 'No classification file found (needs group_definitions.property_values).'
        }
        if ($rowFiles.Count -eq 0) {
            throw 'No row config file found (needs document_id/filename pairs).'
        }

        $docMap = New-Object 'System.Collections.Generic.Dictionary[string,string]'
        $candidates = New-Object 'System.Collections.Generic.Dictionary[string,System.Collections.Generic.HashSet[string]]'
        $conflicts = New-Object System.Collections.ArrayList
        $perFile = New-Object System.Collections.ArrayList

        foreach ($jf in $rowFiles) {
            $added = 0
            try { $added = Add-DocMapFromFile -Path $jf -Map $docMap -Candidates $candidates -Conflicts $conflicts }
            catch { Write-Host "  WARNING: could not read $jf : $_"; continue }
            $meta = Get-CuName -Path $jf
            [void]$perFile.Add([pscustomobject]@{
                name         = [System.IO.Path]::GetFileName($jf)
                document_ids = $added
                cu_name      = $meta.cu_name
                project_name = $meta.project_name
                export_date  = (Get-ExportDate ([System.IO.Path]::GetFileName($jf)))
            })
        }

        $entries = @($classification.group_definitions.property_values)
        $unresolvedBefore = @($entries | Where-Object { Test-Unresolved $_ }).Count

        $renamed = 0
        $matched = 0
        $overwritten = New-Object System.Collections.ArrayList
        $keptAmbiguous = New-Object System.Collections.ArrayList
        $keptExisting = New-Object System.Collections.ArrayList

        foreach ($e in $entries) {
            $matchProp = $e.PSObject.Properties['match']
            if ($null -eq $matchProp -or $null -eq $matchProp.Value) { continue }
            foreach ($m in @($matchProp.Value)) {
                $key = [string]$m
                if (-not $docMap.ContainsKey($key)) { continue }
                $matched++
                $nameProp = $e.PSObject.Properties['group_name']
                $old = if ($null -eq $nameProp -or $null -eq $nameProp.Value) { $null } else { [string]$nameProp.Value }
                $new = $docMap[$key]
                if ($old -eq $new) { break }
                # Ambiguous IDs keep the name already in the file (see the Python
                # engine for why): several CUs can claim one document ID.
                if ($candidates[$key].Count -gt 1 -and $null -ne $old -and $candidates[$key].Contains($old)) {
                    $others = @($candidates[$key] | Where-Object { $_ -ne $old } | Sort-Object)
                    [void]$keptAmbiguous.Add([pscustomobject]@{
                        document_id = $key; kept = $old; other_candidates = $others })
                    break
                }
                if (-not (Test-Unresolved $e)) {
                    # By default only blanks are filled in: a group that already
                    # carries a real filename is left exactly as it is.
                    if (-not $RenameExisting) {
                        [void]$keptExisting.Add([pscustomobject]@{
                            document_id = $key; kept = $old; row_configs_say = $new })
                        break
                    }
                    [void]$overwritten.Add([pscustomobject]@{ document_id = $key; was = $old; now = $new })
                }
                if ($null -eq $nameProp) {
                    Add-Member -InputObject $e -NotePropertyName 'group_name' -NotePropertyValue $new
                } else {
                    $nameProp.Value = $new
                }
                $renamed++
                break
            }
        }

        $unresolvedAfter = @($entries | Where-Object { Test-Unresolved $_ })

        $projects = @($perFile | Where-Object { $_.project_name } | ForEach-Object { $_.project_name })
        $project = if ($projects.Count -gt 0) { $projects[0] } else { $null }

        # A classification that is already fully named needs no new file. Writing
        # one anyway invites someone to upload a pointless copy.
        $nothingToDo = ($renamed -eq 0 -and $unresolvedAfter.Count -eq 0)

        $outPath = $null
        if (-not $DryRun -and -not ($nothingToDo -and -not $WriteAnyway)) {
            if ($Output) {
                $outPath = $Output
            } else {
                $nearInput = [System.IO.Path]::GetDirectoryName((Resolve-Path -LiteralPath $paths[0]).Path)
                $stamp = (Get-Date).ToString('yyyy-MM-dd_HHmm')
                $middle = if ($project) { '_' + (Get-SafeName $project) } else { '' }
                $outPath = Join-Path (Get-DownloadsDir $nearInput) "NAMED$middle`_$stamp.zip"
            }
            if (-not $OverwriteOutput) { $outPath = Get-UniquePath $outPath }
            Write-Result -Classification $classification -OutPath $outPath -SourceZip $sourceZip
            if ($PathFile) { [System.IO.File]::WriteAllText($PathFile, $outPath, (New-Object System.Text.UTF8Encoding($false))) }
        }

        Show-Report -PerFile $perFile -DocMapCount $docMap.Count -Entries $entries `
            -Renamed $renamed -UnresolvedAfter $unresolvedAfter -Overwritten $overwritten `
            -KeptAmbiguous $keptAmbiguous -Conflicts $conflicts -OutPath $outPath `
            -NothingToDo:$nothingToDo -KeptExisting $keptExisting -RenamedExisting:$RenameExisting

        if ($unresolvedAfter.Count -gt 0 -and -not $AllowIncomplete) { return 2 }
        return 0
    } finally {
        Remove-Item -LiteralPath $workDir -Recurse -Force -ErrorAction SilentlyContinue
    }
}

function Show-Report {
    param($PerFile, [int] $DocMapCount, $Entries, [int] $Renamed,
          $UnresolvedAfter, $Overwritten, $KeptAmbiguous, $Conflicts, [string] $OutPath,
          [switch] $NothingToDo, $KeptExisting, [switch] $RenamedExisting)

    $cus = @($PerFile | Where-Object { $_.cu_name } | ForEach-Object { $_.cu_name } | Sort-Object -Unique)
    $dates = @($PerFile | Where-Object { $_.export_date } | ForEach-Object { $_.export_date } | Sort-Object -Unique)
    $unresolved = $UnresolvedAfter.Count

    Write-Host ''
    Write-Host $RULE
    Write-Host '  NAME CLASSIFICATION GROUPS'
    Write-Host $RULE
    Write-Host ''
    Write-Host ('  Classification : {0:N0} groups' -f $Entries.Count)
    Write-Host ('  Row configs    : {0} file(s), {1:N0} document IDs' -f $PerFile.Count, $DocMapCount)
    if ($cus.Count) { Write-Host "  CUs covered    : $($cus -join ', ')" }
    if ($dates.Count) { Write-Host "  Export date(s) : $($dates -join ', ')" }
    Write-Host ''
    Write-Host $THIN
    if ($unresolved -gt 0) {
        Write-Host ('  RESULT:  INCOMPLETE - {0:N0} groups still have no name' -f $unresolved)
    } elseif ($NothingToDo) {
        Write-Host '  RESULT:  NOTHING TO DO - every group already has the right name'
    } else {
        Write-Host '  RESULT:  COMPLETE - every group that could be named, was'
    }
    Write-Host $THIN
    Write-Host ''
    Write-Host ('   {0,6:N0}  groups renamed' -f $Renamed)
    Write-Host ('   {0,6:N0}  groups still showing a raw document ID' -f $unresolved)
    if ($Overwritten.Count) { Write-Host ('   {0,6:N0}  existing names replaced      (listed below)' -f $Overwritten.Count) }
    if ($KeptAmbiguous.Count) { Write-Host ('   {0,6:N0}  ambiguous IDs left untouched (listed below)' -f $KeptAmbiguous.Count) }
    if ($KeptExisting.Count) { Write-Host ('   {0,6:N0}  groups that already had a name, left alone' -f $KeptExisting.Count) }
    Write-Host ''
    if (-not $RenamedExisting) {
        Write-Host '  Only groups with no name were touched. Names already in the file'
        Write-Host '  were never changed. (-RenameExisting overrides this.)'
        Write-Host ''
    }

    if ($unresolved -gt 0) {
        $ids = @($UnresolvedAfter | Select-Object -First 6 | ForEach-Object { [string]@($_.match)[0] })
        Write-Host '  !!  WHAT TO DO'
        Write-Host ''
        Write-Host '      These groups are unnamed because no row config you gave me knows'
        Write-Host '      those models. A project has ONE row config per CU/zone, and each'
        Write-Host '      one only knows its own - so you need them all.'
        Write-Host ''
        Write-Host "      You gave me $($PerFile.Count) file(s)$(if ($cus.Count) { ': ' + ($cus -join ', ') })."
        Write-Host '      Send the rest, from the same export, and run this again.'
        Write-Host ''
        Write-Host "      Unnamed document IDs (first few): $($ids -join ', ')"
        Write-Host ''
    }

    if ($dates.Count -gt 1) {
        Write-Host "  !!  The row configs come from $($dates.Count) different exports: $($dates -join ', ')."
        Write-Host '      A day or two apart is one batch and fine. Months apart means the'
        Write-Host '      older file holds stale names that can overwrite correct ones -'
        Write-Host '      check the replaced names below.'
        Write-Host ''
    }

    if ($Overwritten.Count) {
        Write-Host '  REPLACED NAMES - these already had a real filename, worth a glance:'
        Write-Host ''
        foreach ($o in @($Overwritten | Select-Object -First 10)) {
            Write-Host "      $($o.document_id)"
            Write-Host "        was : $($o.was)"
            Write-Host "        now : $($o.now)"
        }
        Write-Host ''
    }

    if ($KeptAmbiguous.Count) {
        Write-Host '  AMBIGUOUS - row configs disagree on these IDs, so the name already'
        Write-Host '  in the file was kept. Nothing changed; no action needed:'
        Write-Host ''
        foreach ($k in @($KeptAmbiguous | Select-Object -First 10)) {
            Write-Host "      $($k.document_id)"
            Write-Host "        kept  : $($k.kept)"
            foreach ($other in @($k.other_candidates | Select-Object -First 3)) {
                Write-Host "        other : $other"
            }
        }
        Write-Host ''
    }

    if (-not $OutPath -and $NothingToDo) {
        Write-Host '  No file written - the classification is already correct as it is.'
    } elseif (-not $OutPath) {
        Write-Host '  DRY RUN - nothing was written.'
    } else {
        Write-Host '  SAVED TO:'
        Write-Host "      $OutPath"
    }
    Write-Host ''
    Write-Host $RULE
}

try {
    exit (Invoke-Main)
} catch {
    Write-Host ''
    Write-Host "  ERROR: $($_.Exception.Message)"
    Write-Host ''
    exit 3
}

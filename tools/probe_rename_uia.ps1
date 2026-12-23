# Наблюдатель окон процесса КОМПАС через UI Automation (M01, проба). Параметры: -Pids "1,2" -Scenario skip|replace -NewFile путь -Seconds 40
param([string]$Pids, [string]$Scenario = "replace", [string]$NewFile = "", [int]$Seconds = 40, [switch]$IncludeExisting, [string]$MustContain = "", [switch]$ForAll)
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
$ErrorActionPreference = "Continue"
$pidset = $Pids.Split(",") | ForEach-Object { [int]$_ }
$root = [System.Windows.Automation.AutomationElement]::RootElement
$walker = [System.Windows.Automation.TreeWalker]::RawViewWalker
function Log($t) { Write-Output ("{0} {1}" -f (Get-Date -Format "HH:mm:ss"), $t) }
function Tops {
    $all = $root.FindAll([System.Windows.Automation.TreeScope]::Children, [System.Windows.Automation.Condition]::TrueCondition)
    foreach ($w in $all) { if ($pidset -contains $w.Current.ProcessId) { $w } }
}
function Dump($el, $depth, $max) {
    if ($depth -gt $max) { return }
    $c = $el.Current
    $pats = ($el.GetSupportedPatterns() | ForEach-Object { $_.ProgrammaticName -replace "Identifiers.Pattern", "" }) -join ","
    Log (("  " * $depth) + "[{0}] имя='{1}' класс='{2}' id='{3}' шаблоны={4} доступен={5}" -f $c.ControlType.ProgrammaticName, $c.Name, $c.ClassName, $c.AutomationId, $pats, $c.IsEnabled)
    $child = $walker.GetFirstChild($el)
    while ($child -ne $null) { Dump $child ($depth + 1) $max; $child = $walker.GetNextSibling($child) }
}
function FindAll($el, $type) {
    $cond = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, $type)
    $el.FindAll([System.Windows.Automation.TreeScope]::Descendants, $cond)
}
function ClickButton($win, $pattern) {
    foreach ($b in (FindAll $win ([System.Windows.Automation.ControlType]::Button))) {
        if ($b.Current.Name -match $pattern -and $b.Current.IsEnabled) {
            Log ("Invoke кнопки '{0}'" -f $b.Current.Name)
            try { $b.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke(); return $true } catch { Log "Invoke не вышел: $_" }
        }
    }
    return $false
}
$base = @{}
if (-not $IncludeExisting) { foreach ($w in (Tops)) { $base[($w.GetRuntimeId() -join ".")] = 1 } }
Log "наблюдатель: процессы $Pids, сценарий $Scenario, исходных окон $($base.Count)"
$seen = @{}
$script:acted = $false
$end = (Get-Date).AddSeconds($Seconds)
while ((Get-Date) -lt $end) {
    foreach ($w in (Tops)) {
        $id = $w.GetRuntimeId() -join "."
        if ($base.ContainsKey($id)) { continue }
        if ($seen.ContainsKey($id)) { continue }
        $seen[$id] = $w
        Log ("НОВОЕ ОКНО имя='{0}' класс='{1}'" -f $w.Current.Name, $w.Current.ClassName)
        Dump $w 0 7
        if ($MustContain -ne "" -and -not $script:acted) {
            $names = @(); $all = $w.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition)
            foreach ($x in $all) { $names += $x.Current.Name }
            if (($names -join "|") -notmatch [regex]::Escape($MustContain)) { Log "в окне нет '$MustContain': не трогаю"; continue }
        }
        if ($ForAll -and -not $script:acted) {
            foreach ($cb in (FindAll $w ([System.Windows.Automation.ControlType]::CheckBox))) {
                if ($cb.Current.Name -match "Для всех") {
                    try { $tp = $cb.GetCurrentPattern([System.Windows.Automation.TogglePattern]::Pattern); if ($tp.Current.ToggleState -ne "On") { $tp.Toggle(); Log "включил 'Для всех'" } } catch { Log "Toggle не вышел: $_" }
                }
            }
        }
        $script:acted = $true
        if ($Scenario -eq "skip") {
            if (-not (ClickButton $w "Пропустить|Skip|Отмена|Cancel|Нет|No")) { Log "кнопки пропуска нет" }
        } else {
            $edits = FindAll $w ([System.Windows.Automation.ControlType]::Edit)
            $opened = $false
            if ($NewFile -ne "") {
                foreach ($e in $edits) {
                    try {
                        $vp = $e.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern)
                        if (-not $e.Current.IsPassword -and -not $vp.Current.IsReadOnly) {
                            Log ("вписываю путь в поле '{0}'" -f $e.Current.Name)
                            $vp.SetValue($NewFile)
                            if (ClickButton $w "^Открыть|Open|OK|ОК") { $opened = $true; break }
                        }
                    } catch { }
                }
            }
            if (-not $opened) { if (-not (ClickButton $w "Заменить|Replace")) { Log "нужной кнопки нет" } }
        }
        Start-Sleep -Milliseconds 400
    }
    Start-Sleep -Milliseconds 300
}
foreach ($k in $seen.Keys) {
    try {
        $w = $seen[$k]
        $wp = $w.GetCurrentPattern([System.Windows.Automation.WindowPattern]::Pattern)
        Log ("закрываю оставшееся окно '{0}'" -f $w.Current.Name)
        $wp.Close()
    } catch { }
}
Log "наблюдатель закончил"

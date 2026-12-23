# Окно КОМПАС «Не прочитан файл компонента» (класс ReadErrorDlg) через UI Automation (M01, проба).
# Окно лежит ВНУТРИ главного окна КОМПАС (оно уже есть до открытия), поэтому ищем потомка по классу, а не новое окно.
# -Action skip|cancel|replace  -NewFile путь  -Seconds N  -MustContain текст (путь пробы, иначе окно не трогаем)  -ForAll
param([string]$Pids, [string]$Action = "replace", [string]$NewFile = "", [int]$Seconds = 60,
      [string]$MustContain = "mkga-probe-", [switch]$ForAll)
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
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
function Descendants($el, $type) {
    $cond = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, $type)
    $el.FindAll([System.Windows.Automation.TreeScope]::Descendants, $cond)
}
function FindDialog {
    $cond = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ClassNameProperty, "ReadErrorDlg")
    foreach ($w in (Tops)) {
        $d = $w.FindFirst([System.Windows.Automation.TreeScope]::Descendants, $cond)
        if ($d -ne $null) { return @{ win = $w; dlg = $d } }
    }
    return $null
}
function ById($scope, $id) {
    $c = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::AutomationIdProperty, $id)
    return $scope.FindFirst([System.Windows.Automation.TreeScope]::Descendants, $c)
}
function InvokeById($scope, $id) {
    $b = ById $scope $id
    if ($b -eq $null) { Log "элемента $id нет"; return $false }
    Log "Invoke $id"
    try { $b.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke(); return $true } catch { Log "Invoke не вышел: $_"; return $false }
}
function Click($scope, $pattern) {
    foreach ($b in (Descendants $scope ([System.Windows.Automation.ControlType]::Button))) {
        if ($b.Current.Name -match $pattern -and $b.Current.IsEnabled) {
            Log ("Invoke кнопки '{0}'" -f $b.Current.Name)
            try { $b.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke(); return $true } catch { Log "Invoke не вышел: $_" }
        }
    }
    return $false
}
$end = (Get-Date).AddSeconds($Seconds)
$handled = $false
Log "наблюдатель: процессы $Pids, действие $Action, до $Seconds с"
while ((Get-Date) -lt $end -and -not $handled) {
    $f = FindDialog
    if ($f -ne $null) {
        Log "НАЙДЕН ReadErrorDlg в окне '$($f.win.Current.Name)'"
        $end = (Get-Date).AddSeconds(90)
        $all = ""
        if ($MustContain -ne "") { $texts = @(); foreach ($x in $f.dlg.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition)) { $texts += $x.Current.Name }
        $rich = $f.dlg.FindFirst([System.Windows.Automation.TreeScope]::Descendants, (New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Document)))
        if ($rich -ne $null) { try { $texts += $rich.GetCurrentPattern([System.Windows.Automation.TextPattern]::Pattern).DocumentRange.GetText(-1) } catch { } }
        $all = $texts -join "|"; Log "тексты окна: $all" }
        if ($MustContain -ne "" -and $all -notmatch [regex]::Escape($MustContain)) { Log "в окне нет '$MustContain': не трогаю"; break }
        if ($ForAll) {
            $cb = ById $f.win "|CheckBox"
            if ($cb -ne $null) { try { $tp = $cb.GetCurrentPattern([System.Windows.Automation.TogglePattern]::Pattern); if ($tp.Current.ToggleState -ne "On") { $tp.Toggle(); Log "включил 'Для всех'" } } catch { Log "Toggle не вышел: $_" } }
        }
        $handled = $true
        $scope = $walker.GetParent($f.dlg)
        if ($scope -eq $null) { $scope = $f.win }
        Log ("кнопки ищу в родителе ReadErrorDlg: класс='{0}'" -f $scope.Current.ClassName)
        if ($Action -eq "skip") { [void](InvokeById $f.win "|BtnNo") }
        elseif ($Action -eq "cancel") { [void](InvokeById $f.win "|BtnCancel") }
        else {
            $before = @{}; foreach ($w in (Tops)) { $before[($w.GetRuntimeId() -join ".")] = 1 }
            if (-not (InvokeById $f.win "|BtnYes")) { Log "кнопки 'Заменить' нет"; break }
            $until = (Get-Date).AddSeconds(15); $chooser = $false
            Log "жду окно выбора файла до 15 с"
            while ((Get-Date) -lt $until -and -not $chooser) {
                Start-Sleep -Milliseconds 300
                foreach ($w in (Tops)) {
                    $id = $w.GetRuntimeId() -join "."
                    if ($before.ContainsKey($id)) { continue }
                    if ($w.Current.ClassName -eq "SysShadow") { continue }
                    Log ("НОВОЕ ОКНО имя='{0}' класс='{1}'" -f $w.Current.Name, $w.Current.ClassName)
                    Dump $w 0 4
                    foreach ($e in (Descendants $w ([System.Windows.Automation.ControlType]::Edit))) {
                        try {
                            $vp = $e.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern)
                            if (-not $vp.Current.IsReadOnly -and $NewFile -ne "") {
                                Log ("вписываю путь в поле '{0}'" -f $e.Current.Name)
                                $vp.SetValue($NewFile)
                                if (Click $w "^Открыть|^Open|^OK|^ОК") { $chooser = $true; break }
                            }
                        } catch { }
                    }
                    if (-not $chooser) { Log "в новом окне не нашёл поле имени или кнопку; закрываю окно (WindowPattern.Close)"; try { $w.GetCurrentPattern([System.Windows.Automation.WindowPattern]::Pattern).Close() } catch { } ; $chooser = $true }
                    break
                }
            }
        }
    } else { Start-Sleep -Milliseconds 300 }
}
if (-not $handled) { Log "окно ReadErrorDlg не появилось" }
else { foreach ($w in (Tops)) { Log ("верхнее окно после: имя='{0}' класс='{1}'" -f $w.Current.Name, $w.Current.ClassName) } }
Log "наблюдатель закончил"

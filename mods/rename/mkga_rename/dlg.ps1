# Наблюдатель окна КОМПАС «Не прочитан файл компонента» (класс ReadErrorDlg, M01). Окно лежит ВНУТРИ главного окна КОМПАС.
# Включает «Для всех», нажимает «Заменить...», вписывает путь в окне выбора файла и нажимает «Открыть».
# Печатает строки «ЛОГ ...», в конце «ГОТОВО» или «ОШИБКА <причина>» (код выхода 0 или 2). При ошибке нажимает «Отменить».
# Настоящих щелчков мышью и нажатий клавиш нет: только UI Automation (Invoke, Toggle, SetValue).
param([Parameter(Mandatory = $true)][string]$NewFile, [int]$Seconds = 90)
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
$UIA = [System.Windows.Automation.AutomationElement]
$Scope = [System.Windows.Automation.TreeScope]
$pidset = @(Get-Process -Name "KOMPAS*" -ErrorAction SilentlyContinue | ForEach-Object { $_.Id })
$root = $UIA::RootElement
function Log($t) { Write-Output ("ЛОГ " + $t) }
function Fail($t) { Write-Output ("ОШИБКА " + $t); exit 2 }
function Tops {
    foreach ($w in $root.FindAll($Scope::Children, [System.Windows.Automation.Condition]::TrueCondition)) {
        if ($pidset -contains $w.Current.ProcessId) { $w }
    }
}
function ById($scope, $id) {
    $scope.FindFirst($Scope::Descendants, (New-Object System.Windows.Automation.PropertyCondition($UIA::AutomationIdProperty, $id)))
}
function InvokeEl($b) { $b.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke() }
function Describe($e) {
    $c = $e.Current
    $pats = ($e.GetSupportedPatterns() | ForEach-Object { $_.ProgrammaticName -replace "Identifiers.Pattern", "" }) -join ","
    "[{0}] имя='{1}' id='{2}' класс='{3}' доступен={4} видим={5} шаблоны={6}" -f $c.ControlType.ProgrammaticName, $c.Name, $c.AutomationId, $c.ClassName, $c.IsEnabled, (-not $c.IsOffscreen), $pats
}
# Нажать кнопку без мыши и клавиш: Invoke, затем LegacyIAccessible.DoDefaultAction, затем SelectionItem/Toggle, затем фокус + Invoke.
function PressButton($b) {
    Log ("кнопка: " + (Describe $b))
    $steps = @(
        @{ n = "Invoke"; f = { InvokeEl $b } },
        @{ n = "LegacyIAccessible.DoDefaultAction"; f = { $b.GetCurrentPattern([System.Windows.Automation.LegacyIAccessiblePattern]::Pattern).DoDefaultAction() } },
        @{ n = "SetFocus+Invoke"; f = { $b.SetFocus(); Start-Sleep -Milliseconds 200; InvokeEl $b } }
    )
    foreach ($st in $steps) {
        try { & $st.f; Log ("способ «" + $st.n + "»: вызов прошёл"); return $true } catch { Log ("способ «" + $st.n + "»: не вышло: " + $_.Exception.Message) }
    }
    return $false
}
function FindDialog {
    $cond = New-Object System.Windows.Automation.PropertyCondition($UIA::ClassNameProperty, "ReadErrorDlg")
    foreach ($w in (Tops)) {
        $d = $w.FindFirst($Scope::Descendants, $cond)
        if ($d -ne $null) { return @{ win = $w; dlg = $d } }
    }
    return $null
}
if ($pidset.Count -eq 0) { Fail "КОМПАС не запущен" }
$end = (Get-Date).AddSeconds($Seconds)
$found = $null
while ((Get-Date) -lt $end -and $found -eq $null) { $found = FindDialog; if ($found -eq $null) { Start-Sleep -Milliseconds 300 } }
if ($found -eq $null) { Fail "окно «Не прочитан файл компонента» не появилось" }
$win = $found.win
Log "окно найдено"
try {
    foreach ($e in $found.dlg.FindAll($Scope::Descendants, (New-Object System.Windows.Automation.PropertyCondition($UIA::ControlTypeProperty, [System.Windows.Automation.ControlType]::Button)))) { Log ("в окне " + (Describe $e)) }
    foreach ($e in $win.FindAll($Scope::Descendants, (New-Object System.Windows.Automation.PropertyCondition($UIA::ControlTypeProperty, [System.Windows.Automation.ControlType]::Button)))) { Log ("в главном окне " + (Describe $e)) }
} catch { Log ("список кнопок не получен: " + $_.Exception.Message) }
try {
    $cb = ById $win "|CheckBox"
    if ($cb -ne $null) {
        $tp = $cb.GetCurrentPattern([System.Windows.Automation.TogglePattern]::Pattern)
        if ($tp.Current.ToggleState -ne "On") { $tp.Toggle() }
        Log "включено «Для всех»"
    }
    $before = @{}; foreach ($w in (Tops)) { $before[($w.GetRuntimeId() -join ".")] = 1 }
    $yes = ById $win "|BtnYes"
    if ($yes -eq $null) { Fail "в окне нет кнопки «Заменить...»" }
    if (-not (PressButton $yes)) { throw "кнопку «Заменить...» не удалось нажать ни одним способом" }
    Start-Sleep -Milliseconds 700
    $still = FindDialog
    Log ("после нажатия окно замены " + $(if ($still -eq $null) { "закрылось" } else { "ещё на месте" }))
    Log ("верхние окна после нажатия: " + ((Tops | ForEach-Object { "'" + $_.Current.Name + "'/" + $_.Current.ClassName }) -join "; "))
    $until = (Get-Date).AddSeconds(25); $done = $false
    while ((Get-Date) -lt $until -and -not $done) {
        Start-Sleep -Milliseconds 300
        foreach ($w in (Tops)) {
            $id = $w.GetRuntimeId() -join "."
            if ($before.ContainsKey($id)) { continue }
            if ($w.Current.ClassName -match "^(SysShadow|tooltips_class32)$") { $before[$id] = 1; continue }
            Log ("новое окно: '" + $w.Current.Name + "' класс=" + $w.Current.ClassName)
            $edits = $w.FindAll($Scope::Descendants, (New-Object System.Windows.Automation.PropertyCondition($UIA::ControlTypeProperty, [System.Windows.Automation.ControlType]::Edit)))
            foreach ($e in $edits) {
                try {
                    $vp = $e.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern)
                    if ($vp.Current.IsReadOnly) { continue }
                    $vp.SetValue($NewFile)
                    $btns = $w.FindAll($Scope::Descendants, (New-Object System.Windows.Automation.PropertyCondition($UIA::ControlTypeProperty, [System.Windows.Automation.ControlType]::Button)))
                    foreach ($b in $btns) {
                        if ($b.Current.Name -match "^Открыть|^Open|^OK|^ОК" -and $b.Current.IsEnabled) { InvokeEl $b; $done = $true; break }
                    }
                } catch { }
                if ($done) { break }
            }
            if (-not $done) { $before[$id] = 1 }
            break
        }
    }
    if (-not $done) {
        foreach ($w in (Tops)) { Log ("итоговое окно: '" + $w.Current.Name + "' класс=" + $w.Current.ClassName + " id=" + ($w.GetRuntimeId() -join ".")) }
        throw "окно выбора файла не появилось или в нём нет поля имени и кнопки «Открыть»"
    }
    Log "файл выбран"
} catch {
    $msg = "$_"
    try { $c = ById $win "|BtnCancel"; if ($c -ne $null) { InvokeEl $c } } catch { }
    Fail $msg
}
Write-Output "ГОТОВО"
exit 0

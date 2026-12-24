# Наблюдатель окна КОМПАС «Не прочитан файл компонента» (класс ReadErrorDlg, M01). Окно лежит ВНУТРИ главного окна КОМПАС.
# Включает «Для всех», нажимает «Заменить...», вписывает путь в окне выбора файла и нажимает «Открыть».
# Печатает строки «ЛОГ ...», в конце «ГОТОВО» или «ОШИБКА <причина>» (код выхода 0 или 2). При ошибке нажимает «Отменить».
# Настоящих щелчков мышью и нажатий клавиш нет: только UI Automation (Invoke, Toggle, SetValue).
param([string]$NewFile = "", [int]$Seconds = 90, [switch]$CleanupOnly)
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
function ButtonByName($scope, $pattern) {
    foreach ($b in $scope.FindAll($Scope::Descendants, (New-Object System.Windows.Automation.PropertyCondition($UIA::ControlTypeProperty, [System.Windows.Automation.ControlType]::Button)))) {
        if ($b.Current.Name -match $pattern -and $b.Current.IsEnabled) { return $b }
    }
    return $null
}
# Окно выбора файла КОМПАС («Выберите файл для открытия»): отдельное окно того же процесса или потомок главного окна.
function FindChooser {
    $cond = New-Object System.Windows.Automation.PropertyCondition($UIA::NameProperty, "Выберите файл для открытия")
    foreach ($w in (Tops)) {
        if ($w.Current.Name -eq "Выберите файл для открытия") { return $w }
        $d = $w.FindFirst($Scope::Descendants, $cond)
        if ($d -ne $null) { return $d }
    }
    $d = $root.FindFirst($Scope::Descendants, $cond)
    if ($d -ne $null -and $pidset -contains $d.Current.ProcessId) { return $d }
    return $null
}
# Закрыть свои окна: выбор файла («Отмена») и окно замены (|BtnCancel). Чужие окна не трогаем.
function CleanUp {
    try { $c = FindChooser; if ($c -ne $null) { $b = ButtonByName $c "^Отмена|^Cancel"; if ($b -ne $null) { InvokeEl $b; Log "окно выбора файла закрыто («Отмена»)"; Start-Sleep -Milliseconds 500 } } } catch { Log ("уборка выбора файла: " + $_.Exception.Message) }
    try { $f = FindDialog; if ($f -ne $null) { $b = ById $f.win "|BtnCancel"; if ($b -ne $null) { InvokeEl $b; Log "окно замены закрыто («Отменить»)"; Start-Sleep -Milliseconds 500 } } } catch { Log ("уборка окна замены: " + $_.Exception.Message) }
    $left = @(); if ((FindChooser) -ne $null) { $left += "выбор файла" }; if ((FindDialog) -ne $null) { $left += "окно замены" }
    if ($left.Count -gt 0) { Log ("ОСТАЛИСЬ окна: " + ($left -join ", ")) } else { Log "своих окон не осталось" }
}
if ($CleanupOnly) { CleanUp; exit 0 }
if ($NewFile -eq "") { Fail "не задан -NewFile" }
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
    if ($yes -eq $null) { throw "в окне нет кнопки «Заменить...»" }
    if (-not (PressButton $yes)) { throw "кнопку «Заменить...» не удалось нажать ни одним способом" }
    Start-Sleep -Milliseconds 700
    $still = FindDialog
    Log ("после нажатия окно замены " + $(if ($still -eq $null) { "закрылось" } else { "ещё на месте" }))
    Log ("верхние окна после нажатия: " + ((Tops | ForEach-Object { "'" + $_.Current.Name + "'/" + $_.Current.ClassName }) -join "; "))
    $until = (Get-Date).AddSeconds(40); $done = $false
    while ((Get-Date) -lt $until -and -not $done) {
        Start-Sleep -Milliseconds 300
        $w = FindChooser
        if ($w -eq $null) { continue }
        Log ("окно выбора файла: '" + $w.Current.Name + "' класс=" + $w.Current.ClassName)
        $edits = $w.FindAll($Scope::Descendants, (New-Object System.Windows.Automation.PropertyCondition($UIA::ControlTypeProperty, [System.Windows.Automation.ControlType]::Edit)))
        foreach ($e in $edits) {
            try {
                $vp = $e.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern)
                if ($vp.Current.IsReadOnly) { continue }
                $vp.SetValue($NewFile)
                Log ("в поле '" + $e.Current.Name + "' записано: " + $vp.Current.Value)
                $open = ButtonByName $w "^Открыть|^Open"
                if ($open -ne $null -and (PressButton $open)) { $done = $true; break }
            } catch { Log ("поле не подошло: " + $_.Exception.Message) }
        }
        if (-not $done) { Start-Sleep -Milliseconds 500 }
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
    CleanUp
    Fail $msg
}
Start-Sleep -Milliseconds 800
if ((FindChooser) -ne $null -or (FindDialog) -ne $null) { CleanUp; Fail "после выбора файла остались окна замены" }
Write-Output "ГОТОВО"
exit 0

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
function ById($host_, $id) {
    $host_.FindFirst($Scope::Descendants, (New-Object System.Windows.Automation.PropertyCondition($UIA::AutomationIdProperty, $id)))
}
Add-Type -Namespace Mkga -Name Win -MemberDefinition @"
[System.Runtime.InteropServices.DllImport("user32.dll")] public static extern bool PostMessage(System.IntPtr h, uint m, System.IntPtr w, System.IntPtr l);
[System.Runtime.InteropServices.DllImport("user32.dll", CharSet = System.Runtime.InteropServices.CharSet.Unicode)] public static extern System.IntPtr SendMessage(System.IntPtr h, uint m, System.IntPtr w, string l);
"@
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
        @{ n = "BM_CLICK (сообщение окну кнопки)"; f = { $h = $b.Current.NativeWindowHandle; if ($h -eq 0) { throw "нет дескриптора окна" }; if (-not [Mkga.Win]::PostMessage([IntPtr]$h, 0x00F5, [IntPtr]::Zero, [IntPtr]::Zero)) { throw "PostMessage не вышло" } } },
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
# В окне выбора файла UI Automation отдаёт все элементы как Pane: ищем по id и имени, тип не смотрим.
function ButtonByName($host_, $pattern, $id = "") {
    foreach ($b in $host_.FindAll($Scope::Descendants, [System.Windows.Automation.Condition]::TrueCondition)) {
        $c = $b.Current
        if (-not $c.IsEnabled) { continue }
        if (($id -ne "" -and $c.AutomationId -eq $id) -or ($c.Name -match $pattern -and $c.ClassName -eq "Button")) { return $b }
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
    try { $c = FindChooser; if ($c -ne $null) { $b = ButtonByName $c "^Отмена|^Cancel" "40003"; if ($b -ne $null) { [void](PressButton $b); Log "окно выбора файла закрыто («Отмена»)"; Start-Sleep -Milliseconds 500 } } } catch { Log ("уборка выбора файла: " + $_.Exception.Message) }
    try { $f = FindDialog; if ($f -ne $null) { $b = ById $f.win "|BtnCancel"; if ($b -ne $null) { [void](PressButton $b); Log "окно замены закрыто («Отменить»)"; Start-Sleep -Milliseconds 500 } } } catch { Log ("уборка окна замены: " + $_.Exception.Message) }
    $left = @(); if ((FindChooser) -ne $null) { $left += "выбор файла" }; if ((FindDialog) -ne $null) { $left += "окно замены" }
    if ($left.Count -gt 0) { Log ("ОСТАЛИСЬ окна: " + ($left -join ", ")) } else { Log "своих окон не осталось" }
}
if ($CleanupOnly) { CleanUp; exit 0 }
if ($NewFile -eq "") { Fail "не задан -NewFile" }
if ($pidset.Count -eq 0) { Fail "КОМПАС не запущен" }
Log ("наблюдатель запущен, жду окно до " + $Seconds + " с; процессы КОМПАС: " + ($pidset -join ","))
$end = (Get-Date).AddSeconds($Seconds)
$found = $null
while ((Get-Date) -lt $end -and $found -eq $null) { $found = FindDialog; if ($found -eq $null) { Start-Sleep -Milliseconds 300 } }
if ($found -eq $null) {
    # диагностика: что есть на экране у КОМПАС (окна и их прямые потомки до 2 уровней), чтобы понять, куда делось окно
    foreach ($w in (Tops)) {
        Log ("окно КОМПАС: '" + $w.Current.Name + "' класс=" + $w.Current.ClassName + " на экране=" + (-not $w.Current.IsOffscreen))
        $kids = $w.FindAll($Scope::Children, [System.Windows.Automation.Condition]::TrueCondition)
        foreach ($k in $kids) { Log ("   потомок: '" + $k.Current.Name + "' класс=" + $k.Current.ClassName + " id=" + $k.Current.AutomationId) }
    }
    Fail "окно «Не прочитан файл компонента» не появилось"
}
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
        $edit = $null
        foreach ($e in $w.FindAll($Scope::Descendants, [System.Windows.Automation.Condition]::TrueCondition)) {
            if ($e.Current.ClassName -eq "Edit" -and $e.Current.IsEnabled) { $edit = $e; break }
        }
        if ($edit -eq $null) { Log "поле «Имя файла» пока не найдено"; continue }
        try {
            $set = $false
            try {
                $vp = $edit.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern)
                $vp.SetValue($NewFile); $set = ($vp.Current.Value -eq $NewFile)
            } catch { Log ("ValuePattern не вышел: " + $_.Exception.Message) }
            if (-not $set) {
                $h = $edit.Current.NativeWindowHandle
                if ($h -ne 0) { [void][Mkga.Win]::SendMessage([IntPtr]$h, 0x000C, [IntPtr]::Zero, $NewFile); $set = $true; Log "путь записан сообщением WM_SETTEXT" }
            }
            if (-not $set) { throw "путь в поле не записался" }
            Log ("в поле «Имя файла» записан путь: " + $NewFile)
            $open = ButtonByName $w "^Открыть|^Open" "40002"
            if ($open -eq $null) { throw "в окне выбора файла нет кнопки «Открыть»" }
            if (PressButton $open) { $done = $true }
        } catch { Log ("окно выбора файла: " + $_.Exception.Message) }
        if (-not $done) { Start-Sleep -Milliseconds 500 }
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

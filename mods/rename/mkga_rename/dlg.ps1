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
    $cb = ById $win "|CheckBox"
    if ($cb -ne $null) {
        $tp = $cb.GetCurrentPattern([System.Windows.Automation.TogglePattern]::Pattern)
        if ($tp.Current.ToggleState -ne "On") { $tp.Toggle() }
        Log "включено «Для всех»"
    }
    $before = @{}; foreach ($w in (Tops)) { $before[($w.GetRuntimeId() -join ".")] = 1 }
    $yes = ById $win "|BtnYes"
    if ($yes -eq $null) { Fail "в окне нет кнопки «Заменить...»" }
    InvokeEl $yes
    Log "нажато «Заменить...»"
    $until = (Get-Date).AddSeconds(25); $done = $false
    while ((Get-Date) -lt $until -and -not $done) {
        Start-Sleep -Milliseconds 300
        foreach ($w in (Tops)) {
            $id = $w.GetRuntimeId() -join "."
            if ($before.ContainsKey($id)) { continue }
            if ($w.Current.ClassName -match "^(SysShadow|tooltips_class32)$") { $before[$id] = 1; continue }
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
    if (-not $done) { throw "окно выбора файла не появилось или в нём нет поля имени и кнопки «Открыть»" }
    Log "файл выбран"
} catch {
    $msg = "$_"
    try { $c = ById $win "|BtnCancel"; if ($c -ne $null) { InvokeEl $c } } catch { }
    Fail $msg
}
Write-Output "ГОТОВО"
exit 0

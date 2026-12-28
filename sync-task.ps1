#requires -Version 7.0
[CmdletBinding()]
param(
    [ValidateSet('Preview','Enable','Disable','Status')]
    [string]$Action = 'Preview'
)
$ErrorActionPreference = 'Stop'
$taskName = 'Codex Skill Sync - yingdao-audit'
$codexRoot = if ($env:CODEX_HOME) { [IO.Path]::GetFullPath($env:CODEX_HOME) } else { Join-Path $HOME '.codex' }
$state = Join-Path $codexRoot 'skill-sync/yingdao-audit'
$scriptPath = Join-Path $PSScriptRoot 'autosync.py'
$python = (Get-Command python.exe -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
$pythonw = Join-Path (Split-Path $python) 'pythonw.exe'
$git = (Get-Command git.exe -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
$account = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$registered = Get-ScheduledTask -TaskName $taskName -TaskPath '\' -ErrorAction SilentlyContinue
if ($Action -eq 'Status') {
    if ($registered) { $registered | Select-Object TaskName,State } else { '未注册' }
    if (Test-Path -LiteralPath "$state/status.txt") { Get-Content -LiteralPath "$state/status.txt" }
    return
}
if ($Action -eq 'Disable') {
    if ($registered) {
        if ($registered.Description -ne 'Sync yyqyearn/codex-skills / yingdao-audit') { throw '同名任务来源不明' }
        Disable-ScheduledTask -InputObject $registered | Out-Null
        '已停用，正在运行的同步会自行结束'
    } else { '未注册' }
    return
}
if (!(Test-Path -LiteralPath $pythonw -PathType Leaf)) { throw '请先安装含 pythonw.exe 的 Python 3.10 或更高版本' }
$runner = Join-Path $state 'autosync.py'
$arguments = '-I -B "{0}" --scheduled --home "{1}" --git "{2}"' -f $runner,$codexRoot,$git
$operation = New-ScheduledTaskAction -Execute $pythonw -Argument $arguments
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 1)
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Minutes 4)
$principal = New-ScheduledTaskPrincipal -UserId $account -LogonType Interactive -RunLevel Limited
if ($Action -eq 'Preview') {
    [pscustomobject]@{Name=$taskName; Program=$operation.Execute; Arguments=$operation.Arguments; Interval=$trigger.Repetition.Interval; Existing=[bool]$registered}
    return
}
if ($registered -and $registered.Description -ne 'Sync yyqyearn/codex-skills / yingdao-audit') { throw '同名任务来源不明' }
& $python -I -B $scriptPath --home $codexRoot --git $git --init
if ($LASTEXITCODE -ne 0) { throw '未通过初始化校验，未注册新任务' }
Copy-Item -LiteralPath $scriptPath -Destination $runner -Force
if ((Get-FileHash -LiteralPath $scriptPath).Hash -ne (Get-FileHash -LiteralPath $runner).Hash) { throw '同步工具拷贝校验失败' }
Register-ScheduledTask -TaskName $taskName -TaskPath '\' -Description 'Sync yyqyearn/codex-skills / yingdao-audit' -Action $operation -Trigger $trigger -Settings $settings -Principal $principal -Force | Select-Object TaskName,State

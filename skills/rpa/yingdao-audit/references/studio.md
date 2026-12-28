# 连接、取证和回归

## 连接影刀

已在 Windows、PowerShell 7 和 Python 3.13 验证。换机时检查已登录的影刀客户端、`pwsh`、`python`、影刀自带的 `shadowbot.shell-cli.exe` 和第三方 `xbot-cli.exe`。可用环境变量 `XBOT_CLI` 指向独立版 EXE，也可使用工作区 tools 目录或 PATH 中的命令，使用当前加载的 SKILL.md 所在目录定位脚本。迁移包不含客户端或 CLI。缺少第三方 CLI 时可从 [xbot-cli 的发布页](https://github.com/wn0x00/xbot-cli/releases/tag/v0.14.0) 获取 Windows x64 独立版。已核验的 0.14.0 EXE SHA-256 为 `3CF9FA185FF7253A5145EEF2F8CC3616623D712673FDB0D96DE64BA3742808AA`。其他版本按其发布来源单独核实，不运行来历不明的同名文件。命令与字段以本机帮助为准。

```powershell
# $skillDir 取当前加载的 SKILL.md 所在目录，允许放在任意盘符。
$tool = Join-Path $skillDir 'scripts/audit.py'
$candidates = @(
  $env:XBOT_CLI
  (Join-Path $PWD 'tools/xbot-cli/xbot-cli.exe')
  (Get-Command xbot-cli.exe -CommandType Application -All -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source)
  (Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'CodexTools/xbot-cli/xbot-cli.exe')
)
$xb = $candidates | Where-Object {
  $_ -and (Test-Path -LiteralPath $_ -PathType Leaf) -and
  (Get-FileHash -LiteralPath $_ -Algorithm SHA256).Hash -eq '3CF9FA185FF7253A5145EEF2F8CC3616623D712673FDB0D96DE64BA3742808AA'
} | ForEach-Object { (Get-Item -LiteralPath $_).FullName } | Select-Object -First 1
if (-not $xb) { throw '请定位并核验本机 xbot-cli.exe 后继续' }
shadowbot.shell-cli.exe system health
& $xb version
$health = (& $xb info --json | ConvertFrom-Json).data.health.report
$health.shell_cli | Select-Object ok,mode,hasStudioOpened
& $xb app list --search '<名称>' --page 1 --page-size 50 --json
```

必要时翻页，核对完整名称、ID 和副本。客户端应在同一桌面用户会话。已打开时核对当前 ID。目标未打开且设计器空闲时用 `& $xb app open $appId --json` 打开目标，绝不加 --force。若已有其他应用，先保护现场。采集阶段保持只读，完成检查后按下文保存并退出。所有支持的设计器命令都加 `--expect-app $appId`。不把包含账号、密钥、URL 或任务表的原始响应写到日志。

## 只读采集

```powershell
# $appId 为刚确认的目标 ID。需要留存基线时才加 --snapshot
$base = Join-Path $PWD ("private/{0}-{1}.dpapi" -f $appId,[guid]::NewGuid().ToString('N'))
$result = python -B -X utf8 $tool --cli $xb --app-id $appId --snapshot $base | ConvertFrom-Json
$exit = $LASTEXITCODE
$result | Select-Object flow_count,review_count,parameter_count,internal_calls,static_checked,static_scope,unsaved
$result.skipped_tests
$result.review
$result.static_errors
$result.unparsed
```

先核对实际 ID 可安全用作文件名，特殊情况只用随机名。脚本只调用 app current、flow list/get、flow params list 和 flow check，重复读取排查并行编辑。只在明确指定 --snapshot 时写本机加密文件。退出 1 表示采集或读取失败，2 表示静态检查有错、范围不足或存在未解析流程，0 也要复核 review 和 diff。静态检查可能是应用级或流程级，后者逐流程补查。输出里的 line、visual 和 bytecode 指源码行，static_errors.line_no 通常是设计器指令号。按需读取具体行并脱敏，按 `_block` 对应界面。老版本返回块、行数不符或协议不匹配时，查 `flow get -h` 并分段读取，明确记录未覆盖范围。动态调用、外部指令、隐藏选择器、并发、代码闭包及不同语言版本不能仅依赖脚本判断。

```powershell
& $xb flow get $flowId --offset 1 --limit 100 --expect-app $appId --json | ConvertFrom-Json | Out-Null
& $xb flow params list $flowId --expect-app $appId --json
& $xb flow check $flowId --expect-app $appId --json
python -B -X utf8 $tool --offline $base
```

在内存审阅具体源码可将脚本的 scripts 目录加入本次 Python 的 sys.path，用 `import audit` 后 `audit.load(path)["flows"][flow_id]["source"]` 取文本。只对指定局部做脱敏输出。不要执行或导入导出的应用代码。

## 范围设置

脚本默认按明确的测试名称或分组初筛，始终保留主流程及从范围内流程可静态解析到的依赖。核对 `inventory`、分组、独立入口与动态调用。用以下选项调整，前后两轮保持范围一致。有快照时可直接用 `--offline` 重算。

- `--test-flow ID` 补充标记自定义名称的测试专用流程。可重复指定，不排除主流程及已识别的业务依赖。
- `--business-flow ID` 保留误归入测试组、用途存疑或仅通过动态调用触达的业务流程。可重复指定。
- `--include-tests` 在用户明确要求时纳入所有测试流程。

`flow_count`、`parameter_count` 和快照差异覆盖全应用。`review_count` 为纳入审查的流程数，仍需核对 `unparsed`。影刀可能统一返回应用级诊断，脚本只过滤能按流程 ID 明确归属到已排除流程的告警，来源不明的仍需核对。若需逐流程补查，跳过已排除项。

## 修改前保护

- 检查 has_unsaved_changes。基线包含设计器内存里的完整流程源码、参数、部分元数据和静态诊断。按当前 Windows 用户用 DPAPI 保护，使用 --offline 核对可读性。**流程快照不等于完整应用备份**。改动前另存客户端支持的应用副本或可恢复导出。若做本机文件备份，精确定位用户下 apps/<ID> 并核对 package.json 的 uuid，覆盖原始 xbot_robot（含 .dev、代码、配置）、xbot_selectors、应用资源与有关扩展，核对文件清单、大小与散列。注明云端依赖、环境、账号授权及未保存内容的覆盖范围。敏感副本加密放在私有目录，避免明文临时文件和版本库。没有安全回退路径时继续只读工作。
- 保存会影响整个开发稿。发现用户并行编辑或不明差异时暂停相应写操作，保留未保存的用户工作。不要覆盖整个应用或把历史基线当作当前真实状态。

## 修改与复核

- 核对本机 `flow source edit -h`、`flow source write -h` 和实际能力。影刀 6.4 本机协议说明通常位于 %LOCALAPPDATA%\ShadowBot\opencode\runtime\shared\skills\xbot-visualflow\references 下的 language.md、source-contract.md。读相关段落，遵守当前版本格式。命令帮助列出某能力不代表客户端已实现。dry-run 仅可验证输入，不能证明编译或运行成功。
- 写前再读一次目标，确认与基线或上次回读吻合。优先精确替换唯一片段，禁止盲目全局替换。注意命令行会暴露参数，含密钥时优先受支持的 stdin。保留 _block、ret-annotation、retry、disable、注释边界、输入输出和变量类型。避免手动改生成的重试包装，旧版循环语法可能不支持回编译。
- 记录每次修改意图、实际落盘和诊断。有时静态错误返回时修改已生效。比较所有流程源码、可执行顺序和嵌套、注释与禁用项、参数和重试。发现偏差时只修本轮引入的部分，回退后也要回读验证。
- 保存开发稿后重复全量采集，加 `--baseline $base`，可另加 `--snapshot $after` 到新文件。检查 diff、review、unparsed、静态范围，按需比较两份快照原文。只读验证不等于真实业务验收。

## 保存并退出

使用本轮核实的 `$appId`，由 Codex 在完成检查后逐步执行。不要把保存、退出串成无条件命令，也不要给只读采集脚本或离线分析添加自动写入。

1. 保存前用 `& $xb app current --expect-app $appId --json` 核对 `data.app.app_id`、`has_unsaved_changes` 和最新回读结果。确认当前仍是目标，保留基线中已有的用户编辑。发现未解释的变更时先排查，避免覆盖他人编辑。
2. 执行 `& $xb app save --expect-app $appId --json`。检查退出码、JSON 的 `ok`、保存结果和编译诊断。保存与静态诊断分别判断，出现错误时先回读核实实际状态。复核本轮差异和诊断，发现新问题先处理并重新保存、验证。
3. 退出前再次用 `app current` 锁定同一 ID，确认保存成功且 `has_unsaved_changes` 明确为 `false`。执行 `& $xb app exit --expect-app $appId --json`，核对退出码和响应。不要强退、结束客户端进程、另行同步或发布。
4. 用 `(& $xb info --json | ConvertFrom-Json).data.health.report.shell_cli` 确认客户端正常且 `hasStudioOpened` 为 `false`。状态延迟时短暂重查。连接失败或字段缺失不能算已退出。若已切换到其他应用，保留新现场，绝不对新应用重试退出。分别报告保存和退出结果。

## 注释写入与复核

- 写前记录预期文案、所属分支、前后指令和目标对象。VisualFlow 用当前版本支持的原生注释，放在目标指令的完整标注和重试包装之前，避免拆开指令。CodeFlow 用独立的 Python `#` 注释，保留编码声明、文档字符串和工具指令。禁用指令不能当成普通说明改写。
- 6.4.22 实例中，普通 # 备注可能移动到 Else 前，或落到 invoke_module 后。曾在 Else 内以单独一行 pass 引导后续独立备注，或用 `xbot_visual.programing.comment(content="原注释")` 明确位置。此为版本相关经验，仅在需要时小范围尝试。回读应恢复原生注释块，不能残留 pass、新动作或位置错误。不能只看编译成功。
- VisualFlow 的 `same_outside_notes_and_ordinals` 表示快照内流程元数据相同，去掉匹配的独立备注块和指令编号差异后文本相同。`same_except_notes_and_ordinals` 还要求备注内容列表一致。新增注释时通常前者为真、后者为假。删除或改写也可能产生同样结果。CodeFlow 不做此归一化，直接核对原文。
- 按 `comment_lines` 定位并检查 `review_comment_targets` 提示。编译后和保存后都要对照预期逐行验证新增、修改和既有注释，核实分支、前后指令和对象，尤其注意两个分支内有相同指令的情况。正则可能匹配字符串内的文本，AST 会忽略注释，二者都不能单独证明正确。仅补注释时，确认没有旧注释丢失、改写或移位，也没有计划外的指令、参数或控制流变化。

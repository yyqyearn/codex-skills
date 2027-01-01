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

必要时翻页。核对完整名称、ID 和副本。客户端应在同一桌面用户会话。先做下列预检，再决定是否打开应用。所有支持的设计器命令都加 `--expect-app $appId`。不把包含账号、密钥、URL 或任务表的原始响应写到日志。

## 批量检查与备份

1. 按用户指定的范围准备 ID 列表 `$appIds`。初筛不打开设计器。已有流程快照用 `--offline` 审查并注明快照时间。严格只读或仅排查损坏时到此为止，不借助实时导出补齐缺失内容。
2. 预检只读本机标准目录 `%LOCALAPPDATA%\ShadowBot\users\<数字用户>\apps\<UUID>\xbot_robot`。按输入顺序从 1 编号。只核对唯一目录、package.json 的 uuid、package.sigstore 与根目录 *.pybx 的存在、大小和时间。缺失、歧义、无法读取或运行文件晚于签名时停批。结合本机日志里的 `package sigstore check failed`、.dev/*.pdb 时间和设计文件差异定位。时间差仅是线索，不能据此判定损坏或确认签名有效。没有本地副本时标记未覆盖。
3. 需要实时审查时先选一项验证完整过程。每个应用都要单独创建新备份，不能复用别的应用或上一轮的备份。不要把下面各段串成批处理。每次检查退出码和输出，任何非零结果先暂停下一项。

```powershell
# 已核对的 UUID 数组。单个目标可用 $appIds = @($appId)
python -B -X utf8 $tool --preflight @appIds
if ($LASTEXITCODE -ne 0) { throw '预检未通过，暂停批次' }
```

```powershell
# $appId 为本次唯一目标。目录须在应用、版本库和共享盘之外
$private = Join-Path $env:LOCALAPPDATA 'yingdao-audit/private'
$key = [guid]::NewGuid().ToString('N')
$guard = Join-Path $private "$key.robot.dpapi"
$base = Join-Path $private "$key.flows.dpapi"
python -B -X utf8 $tool --preflight $appId --backup $guard
if ($LASTEXITCODE -ne 0) { throw '备份未核实，禁止打开或采集' }
```

`--backup` 将 xbot_robot 全部文件在内存中打包为 ZIP，用当前 Windows 用户 DPAPI 加密，新建文件并回读，逐文件核对清单及内容。仅用于本机取证和对比，未覆盖未保存编辑、外部资源等。[修改前保护](#修改前保护)仍需完整应用备份。要核对备份时可在同一用户下用 `audit.protect(path.read_bytes(), True)` 在内存中读取 ZIP，不向应用目录解压。只在私有位置保留必要副本。

## 受保护的在线采集

确认设计器空闲才执行 `& $xb app open $appId --json`，检查退出码和响应。已打开时核对 ID，先确认用户没有未保存编辑，注明备份只覆盖当前磁盘版本。遇到其他应用、加载失败、签名告警或恢复提示立即暂停，禁止强制打开。禁止通过 `flow source read`、直接循环 `flow get` 或其他工具绕开保护。

```powershell
$result = python -B -X utf8 $tool --cli $xb --app-id $appId --guard $guard --snapshot $base | ConvertFrom-Json
if ($LASTEXITCODE -ne 0) { throw '暂停批次并核对本项结果和文件状态' }
$result | Select-Object flow_count,review_count,parameter_count,internal_calls,static_checked,static_scope,unsaved
$result.skipped_tests
$result.review
$result.static_errors
$result.unparsed
```

脚本先核对备份、应用 ID 和未保存状态，再读流程、参数和静态诊断。每页 `flow get` 后检查运行文件和签名的大小与时间。采集结束或异常时再对比整个目录与备份的文件内容。发现变化时保留现场，禁止靠反复采集、保存或退出消除告警。脚本不会自行保存、退出、修复、运行或发布应用。

退出 3 表示预检或备份受阻，1 表示采集或读取失败，2 表示静态检查有错、范围不足、存在未解析流程或命令参数有误，0 也要复核 review 和 diff。静态检查可能是应用级或流程级，后者逐流程补查。输出里的 line、visual 和 bytecode 指源码行，static_errors.line_no 通常是设计器指令号。按需读取具体行并脱敏，按 `_block` 对应界面。协议不匹配或结果不完整时记录未覆盖范围。动态调用、外部指令、隐藏选择器、并发和代码闭包不能仅依赖脚本判断。

```powershell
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
- 在本轮编辑期间通过设计器核对改动、注释位置、参数和诊断，在最后一次保存前完成回读。不要对未保存的编辑重新运行在线采集。已有两份快照可用 `--offline $after --baseline $base` 对比。保存后按下节检查磁盘和实际打开结果。

## 保存并退出

仅对已获准且正常完成的在线检查，逐步执行以下操作。不要把保存、退出串成无条件命令。不要在最后一次保存后再导出源码。保存成功和未保存标志为 false 都不能单独证明磁盘应用可用。

1. 用 `& $xb app current --expect-app $appId --json` 核对 `data.app.app_id`、`has_unsaved_changes` 和本轮预期差异。并行编辑、目标不符或有未解释的改动时保留现场。
2. 执行 `& $xb app save --expect-app $appId --json`。核对退出码、JSON 的 `ok`、保存结果、编译诊断及再次 `app current` 的 ID 和未保存标志。必须明确为已保存且无待保存改动。无改动时保存可能未重新生成应用包。
3. 无流程修改时执行 `python -B -X utf8 $tool --preflight $appId --guard $guard` 核对磁盘。确有授权修改时保留原备份，重新执行单项预检并逐项解释差异，核实设计文件、参数、注释和未改流程，另建保存后的备份用于后续比较。不能靠换基线放过意外差异。
4. 仅在上面通过后执行 `& $xb app exit --expect-app $appId --json`，核对退出码、响应和 `(& $xb info --json | ConvertFrom-Json).data.health.report.shell_cli`。确认客户端正常、`hasStudioOpened` 为 false。退出后再次用第 3 步对应的备份核对磁盘。
5. 遇到 `SYNC_FAILED`、`sync_canceled`、超时或字段缺失，停止本批在线操作。分别核实 `studio_closed`、`uploaded`、控制台状态、云端版本和文件差异。编辑器已关不代表同步成功。禁止吞错、强退、自动重试、上传、发布或覆盖缓存。证据不足时保持暂停并说明待核实项。
6. 批量在线检查每项都要从原应用入口复开一次。核对 ID、`flow list`、`flow check <主流程ID>`、未保存状态和相关日志，不再读取源码。只验证复开时不做编辑，确认无改动后按第 4、5 步核对退出和磁盘。复开失败时保留原目录和备份，另行处理恢复。仅在本项验证通过后进入下一项。

## 注释写入与复核

- 写前记录预期文案、所属分支、前后指令和目标对象。VisualFlow 用当前版本支持的原生注释，放在目标指令的完整标注和重试包装之前，避免拆开指令。CodeFlow 用独立的 Python `#` 注释，保留编码声明、文档字符串和工具指令。禁用指令不能当成普通说明改写。
- 6.4.22 实例中，普通 # 备注可能移动到 Else 前，或落到 invoke_module 后。曾在 Else 内以单独一行 pass 引导后续独立备注，或用 `xbot_visual.programing.comment(content="原注释")` 明确位置。此为版本相关经验，仅在需要时小范围尝试。回读应恢复原生注释块，不能残留 pass、新动作或位置错误。不能只看编译成功。
- VisualFlow 的 `same_outside_notes_and_ordinals` 表示快照内流程元数据相同，去掉匹配的独立备注块和指令编号差异后文本相同。`same_except_notes_and_ordinals` 还要求备注内容列表一致。新增注释时通常前者为真、后者为假。删除或改写也可能产生同样结果。CodeFlow 不做此归一化，直接核对原文。
- 按 `comment_lines` 定位并检查 `review_comment_targets` 提示。编译后在保存前对照预期逐行验证新增、修改和既有注释，核实分支、前后指令和对象，尤其注意两个分支内有相同指令的情况。正则可能匹配字符串内的文本，AST 会忽略注释，二者都不能单独证明正确。仅补注释时，确认没有旧注释丢失、改写或移位，也没有计划外的指令、参数或控制流变化。

# 个人 Codex Skills

按用途整理可在多台电脑上复用的 Skill。每个 Skill 独立安装和更新，版本记录保存在 Git 提交历史中。

## 目录

| 分类 | Skill | 用途 | 示例 |
| --- | --- | --- | --- |
| RPA 自动化 | [yingdao-audit](skills/rpa/yingdao-audit/SKILL.md) | 检查影刀应用、修复明确缺陷、补注释并复核 | 检查影刀应用【应用名称】 |

批量检查影刀应用时先离线预检，逐个核对本地运行文件，发现异常立即暂停。在线采集源码前须创建并核验加密备份。详见[批量检查与备份](skills/rpa/yingdao-audit/references/studio.md#批量检查与备份)。

单应用审查默认跳过独立测试流程，在有把握且能验证时自行修复，完成后保存开发稿并退出编辑器。只想查看问题时，请说“只读检查影刀应用【应用名称】，不要修改、保存或退出”。运行环境见 [影刀连接说明](skills/rpa/yingdao-audit/references/studio.md)。

## 在另一台电脑使用

[复制给其他 AI 的完整安装提示词](INSTALL-PROMPT.md)

使用 HTTPS 匿名下载，无需 GitHub 账号。影刀客户端可能仍需登录。只下载公开版本，保留本地修改。安装前检查来源与脚本，已启用旧版双向任务的电脑请先执行 `./sync-task.ps1 Disable`，再换用新版运行程序。

也可以在装有 Git 和 Python 3.10 以上版本的电脑上执行以下命令。影刀工具在 Windows、PowerShell 7 和 Python 3.13 上验证过。

```powershell
git clone https://github.com/yyqyearn/codex-skills.git
Set-Location codex-skills
python manage.py list
python manage.py sync yingdao-audit
python manage.py sync yingdao-audit --apply
```

## 更新已安装的 Skill

进入本地仓库，拉取最新提交并预览差异。加号表示新增，减号表示移除，波浪号表示内容改变。

```powershell
git pull --ff-only
python manage.py list
python manage.py sync yingdao-audit
```

确认差异后运行 `python manage.py sync yingdao-audit --apply`。该命令会用仓库内的整个 Skill 目录替换同名安装，旧版保存在 `$CODEX_HOME/skill-backups/<名称>/<时间>`。未设置 `CODEX_HOME` 时使用用户目录下的 `.codex`。首次安装和内容相同时不产生备份。需要恢复时先保留当前目录，再将选定备份还原到 `$CODEX_HOME/skills/<名称>`。

如果本机 Skill 有需要保留的独立修改，先把差异合并到仓库并测试。确认来源可靠后再安装。脚本仅操作本机文件，不会自动提交或推送。

## 每日自动更新（只下载）

每台 Windows 电脑单独启用。程序从公开仓库 `yyqyearn/codex-skills` 的 `main` 分支下载 [autosync.py](autosync.py) 指定的六个文件。任务不提交、不上传，也不申请 GitHub 登录。检测到本地修改或远端文件清单发生变化时会暂停，保留用户文件。

1. 使用 PowerShell 7，确保已安装 Python 3.10+（含 pythonw）和 Git。请先核对仓库来源，自动更新的 Skill 包含脚本和操作指令。
2. 按上文安装 Skill，确认本地与仓库内容一致。全新安装或刚保存文件后等待至少 15 秒。先检查预览，再按需启用。

```powershell
./sync-task.ps1 Preview
./sync-task.ps1 Enable
./sync-task.ps1 Status
```

启用时只在内容一致时建立基线。Windows 任务计划程序按本机时间每天 09:00 检查一次，在 Codex 关闭时也会检查更新。可用 `./sync-task.ps1 Enable -At '18:30'` 更改每天的时间。每台电脑单独设置，任务以当前用户普通权限运行。电脑关机或睡眠时错过计划时间，Windows 会在条件满足后尝试补跑，需用户已登录。网络故障时保留本地修改，等下次计划运行。已打开的会话可能需要新建会话才会使用新版规则。

更新前自动备份到 `$CODEX_HOME/skill-backups/yingdao-audit`。上次结果保存在 `$CODEX_HOME/skill-sync/yingdao-audit/status.txt`。发生冲突时先停用任务，保留本地文件并手动合并，确认两端一致后再次启用。仅操作自己的独立 Git 缓存，不改变工作区分支。任务使用启用时复制的工具，工具本身不会自动更新，更新 Python、Git 路径或工具后重新启用即可。

```powershell
./sync-task.ps1 Disable
python -B -m unittest test_autosync
```

这些测试在临时目录内模拟两台电脑和本地 Git 仓库。自动更新只管理已安装的副本。需要发布时由维护者把选定的修改合并进仓库，完成审查和测试后手动提交并推送。公开仓库的内容和提交记录可被所有人读取，请勿提交个人数据。

## 新增分类与维护

1. 按 `skills/<类别>/<名称>/SKILL.md` 放置文件。类别按需创建，例如 `rpa`、`data`、`development`。名称在整个仓库内唯一，与文件头的 `name` 相同，使用小写字母、数字和连字符。
2. 按需附带 `agents/`、`scripts/`、`references/` 或 `assets/`，更新上方目录。不要提交账号、密钥、业务数据、客户截图、应用备份或本机可执行程序。
3. 运行 `python manage.py list` 和相关离线测试。检查变更后按 Skill 分开提交，注明用途。推送后其他电脑可按上面步骤更新。

```powershell
python -B -m unittest test_manage test_autosync
python -B skills/rpa/yingdao-audit/scripts/test_audit.py
git log --oneline -- skills/rpa/yingdao-audit
```

## 许可

本仓库使用 [MIT 许可证](LICENSE)。影刀客户端和第三方 CLI 独立安装，适用各自的许可条款。

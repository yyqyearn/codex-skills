# 个人 Codex Skills

按用途整理可在多台电脑上复用的 Skill。每个 Skill 独立安装和更新，版本记录保存在 Git 提交历史中。

## 目录

| 分类 | Skill | 用途 | 示例 |
| --- | --- | --- | --- |
| RPA 自动化 | [yingdao-audit](skills/rpa/yingdao-audit/SKILL.md) | 检查影刀应用、修复明确缺陷、补注释并复核 | 检查影刀应用【应用名称】 |

影刀审查会默认跳过独立测试流程，在有把握且能验证时自行修复，完成后保存开发稿并退出编辑器。只想查看问题时，请说“只读检查影刀应用【应用名称】，不要修改、保存或退出”。运行环境见 [影刀连接说明](skills/rpa/yingdao-audit/references/studio.md)。

## 在另一台电脑使用

使用有私有仓库访问权限的 GitHub 账号。可以把下面这句话交给 Codex。

> 从 GitHub 私有仓库 yyqyearn/codex-skills 安装 skills/rpa/yingdao-audit，核对运行环境并执行离线测试。如果已有同名 Skill，先列出差异并保留本地修改。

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

确认差异后运行 `python manage.py sync yingdao-audit --apply`。该命令会用仓库内的整个 Skill 目录替换同名安装，旧版保存在 `$CODEX_HOME/skill-backups/<名称>/<时间>`。未设置 `CODEX_HOME` 时使用用户目录下的 `.codex`。首次安装和内容相同时不产生备份。需要恢复时先保留当前目录，再将选定备份还原到 `$CODEX_HOME/skills/<名称>`。已安装的副本不会自动上传或更新。

如果本机 Skill 有需要保留的独立修改，先把差异合并到仓库并测试。确认来源可靠后再安装。脚本仅操作本机文件，不会自动提交或推送。

## 新增分类与维护

1. 按 `skills/<类别>/<名称>/SKILL.md` 放置文件。类别按需创建，例如 `rpa`、`data`、`development`。名称在整个仓库内唯一，与文件头的 `name` 相同，使用小写字母、数字和连字符。
2. 按需附带 `agents/`、`scripts/`、`references/` 或 `assets/`，更新上方目录。不要提交账号、密钥、业务数据、客户截图、应用备份或本机可执行程序。
3. 运行 `python manage.py list` 和相关离线测试。检查变更后按 Skill 分开提交，注明用途。推送后其他电脑可按上面步骤更新。

```powershell
python -B -m unittest test_manage
python -B skills/rpa/yingdao-audit/scripts/test_audit.py
git log --oneline -- skills/rpa/yingdao-audit
```

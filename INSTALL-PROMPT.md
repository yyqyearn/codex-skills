# 在其他电脑安装影刀审查 Skill

将以下内容复制给有本机操作权限的 AI 助手。

```text
请在这台 Windows 电脑上安装影刀审查 Skill，并设置每天自动更新。公开仓库为 https://github.com/yyqyearn/codex-skills ，Skill 路径为 skills/rpa/yingdao-audit。

1. 通过 HTTPS 匿名下载 main 分支。无需登录 GitHub，不申请令牌或写权限，不上传本地文件。使用本机用户目录或可用的工作目录，不依赖固定盘符。
2. 检查并按需从可信来源安装 Git、Python 3.10+（含 pythonw）、PowerShell 7、影刀客户端和官方 CLI。按 Skill 的 references/studio.md 获取并校验第三方 xbot-cli，优先放在当前用户的工具目录。需要我登录影刀时再提醒我。
3. 检查仓库脚本后，用 manage.py 将 yingdao-audit 安装到当前用户的 Codex 全局 Skill 目录。若已有同名 Skill，先备份并核对差异，有本地修改时不要覆盖。若有旧版双向任务，先停用，确保后续只下载。
4. 验证本地与仓库一致，文件稳定至少 15 秒后，在仓库根目录用 PowerShell 7 执行 ./sync-task.ps1 Enable -At '09:00'。按本机时间每天一次，错过时补跑，只下载这一个 Skill。发现冲突时保留本地修改。
5. 执行仓库和 Skill 的离线测试，检查两个影刀 CLI 的连接状态，手动触发一次计划任务并核实运行结果和下次执行时间。不要运行、修改或发布任何影刀业务应用。最后简要报告安装路径、测试结果和未完成事项。
```

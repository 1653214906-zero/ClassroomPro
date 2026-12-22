# 课堂通 Pro 5.3 — 现有 Railway 网址名单升级包

本升级保留 5.2 的全部业务、端口8080、/data存储卷、教师密码、原服务器编号和域名。无需新项目、新服务、新域名或付费资源。代码中只有57个虚构学生，不含真实名单、密码和数据库。真实名单为独立私密CSV，不上传GitHub。

## 已经上线5.2的用户：直接更新

1. 使用教师端“数据中心”下载当前数据库备份（私密保存，不传GitHub）。
2. 下载升级ZIP到电脑，关闭Excel等正在占用项目文件的软件。CMD进入已有 Git 仓库目录（示例以桌面 ClassroomPro 为例，如果实际克隆位置不同则替换路径）。
3. 执行以下命令（ZIP须在Downloads目录下，名称不改）：

```cmd
cd /d "%USERPROFILE%\Desktop\ClassroomPro"
git status
git pull --ff-only origin main
powershell -NoProfile -Command "Expand-Archive -LiteralPath '%USERPROFILE%\Downloads\ClassroomPro5.3_Railway_Upgrade.zip' -DestinationPath '.' -Force"
git add .gitignore .dockerignore Dockerfile README.md TEST_RESULTS.txt app/railway_entry.py app/roster_admin.py app/web.py app/portal_ui.py app/tests
git status
git diff --cached --stat
git commit -m "Upgrade roster management 5.3"
git push origin main
```

如 git pull 提示冲突或有未提交的本地改动，停止并先解决，禁止强制推送。确认 git status 不包含真实名单、数据备份或教师口令；只推送上述代码文件。GitHub不要上传真实名单。ZIP是仓库根目录结构，勿删除.git目录。

4. Railway自动部署。保持原 /data 卷、PORT=8080、CHECKIN_TEACHER_PASSWORD 和既有域名不变。部署日志显示 Classroom Pro 5.3 ready 后，访问当前网址，先确认原有57个虚构学生与记录仍然存在。
5. **仅在学校已授权当前服务器（境外）处理真实学生名单、确认访问范围和数据保护措施后**，进入 Railway 服务 Variables → New Variable，设置 CHECKIN_ALLOW_REAL_ROSTER=1，Deploy。未授权保持默认值，不上传真实名单。
6. 访问原网址 /home → 教师登录 → 左侧“名单管理”，或“学生账户”→“导入 / 管理班级名单”。选择独立私密CSV（或自己准备的Excel），点击预览。第一行须为“学号,姓名”（顺序不限）；支持 UTF-8（含BOM）、GB18030 CSV，以及单工作表 .xlsx，不支持 .xls、公式、科学计数法。最多500人，文件不大于512KB，学号必须数字且唯一，允许重名，按学号区分。
7. 核对57人、学号和姓名，勾选授权与替换确认，再输入教师密码。预览10分钟有效且只能确认一次。系统原子切换到新班级库：旧演示数据库保持完整、可由教师在“历史班级存档”下载。原演示签到、任务、课程及密码不会挪给真实学生。新班级从空业务记录开始，需重新配置课程并重新发放学生访问码。既有的正式班级后续再次替换也同样独立归档，**不合并或重写历史**。相同名单拒绝无意义的重复替换。建议在无进行中课堂时导入。已在处理的旧请求只写旧库，新请求使用新库。
8. 教师进入“学生账户”，点击批量开通，私下逐人发放访问码；切勿将全班的访问码、名单、密码在群里或课堂投影公开。真实名单仅教师查看完整，学生可查本人。通过另一设备登录、签到，并检查重启后新名单不变。

## 安全与费用

- 不额外开通云数据库或存储卷；沿用原免费容器和0.5GB卷。历史存档占用卷容量，避免无必要上传照片、反复替换；保存私密备份并留意用量。额度用尽可能停服，不能保证平台永久免费。
- 管理入口验证教师会话、CSRF、短期单次预览以及教师密码；正式名单入口另需显式环境变量。学生不能下载历史存档。旧数据不与新名单合并；每次替换将创建独立数据库并持久化活动库指针。同一服务器编号和网址保持不变。
- 正式名单激活后，不要移除 CHECKIN_ALLOW_REAL_ROSTER 或删除 /data。撤销授权应先备份并停止公网服务，按学校要求处理名单，不能用回退5.2代替正式数据清理。请勿在未授权时提交真实姓名、照片、定位。
- 原5.2未修改的服务仍可继续使用。本包本地测试通过，未在账户内实际部署，也未在中国大陆另行测试。

## 新部署备用

若将来需要重建，仅部署本包代码，创建单个服务、/data卷和教师密码（16–128位），端口8080，启用平台HTTPS域名且使用一个副本；不启用 TCP Proxy。初始默认虚构名单，真实导入需授权变量。Dockerfile无需安装任何第三方Python包。测试Excel使用 openpyxl 作为生成测试工作簿的开发工具，运行服务无需安装。

## 测试

在 app 目录运行 `python -m unittest discover -s tests -v`（测试Excel需要本地安装 openpyxl）。TEST_RESULTS.txt 为本地测试记录。

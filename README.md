# 课堂通 Pro 5.2 · Railway 零元课堂展示版

本项目保留课堂通 Pro 5.1 的 Web 界面、教师工作台、学生访问码、动态签到/签退、课程与任务、请假、证据核验、统计、导出等业务。部署为一个 HTTPS 网站，教师与学生共用一份持久 SQLite 数据库。演示名单为57个完全虚构的学生，不含本班实际个人信息。切勿上传真实姓名学号、真实照片或精准位置进行公开演示。位置/拍照功能可用演示账号和自愿的测试人员、无身份信息测试图片验证，位置只在必要和授权时提交。

## 零元部署步骤（Chrome/Edge）

1. 使用自己的 GitHub 账户，新建一个 Private（私有）仓库，例如 classroom-pro-demo。解压这个 ZIP，把**解压后的全部文件及 app 文件夹**上传到仓库根目录。必须能直接看到根目录 Dockerfile、README.md 和 app/railway_entry.py。不要上传原压缩包；不要把5.0/5.1的真实名单和数据库上传。请确认不存在 student.csv、真实备份、密码或私密报告。
2. 打开 https://railway.com/new ，使用 GitHub 登录；GitHub 授权页面仅选择这个虚构演示仓库。选择 Deploy from GitHub Repo，选刚建的仓库。不要添加银行卡、不要升级 Hobby 或其他收费套餐。先确认账单页面是 Free（0美元）或符合资格的0元Trial，额度用尽将停服。官方 2026-12-21 查阅的政策见文末。
3. 新项目只需要这一个 Web 服务。若首次部署因为缺少卷/密码失败，不要惊慌：这是为避免不经意丢失数据库和空口令而主动拒绝启动。
4. 在项目画布，通过 Create / + New / Volume 添加一个持久卷并关联本 Web 服务，Mount Path 输入 **/data**（容量使用免费额度 0.5GB）。不要额外创建 PostgreSQL、Redis 或收费资源。
5. 进入 Web 服务 Variables，添加 CHECKIN_TEACHER_PASSWORD，值用你自己设定的独立强口令（16–128字符，私下保存；不要填到 GitHub 或发给全班）。变量 PORT 无须手动配置，平台将注入；如需设置目标端口，统一使用 8080，并确保 PORT=8080。点击部署/应用更改。
6. 服务 Settings → Networking → Public Networking → Generate Domain，获得一个 *.up.railway.app HTTPS 地址。无需买域名。若生成域名后系统提示重新部署，应用更改即可。服务日志显示 Classroom Pro demo ready 才说明应用启动。可选 Healthcheck Path 填 /healthz。不要启用 TCP Proxy；只使用公开 HTTPS 入口；只使用单实例，勿创建额外私有服务。
7. 浏览器打开生成的完整 HTTPS 地址（加 /home 进入门户）。打开同一网址 + /healthz 应看到 status=ok、mode=online、demo=true 和一个 instance 编号。不需要 GPT、安装应用或 VPN。平台为境外服务，**需要用中国大陆校园网及手机移动数据进行真实连通性测试**，不能保证每个网络都能访问。免费计划区域选择可能受限，不能承诺新加坡。
8. 上课前 10 分钟使用教师端检查可用额度、唤醒服务、确认老师的设备打开网址并登录。教师登录口令是第5步所设密码。教师进入学生账户给演示学号 990000000001 发访问码，另一设备打开同一网址，在学生登录页输入学号及刚生成的码。教师创建课堂、发动态口令，学生签到，教师刷新确认。两端服务器编号一致即为同一站点。演示学生01至57均为虚构；实际测试中可以分别发放多个学生的访问码。
9. 如果需要验证重启：先在教师数据中心下载私密备份，重新部署同一服务（保留 /data 卷），核对服务器编号、登录码和记录不变。不要删除服务/卷或重建数据库。重启后需要重新登录，但此前发出的有效学生访问码仍可用。
10. 课堂结束前保存教师端数据备份及统计导出。免费额度、账号状态和公网可达性均由平台控制；若耗尽额度或暂停服务，请使用原5.0离线软件作为同机演示备份。严禁通过保持空流量等方式绕过免费服务限制。

## 演示项目与隐私

此 ZIP 仅含虚构名单和核心网页源代码；不含真实学生名单、不含旧数据、不含教师口令。演示版强制校验57个虚构学号，防止意外装载真实班级数据库。正式班级的数据应使用校方授权的国内服务并采用适当的访问控制；旧版真实名单可继续在本机离线软件使用。不要对公众公布老师的登录口令或演示学生访问码。真实拍照和精准位置仅在学校授权、当事人知情同意、必要且合规的情况下使用。

部署版应用使用 Railway 官方 HTTPS 入口的转发头；禁止配置 TCP Proxy、私人服务或直接暴露 8080。数据库写入已持久化的 /data，仅一个副本；没有回退至容器临时磁盘。服务器时间为中国标准时间（UTC+8）。

## 政策及官方文档（2026-12-21）

- 零元套餐：https://docs.railway.com/pricing/free-plan
- 数据卷：https://docs.railway.com/volumes
- 公网 HTTPS：https://docs.railway.com/networking/public-networking
- 平台请求头：https://docs.railway.com/networking/public-networking/specs-and-limits
- Git 部署：https://docs.railway.com/platform/migrate-from-replit
- 部署健康检查：https://docs.railway.com/deployments/healthchecks

## 验收与限制

本地模拟托管平台的转发头、独立会话、数据库重启以及权限检查。未在 Railway 注册或使用用户账户，未产生费用，未在中国大陆公网完成实际测试，尚无真实公网项目网址。请按上面的步骤部署及验证。 

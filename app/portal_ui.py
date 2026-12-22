"""统一门户与角色化业务工作台；所有页面共享原离线服务和数据库。"""
from datetime import datetime,timedelta
import ssl
from html import escape
from urllib.parse import urlencode
import campus,smart,lab,evidence,teaching,actions

def e(v):return escape(str(v),quote=True)
def u(path,**data):return path+"?"+urlencode(data)
def link(label,href,cls="secondary"):return f'<a class="button {cls}" href="{e(href)}">{e(label)}</a>'
def b(label,cls="primary"):return f'<button class="{cls}" type="submit">{e(label)}</button>'
def hid(k,v):return f'<input type="hidden" name="{e(k)}" value="{e(v)}">'
def f(label,name,value="",kind="text",extra="required",placeholder=""):
    return f'<label>{e(label)}<input name="{e(name)}" type="{kind}" value="{e(value)}" {extra} placeholder="{e(placeholder)}"></label>'
def textarea(label,k,v="",extra="required maxlength=1000",rows=4):
    return f'<label>{e(label)}<textarea name="{e(k)}" rows="{rows}" {extra}>{e(v)}</textarea></label>'
def select(label,k,options,value=""):
    return f'<label>{e(label)}<select name="{e(k)}" required>'+''.join(f'<option value="{e(a)}" {"selected" if str(a)==str(value) else ""}>{e(z)}</option>' for a,z in options)+'</select></label>'
def card(body,cls=""):return f'<section class="card {cls}">{body}</section>'
def head(title,desc):return f'<div class="pagehead"><div><h1>{e(title)}</h1><p>{e(desc)}</p></div><div class="date">{datetime.now():%Y.%m.%d}<br><small>服务器日期</small></div></div>'
def metric(label,v,desc=""):return f'<div class="metric"><small>{e(label)}</small><strong>{e(v)}</strong><span>{e(desc)}</span></div>'
def status(v):
    cls={"已通过":"green","已启用":"green","已发布":"green","已驳回":"red","已停用":"red","待审核":"amber","已取消":"gray","缺勤":"red","准时":"green","迟到":"amber","补签":"blue"}.get(v,"gray")
    return f'<span class="badge {cls}">{e(v)}</span>'
def msg(v):return f'<div class="notice" role="status">{e(v)}</div>' if v else ""
def empty(v):return f'<div class="empty">{e(v)}</div>'
def tbl(fields,rows):
    return '<div class="table-wrap"><table><thead><tr>'+''.join(f'<th>{e(x)}</th>' for x in fields)+'</tr></thead><tbody>'+''.join('<tr>'+''.join(f'<td>{e(v)}</td>' for v in r)+'</tr>' for r in rows)+'</tbody></table></div>' if rows else empty("暂无记录")
def tile(title,desc,href,icon):
    return f'<a class="portal-tile" href="{e(href)}"><span class="tile-icon" aria-hidden="true">{e(icon)}</span><div><b>{e(title)}</b><p>{e(desc)}</p></div><span class="tile-arrow">›</span></a>'

PAGE_ROUTES={"/action-center","/my-plan","/home","/student-account","/me","/my-export","/courses","/schedule","/accounts","/notices","/leave","/leave-export","/system","/guide","/lab","/reconcile","/reconcile-export","/tasks","/my-tasks","/my-calendar","/tasks-export"}
POST_ROUTES={"/student-login","/course-create","/course-enroll","/course-archive","/meeting-create","/meeting-cancel","/account-issue","/account-revoke","/notice-create","/notice-withdraw","/leave-apply","/leave-review","/account-batch","/task-create","/task-submit","/task-review","/task-close"}

class PortalMixin:
    @property
    def student_identity(self):return self.session.get("student")
    def student_guard(self):
        if self.student_identity:return True
        self.student_account("请先使用教师单独发放的学生访问码登录。")
        return False
    def portal_redirect(self,path,message=""):
        if message:self.session["portal_flash"]=message
        self.send_response(303);self.send_header("Location",path);self.send_header("Content-Length","0")
        self.send_header("Cache-Control","no-store")
        self.send_header("Set-Cookie",f"cc_session={self.token}; Path=/; HttpOnly; SameSite=Strict"+("; Secure" if self.secure_cookie else ""))
        self.end_headers()
    def portal_get(self):
        r=self.route;m=self.session.pop("portal_flash","")
        if r=="/home":self.home(m)
        elif r=="/guide":self.guide()
        elif r=="/student-account":self.student_account(m)
        elif r in ("/me","/my-export","/my-tasks","/my-calendar","/my-plan"):
            if not self.student_guard():return
            if r=="/me":self.me(m)
            elif r=="/my-tasks":self.my_tasks(m)
            elif r=="/my-plan":self.my_plan()
            elif r=="/my-calendar":self.send_data(teaching.calendar(self.ctx.db,self.student_identity["student_id"]),ctype="text/calendar; charset=utf-8",attachment="我的课程课表.ics")
            else:
                rows=[{"课程":x["course_name"] or "原实验场次","课堂":x["title"],"开始时间":x["opened_at"],"状态":x["status"],"签到时间":x["recorded_at"],"签退时间":x["left_at"],"补签":x["makeup_state"]} for x in campus.personal(self.ctx.db,self.student_identity["student_id"])]
                self.send_data(smart.csv_rows(rows,["课程","课堂","开始时间","状态","签到时间","签退时间","补签"]),ctype="text/csv; charset=utf-8",attachment="个人场次考勤.csv")
        elif self.guarded():
            if r=="/action-center":self.action_center()
            elif r=="/courses":self.courses_page(m)
            elif r=="/schedule":self.schedule_page(m)
            elif r=="/accounts":self.accounts_page(m)
            elif r=="/notices":self.notices_page(m)
            elif r=="/leave":self.leave_page(m)
            elif r=="/system":self.system_page()
            elif r=="/lab":self.lab_page()
            elif r in ("/reconcile","/reconcile-export"):self.reconcile_page(export=r.endswith("export"))
            elif r=="/tasks":self.tasks_page(m)
            elif r=="/tasks-export":
                tid=int(self.query["id"]);rows=[{"学号":x["student_id"],"姓名":x["name"],"首次提交":x["first_at"],"最后提交":x["submitted_at"],"版本":x["revision"],"状态":self.task_status(x),"分数":x["score"],"反馈":x["feedback"]} for x in teaching.submissions(self.ctx.db,tid)]
                self.send_data(smart.csv_rows(rows,["学号","姓名","首次提交","最后提交","版本","状态","分数","反馈"]),ctype="text/csv; charset=utf-8",attachment=f"任务_{tid}_完成台账.csv")
            elif r=="/leave-export":
                rows=[{"课程":x["course_name"],"主题":x["topic"],"排课时间":x["start_at"],"学号":x["student_id"],"姓名":x["name"],"申请状态":x["state"],"申请原因":x["reason"],"教师意见":x["note"]} for x in campus.leaves(self.ctx.db)]
                self.send_data(smart.csv_rows(rows,["课程","主题","排课时间","学号","姓名","申请状态","申请原因","教师意见"]),ctype="text/csv; charset=utf-8",attachment="请假审批台账.csv")
    def portal_post(self,r,d):
        db=self.ctx.db
        if r=="/student-login":
            sid=d.get("sid","").strip();code=d.get("code","").strip()
            # A classroom Wi-Fi may share one NAT address for all 57 learners:
            # permit the class-sized burst, while limiting guesses per account.
            allowed = (1<=len(sid)<=30 and sid.isascii() and sid.isdecimal()
                       and self.ctx.permitted(("student-login",self.client_ip),120)
                       and self.ctx.permitted(("student-login-account",sid),8))
            who=campus.authenticate(db,sid,code) if allowed else None
            if who:
                self.token,self.session=self.ctx.activate(self.token,False,student=who)
                self.portal_redirect("/me","学生账户登录成功。")
            else:self.student_account("访问码无效、账户已停用或操作过于频繁。请确认访问的是教师发码时的同一个班级网站，而不是另一台电脑的离线副本。")
            return
        if r=="/task-submit":
            if not self.student_guard():return
            teaching.submit_task(db,int(d["tid"]),self.student_identity["student_id"],d["content"])
            self.portal_redirect("/my-tasks","任务提交成功，保留服务器时间与当前版本。")
            return
        if r=="/leave-apply":
            if not self.student_guard():return
            campus.apply_leave(db,self.student_identity["student_id"],int(d["mid"]),d["reason"])
            self.portal_redirect("/me","请假申请已提交，等待教师审批。")
            return
        if not self.guarded():return
        if r=="/course-create":
            cid=campus.create_course(db,d["code"],d["name"],d["term"],d["location"])
            self.portal_redirect(u("/courses",id=cid),"课程已建立；默认纳入原始名单全部学生，可调整选课。")
        elif r=="/course-enroll":
            import re
            campus.set_enrollment(db,int(d["id"]),re.split(r"[\s,，;；]+",d["members"].strip()))
            self.portal_redirect(u("/courses",id=d["id"]),"已更新未来课程名单，历史快照不变。")
        elif r=="/course-archive":
            campus.archive_course(db,int(d["id"]));self.portal_redirect("/courses","课程已归档，历史记录仍可查。")
        elif r=="/meeting-create":
            campus.create_meeting(db,int(d["cid"]),d["topic"],d["start"],d["end"],d["room"])
            self.portal_redirect("/schedule","排课已保存，可从课表直接发布签到。")
        elif r=="/meeting-cancel":
            campus.cancel_meeting(db,int(d["id"]));self.portal_redirect("/schedule","排课已取消。")
        elif r=="/account-batch":
            cid=int(d["cid"]) if d.get("cid") else None
            rows=teaching.issue_unopened(db,cid)
            if not rows:self.accounts_page("没有从未开通的学生。现有账户及停用账户均未改动。")
            else:self.send_data(smart.csv_rows(rows,["学号","姓名","访问码"]),ctype="text/csv; charset=utf-8",attachment="学生新开通访问码_私密仅一次.csv")
        elif r=="/task-create":
            tid=teaching.publish_task(db,int(d["cid"]),d["title"],d["instructions"],d["due"],d.get("allow_late")=="yes")
            self.portal_redirect(u("/tasks",id=tid),"教学任务已发布，名单快照已保存。")
        elif r=="/task-review":
            teaching.review_task(db,int(d["tid"]),d["sid"],d["feedback"],d.get("score"),expected_revision=int(d["revision"]))
            self.portal_redirect(u("/tasks",id=d["tid"]),"任务批阅完成，学生可查看本人反馈。")
        elif r=="/task-close":
            teaching.close_task(db,int(d["id"]));self.portal_redirect(u("/tasks",id=d["id"]),"任务已关闭提交，历史内容仍可查。")
        elif r=="/account-issue":
            sid=d["sid"];code=campus.issue_account(db,sid)
            # 只在本次响应展示；不会进入会话、URL、审计或数据库明文。
            self.accounts_page("访问码已生成，请单独安全交给学生。",issued=(sid,code))
        elif r=="/account-revoke":
            campus.revoke_account(db,d["sid"]);self.portal_redirect("/accounts","账户已停用，已有访问码和会话均失效。")
        elif r=="/notice-create":
            campus.publish_notice(db,d["title"],d["body"]);self.portal_redirect("/notices","公告已发布。")
        elif r=="/notice-withdraw":
            campus.withdraw_notice(db,int(d["id"]));self.portal_redirect("/notices","公告已撤回。")
        elif r=="/leave-review":
            if d.get("decision") not in ("approve","reject"):raise ValueError("请选择审核结论。")
            campus.review_leave(db,int(d["id"]),d["decision"]=="approve",d["note"]);self.portal_redirect("/leave","请假审批完成。")
    def home(self,message=""):
        if self.ctx.restricted and not self.session["teacher"] and not self.student_identity:
            out=head("班级智慧课堂","本班教学管理与学习服务。")+msg(message)
            out+='<div class="portal-hero"><div><span class="tagline">班级专属 · 教学服务</span><h2>每一次课堂，都有迹可循</h2><p>课堂签到、课程课表、教学任务、考勤分析以及智能复盘。通过班级账户验证后进入完整系统。</p><div class="row">'+link("学生登录","/student-account","primary")+link("教师登录","/teacher")+'</div></div><div class="hero-mark" aria-hidden="true"><span>课</span><span>堂</span><span>通</span></div></div>'
            out+='<h2>班级服务</h2><div class="portal-grid">'+''.join(tile(*v) for v in [("班级名单","仅登录班级成员可见","/class-roster","人"),("课堂签到","动态口令、位置和照片","/","签"),("我的行动计划","查看本人待办与课表","/my-plan","计"),("教学管理","教师工作台与考勤策略沙盘","/teacher","师"),("教学任务","提交作业及反馈","/my-tasks","作"),("使用指南","操作及隐私说明","/guide","问")])+'</div>'
            self.layout("班级智慧课堂",out);return
        ls=smart.lessons(self.ctx.db);active=[l for l in ls if l["phase"]!="已结束"]
        teacher=self.session["teacher"];student=self.student_identity
        label="教师工作空间" if teacher else (student["name"]+" · 学生工作空间" if student else "智慧课堂统一门户")
        out=head(label,"选择需要办理的业务，所有模块共用一个网站、一个数据库。")+msg(message)
        hero='<div class="portal-hero"><div><span class="tagline">课堂管理与学习服务</span><h2>每一次课堂，都有迹可循</h2><p>从课程计划、课堂验证，到签退、审批、反馈和学期数据归档。</p><div class="row">'+link("进入课堂签到","/","primary")+link("教学行动中心" if teacher else "我的行动计划","/action-center" if teacher else "/my-plan")+'</div></div><div class="hero-mark" aria-hidden="true"><span>课</span><span>堂</span><span>通</span></div></div>'
        out+=hero
        if teacher:
            s=campus.summary(self.ctx.db)
            out+='<div class="metrics">'+metric("在用课程",s["courses"],"课程管理")+metric("进行中考勤",s["active"],"实时监控")+metric("待审核补签",s["makeup"],"教师工作台")+metric("待审核请假",s["leave"],"请假中心")+'</div>'
            out+='<h2>教学管理</h2><div class="portal-grid">'+''.join(tile(*v) for v in [("教学行动中心","集中处理临近教学任务和待办","/action-center","办"),("课程管理","课程档案、选课名单","/courses","课"),("教学课表","排课、冲突检查、一键发布","/schedule","历"),("课堂工作台","签到、签退、反馈、补签","/teacher","签"),("学生账户","发放与停用个人访问码","/accounts","人"),("请假审批","申请处理及独立台账","/leave","审"),("教学公告","发布及撤回通知","/notices","告"),("教学任务","布置、提交、版本与反馈","/tasks","作"),("学期考勤对账","课程级对账、请假冲突与导出","/reconcile","账"),("策略沙盘与复盘","可解释参数实验、证据质量和矩阵","/lab","研"),("考勤洞察","趋势及人工关注清单","/insights","析"),("证据核验","拍照、距离、人工复核","/evidence","证"),("数据中心","考勤总表与数据库备份","/data","数"),("系统维护","数据库健康、功能验收","/system","设")])+'</div>'
        else:
            out+='<div class="metrics">'+metric("开放签到",len(active),"实时课堂")+metric("学生服务","3类","签到 · 课表 · 审批")+metric("运行模式","独立网站" if self.ctx.cloud else "离线","班级账户验证" if self.ctx.cloud else "无需网络依赖")+metric("账户状态","已登录" if student else "未登录")+'</div>'
            out+='<h2>快速办理</h2><div class="portal-grid">'+''.join(tile(*v) for v in [("课堂签到","口令、定位、照片、签退","/","签"),("我的行动计划","待签到、签退、作业与七天课表","/my-plan","计"),("学生个人中心","本人课表、考勤、请假与导出","/me","我"),("我的教学任务","提交作业、查看反馈与截止时间","/my-tasks","作"),("原实验签到","每日签到兼容入口","/daily","日"),("教师管理","课程、考勤与审批","/teacher","师"),("系统使用指南","启动、权限与演示说明","/guide","问")])+'</div>'
        act="".join(f'<div class="lessonitem"><div><b>{e(l["title"])}</b><br><small>{e(l["ends_at"])} 截止</small></div>{link("进入" if not teacher else "管理",u("/teacher" if teacher else "/",id=l["id"]))}</div>' for l in active[:8])
        ns=campus.notices(self.ctx.db)
        notices="".join(f'<div class="notice-list"><b>{e(n["title"])}</b><p class="preserve">{e(n["body"])}</p><small>{e(n["created_at"])}</small></div>' for n in ns[:4])
        out+='<div class="layout">'+card('<h2>进行中课堂</h2>'+(act or empty("暂时没有开放签到。教师发布场次后自动显示。")))+card('<h2>教学公告</h2>'+(notices or empty("暂无公告"))+ (link("管理公告","/notices") if teacher else ""))+'</div>'
        self.layout("统一门户",out)
    def action_center(self):
        self.route="/action-center";q=actions.teacher_queue(self.ctx.db)
        num=lambda k:sum(x["n"] for x in q[k])
        out=head("教学行动中心","按真实业务状态聚合待办，页面刷新即重新计算，无需重复登记或手工合并。")
        out+='<div class="metrics">'+metric("进行中签到",len(q["active"]),"尚在签到窗口")+metric("24小时内待发布",len(q["meetings"]),"未结束且尚未发布")+metric("审批待办",num("leaves")+num("makeup"),"请假与补签")+metric("核验与批阅",num("evidence")+num("tasks"),"记录数；不代表学生人数")+'</div>'
        def line(label,detail,href,button="处理"):
            return '<div class="lessonitem"><div><b>'+e(label)+'</b><br><small>'+e(detail)+'</small></div>'+link(button,href,"primary")+'</div>'
        def section(title,desc,rows):
            return card('<h2>'+e(title)+'</h2><p>'+e(desc)+'</p>'+("".join(rows) or empty("当前没有此类待办")))
        live=[line(x["title"],"签到截止 "+x["ends_at"],u("/teacher",id=x["id"]),"查看") for x in q["active"]]
        upcoming=[line(x["course"]+" · "+x["topic"],x["start_at"]+" · "+x["room"],u("/teacher",mid=x["id"]),"发布签到") for x in q["meetings"]]
        review=[line(x["topic"],f'请假待审核 {x["n"]} 条 · 计划时间 '+x["start_at"],"/leave") for x in q["leaves"]]+[line(x["title"],f'补签待审核 {x["n"]} 条',u("/teacher",id=x["id"])) for x in q["makeup"]]
        evidence_rows=[line(x["title"],f'证据待核验或需复核 {x["n"]} 条',u("/evidence",id=x["id"])) for x in q["evidence"]]
        task_rows=[line(x["title"],f'已提交未批阅 {x["n"]} 人次',u("/tasks",id=x["id"])) for x in q["tasks"]]
        out+='<div class="layout">'+section("当前课堂","按签到截止时间排序",live)+section("临近排课","未来24小时内开始、或当前正在进行；必须由教师确认发布",upcoming)+'</div>'
        out+='<div class="layout">'+section("审批工作","待审请假和补签保留独立状态",review)+section("证据复核","只展示待核验及需复核记录",evidence_rows)+'</div>'
        out+=section("教学任务批阅","闭卷或关闭提交的任务仍可处理已提交内容",task_rows)
        out+='<p class="muted">这里不自动批准、发布、修改出勤或按学生评分。各栏目数量为不同业务记录，不能相加后解释为独立人数。</p>'
        self.layout("教学行动中心",out)
    def my_plan(self):
        self.route="/my-plan";q=actions.student_plan(self.ctx.db,self.student_identity["student_id"])
        out=head("我的行动计划","仅显示本人的正式课程、未完成事项和未来七天课表。兼容练习场次请从课堂签到进入。")
        out+='<div class="metrics">'+metric("现在待签到",len(q["active"]),"有效窗口内")+metric("现在待签退",len(q["exits"]),"有效签退窗口")+metric("待提交任务",len(q["tasks"]),"包含允许迟交的任务")+metric("审批处理中",q["pending_leave"]+q["pending_makeup"],"请假 "+str(q["pending_leave"])+" · 补签 "+str(q["pending_makeup"]))+'</div>'
        def item(title,desc,href,button):
            return '<div class="lessonitem"><div><b>'+e(title)+'</b><br><small>'+e(desc)+'</small></div>'+link(button,href,"primary")+'</div>'
        course=[(x["ends_at"],x["id"],x["title"],"签到") for x in q["active"]]+[(x["ends_at"],x["id"],x["title"],"签退") for x in q["exits"]]
        rows=[item(x[2],x[3]+"截止 "+x[0],u("/",id=x[1]),x[3]) for x in sorted(course)]
        out+=card('<h2>正在办理 · 按结束时间排序</h2>'+("".join(rows) or empty("当前没有正式课程待签到或签退。")))
        tasks=[item(x["title"],x["course"]+" · "+x["timing"]+" · 截止 "+x["due_at"],"/my-tasks","查看任务") for x in q["tasks"]]
        meetings=[item(x["topic"],x["course"]+" · "+x["start_at"]+" · "+x["room"],"/me","查看课表") for x in q["meetings"]]
        out+='<div class="layout">'+card('<h2>作业截止时间线</h2><p>只列未提交且仍可提交的任务；不把已提交待批阅列成欠交。</p>'+("".join(tasks) or empty("没有待提交任务。")))+card('<h2>未来七天课表</h2>'+link("导出 ICS","/my-calendar")+("".join(meetings) or empty("七天内暂无安排。")))+'</div>'
        out+=card('<h2>审批进度</h2><p>待审核请假 '+str(q["pending_leave"])+' 条，待审核补签 '+str(q["pending_makeup"])+' 条。</p>'+link("查看本人申请及历史记录","/me"))
        self.layout("我的行动计划",out)
    def student_account(self,message=""):
        self.route="/student-account"
        if self.student_identity:
            self.portal_redirect("/me");return
        form=self.form("/student-login",f("学生学号","sid",extra='required maxlength="30" inputmode="numeric"')+f("学生访问码","code",kind="password",extra='required maxlength="128" autocomplete="current-password"')+b("登录个人中心"))
        mode_info=("<p><b>联机共享 · 服务器编号 "+e(self.ctx.instance_id)+"</b>。请确认浏览器网址及编号与教师发码时一致。</p>" if self.ctx.cloud else "<p><b>当前为单机离线版。</b>其他电脑生成的访问码在这里无效。跨设备请使用教师发布的统一 HTTPS 网址。</p>")
        self.layout("学生登录",head("学生账户登录","教师为名单中的学生单独开通访问码；只可访问本人资料。")+msg(message)+'<div class="layout">'+card('<h2>学生登录</h2>'+mode_info+form)+card('<h2>如何开通？</h2><p>请教师进入“学生账户”发放随机访问码。访问码仅首次展示；遗失时由教师重新发放，旧码和已有会话失效。</p>'+link("仍需原实验签到","/daily"))+'</div>')
    def me(self,message=""):
        self.route="/me";who=self.student_identity;sid=who["student_id"];db=self.ctx.db
        rows=campus.personal(db,sid);ended=[x for x in rows if x["ended"]];present=sum(x["status"] in ("准时","迟到","补签") for x in ended)
        meetings=campus.meetings(db,sid);leave=campus.leaves(db,sid)
        out=head(who["name"]+" 的个人中心","仅展示本账号对应的课程、课表、考勤与审批进度。")+msg(message)
        out+='<div class="metrics">'+metric("选修课程",len(campus.courses(db,sid=sid)))+metric("已结束场次",len(ended))+metric("个人出勤率",f'{present/len(ended)*100:.1f}%' if ended else "—","按原考勤口径")+metric("请假待审核",sum(x["state"]=="待审核" for x in leave))+'</div>'
        lines=""
        for m in meetings:
            state="已取消" if m["cancelled"] else ("已发布" if m["lesson_id"] else "计划排课")
            lines+=f'<div class="lessonitem"><div><b>{e(m["course_name"])} · {e(m["topic"])}</b><br><small>{e(m["start_at"])} 至 {e(m["end_at"][11:16])} · {e(m["room"])}</small></div><div>{status(state)} '+(link("签到",u("/",id=m["lesson_id"])) if m["lesson_id"] else "")+'</div></div>'
        out+=card('<h2>我的课程课表</h2>'+link("导出日历 ICS（未来课表）","/my-calendar")+link("查看我的教学任务","/my-tasks")+(lines or empty("尚未建立本人课程或排课。")))
        allowed=[(x["id"],x["course_name"]+" · "+x["topic"]+" · "+x["start_at"]) for x in meetings if not x["cancelled"] and not x["archived"] and x["end_at"]>campus.stamp() and x["id"] not in {v["meeting_id"] for v in leave}]
        req=self.form("/leave-apply",select("选择排课","mid",allowed)+textarea("请假原因","reason",extra="required minlength=3 maxlength=300",rows=3)+b("提交请假申请")) if allowed else empty("没有可新申请的未来或进行中排课。")
        out+='<div class="layout">'+card('<h2>提交请假</h2><p>独立审批台账，请假获批不会被伪记成实到，也不会自动删除缺勤。</p>'+req)+card('<h2>请假进度</h2>'+tbl(["排课","状态","审核意见"],[(v["topic"],v["state"],v["note"] or "") for v in leave]))+'</div>'
        out+=card('<h2>我的全部场次考勤</h2>'+link("导出个人 CSV","/my-export")+tbl(["课程","场次","状态","签到","签退","补签"],[(x["course_name"] or "未关联课程",x["title"],x["status"],x["recorded_at"] or "",x["left_at"] or "",x["makeup_state"] or "") for x in rows]))
        self.layout("学生个人中心",out)
    def courses_page(self,message=""):
        self.route="/courses";db=self.ctx.db;ls=campus.courses(db)
        form=self.form("/course-create",f("课程编号","code",extra="required maxlength=30",placeholder="MIS2026")+
                       f("课程名称","name",extra="required maxlength=80",placeholder="管理信息系统")+f("开课学期","term",value="2026-2027 第一学期",extra="required maxlength=30")+f("默认教室","location",extra="required maxlength=80")+b("创建课程"))
        lst="".join(f'<div class="lessonitem"><div><a href="{e(u("/courses",id=x["id"]))}">{e(x["name"])}</a><br><small>{e(x["code"])} · {e(x["term"])} · {x["size"]} 人 · {x["sessions"]} 场</small></div>{status("已归档" if x["archived"] else "在用")}</div>' for x in ls)
        out=head("课程管理","课程是排课、选课名单和后续考勤场次的归属单元。")+msg(message)+'<div class="layout">'+card('<h2>新增课程</h2>'+form)+card('<h2>课程档案</h2>'+(lst or empty("先创建第一门课程。")))+'</div>'
        c=next((x for x in ls if str(x["id"])==self.query.get("id",str(ls[0]["id"]) if ls else "")),None)
        if c:
            ids=campus.course_members(db,c["id"])
            out+=card('<h2>'+e(c["name"])+' · 课程名单</h2><p>'+str(len(ids))+' 名学生。修改只影响后续发布的场次；原始名单和历史快照保持不变。</p>'+tbl(["学号","姓名","账户"],[(x["student_id"],x["name"],x["account"]) for x in campus.roster(db) if x["student_id"] in ids]))
            if not c["archived"]:
                out+=card('<h2>调整选课名单</h2><p>从原始名单复制学号，使用换行、空格或逗号分隔。</p>'+self.form("/course-enroll",hid("id",c["id"])+textarea("选课学号","members","\n".join(ids),extra="required maxlength=5000",rows=6)+b("保存选课名单"))+link("去排课",u("/schedule",cid=c["id"]))+self.form("/course-archive",hid("id",c["id"])+b("归档课程（保留历史）","danger")))
            from core import connect
            with connect(db) as cx: lids=[r[0] for r in cx.execute("SELECT lesson_id FROM course_lessons WHERE course_id=? ORDER BY lesson_id DESC",(c["id"],))]
            reports=[smart.lesson_report(db,lid) for lid in lids];ended=[r for r in reports if r["phase"]=="已结束"];n=sum(r["total"] for r in ended);a=sum(r["present"] for r in ended)
            out+=card('<h2>课程考勤统计</h2><div class="metrics">'+metric("已结束",len(ended))+metric("应到人次",n)+metric("实到人次",a)+metric("综合出勤率",f'{100*a/n:.1f}%' if n else "—")+'</div>'+tbl(["场次","状态","应到","实到","出勤率"],[(r["title"],r["phase"],r["total"],r["present"],str(r["rate"])+"%") for r in reports]))
        self.layout("课程管理",out)
    def schedule_page(self,message=""):
        self.route="/schedule";db=self.ctx.db;cs=campus.courses(db,True);now=datetime.now().replace(second=0,microsecond=0)
        chosen=next((x for x in cs if str(x["id"])==self.query.get("cid")),cs[0] if cs else None)
        form=self.form("/meeting-create",select("课程","cid",[(x["id"],x["name"]) for x in cs],chosen["id"])+f("教学主题","topic",extra="required maxlength=80")+f("开始时间","start",now.isoformat(timespec="minutes"),"datetime-local")+f("结束时间","end",(now+timedelta(hours=1)).isoformat(timespec="minutes"),"datetime-local")+f("教室","room",chosen["location"],extra="required maxlength=80")+b("保存排课")) if chosen else empty("请先建立课程。")+link("创建课程","/courses")
        lines=""
        month=self.query.get("month",now.strftime("%Y-%m"))
        if month!="all":
            datetime.strptime(month,"%Y-%m")
        ms=[x for x in campus.meetings(db) if month=="all" or x["start_at"].startswith(month)]
        for m in ms:
            state="已取消" if m["cancelled"] else ("已发布" if m["lesson_id"] else "计划排课")
            action=link("打开场次",u("/teacher",id=m["lesson_id"])) if m["lesson_id"] else (link("发布签到",u("/teacher",mid=m["id"]),"primary")+self.form("/meeting-cancel",hid("id",m["id"])+b("取消排课","danger")) if not m["cancelled"] and not m["archived"] else "")
            lines+=f'<div class="meeting-item"><div class="meeting-date"><strong>{e(m["start_at"][8:10])}</strong><small>{e(m["start_at"][:7])}</small></div><div><b>{e(m["course_name"])} · {e(m["topic"])}</b><p>{e(m["start_at"][11:16])}–{e(m["end_at"][11:16])} · {e(m["room"])} {status(state)}</p></div><div>{action}</div></div>'
        filterform='<form method="get" action="/schedule"><div class="row">'+f("月份","month",month if month!="all" else now.strftime("%Y-%m"),"month")+b("筛选","secondary")+link("全部","/schedule?month=all")+'</div></form>'
        self.layout("教学课表",head("教学课表","先建立教学安排，可检查同一教室或课程的时间冲突，直接为排课发布签到。")+msg(message)+'<div class="layout">'+card('<h2>新增排课</h2>'+form)+card('<h2>教学安排</h2>'+filterform+(lines or empty("所选月份尚无排课。")))+'</div>')
    def accounts_page(self,message="",issued=None):
        self.route="/accounts";rs=campus.roster(self.ctx.db);query=self.query.get("q","")
        out=head("学生账户","高熵随机访问码只展示一次；数据库仅保存摘要，重新发放立即撤销旧会话。")+msg(message)
        mode_info=("<b>联机共享服务器 "+e(self.ctx.instance_id)+"</b>：请将同一个浏览器网址和访问码单独交付给学生。不同设备无需安装软件。" if self.ctx.cloud else "<b>单机离线模式：</b>此处生成的访问码只在当前电脑的数据库中有效，不能在其他电脑各自启动的离线版中登录。")
        out+=card("<h2>访问范围</h2><p>"+mode_info+"</p>"+(link("导入 / 管理班级名单","/roster-admin") if hasattr(self.server,"roster_root") else ""))
        if issued:out+=card('<h2>本次新发放访问码</h2><p>学号 '+e(issued[0])+'。请立即单独交付给该学生，不要公开投影或截图共享。</p><code class="access-code">'+e(issued[1])+'</code><p>离开页面后不可查询此码。请勿刷新重提交；遗失时重新发放。</p>',"secret-card")
        cs=campus.courses(self.ctx.db,True)
        batch=self.form("/account-batch",select("范围","cid",[("","全体登记学生")]+[(c["id"],c["name"]) for c in cs]).replace('<select name="cid" required>','<select name="cid">')+b("批量开通未开通账户并下载访问码"))
        out+=card('<h2>批量开通</h2><p>仅开通尚无账户记录的学生，既有账户与停用账户不变。下载CSV仅生成一次，包含私密凭证；请逐人安全分发，不得将完整文件公开。</p>'+batch)
        lst=""
        for x in rs:
            if query and query not in x["student_id"] and query not in x["name"]:continue
            sid=x["student_id"]
            lst+=f'<div class="lessonitem"><div><b>{e(x["name"])}</b><br><small>{e(sid)} · {status(x["account"])}</small></div><div>'+self.form("/account-issue",hid("sid",sid)+b("发放 / 重置","secondary"))+(self.form("/account-revoke",hid("sid",sid)+b("停用","danger")) if x["account"]=="已启用" else "")+'</div></div>'
        out+=card('<form method="get" action="/accounts"><div class="row">'+f("检索名单","q",query,extra="maxlength=80")+b("筛选","secondary")+'</div></form>'+(lst or empty("没有匹配学生")))
        self.layout("学生账户",out)
    def notices_page(self,message=""):
        self.route="/notices";out=head("教学公告","公告在统一门户可见；仅用于课程公共通知，禁止发布个人信息与口令。")+msg(message)
        out+=card('<h2>发布教学通知</h2>'+self.form("/notice-create",f("公告标题","title",extra="required maxlength=80")+textarea("内容","body")+b("发布公告")))
        for n in campus.notices(self.ctx.db,True):
            out+=card('<h2>'+e(n["title"])+' '+status("已发布" if n["active"] else "已撤回")+'</h2><p class="preserve">'+e(n["body"])+'</p><p>'+e(n["created_at"])+'</p>'+(self.form("/notice-withdraw",hid("id",n["id"])+b("撤回公告","danger")) if n["active"] else ""))
        self.layout("教学公告",out)
    def leave_page(self,message=""):
        self.route="/leave";ls=campus.leaves(self.ctx.db)
        out=head("请假审批","请假单与课表、个人账户关联。批准请假只记录行政审批结果，不伪造真实出勤或更改既有统计口径。")+msg(message)+link("导出审批台账","/leave-export")
        for x in ls:
            form=self.form("/leave-review",hid("id",x["id"])+textarea("审核意见","note",extra="required minlength=2 maxlength=200",rows=2)+'<button class="primary" name="decision" value="approve">批准</button><button class="danger" name="decision" value="reject">驳回</button>') if x["state"]=="待审核" else "<p>审核意见："+e(x["note"])+"</p>"
            out+=card('<h2>'+e(x["name"])+' · '+e(x["course_name"])+' '+status(x["state"])+'</h2><p>'+e(x["student_id"])+' · '+e(x["topic"])+' · '+e(x["start_at"])+'</p><p class="preserve">'+e(x["reason"])+'</p>'+("<p>该排课已取消。</p>" if x["cancelled"] else "")+form)
        if not ls:out+=card(empty("暂无请假申请"))
        self.layout("请假审批",out)
    def system_page(self):
        d=campus.diagnostics(self.ctx.db);s=campus.summary(self.ctx.db)
        self.layout("系统维护",head("系统维护与验收","实时数据库检查和安全边界；保留原作业与增强功能。")+
          '<div class="metrics">'+metric("数据库检查","正常" if d["integrity"]=="ok" else "异常")+metric("外键异常",d["foreign"])+metric("业务数据表",d["schema"])+metric("已开通账户",s["accounts"])+'</div>'+
          card('<h2>运行信息</h2>'+tbl(["检查","当前状态"],[("数据库完整性",d["integrity"]),("数据库大小",str(d["bytes"])+" 字节"),("运行模式","虚构演示" if self.ctx.demo else ("正式云端" if self.ctx.cloud else "正式本地")),("网络范围","HTTPS独立部署" if self.ctx.cloud else ("局域网演示" if self.ctx.lan else "本机回环")),("未发布排课",s["meetings"])])+link("备份与报表","/data")+link("操作审计","/audit"))+
          card('<h2>现场验收</h2><p>自动测试记录和测试命令在项目内，不能替代 Windows 实机、Streamlit 界面及手机定位相机测试。</p>'+link("打开使用指南","/guide")))
    def reconcile_page(self,export=False):
        self.route="/reconcile";db=self.ctx.db;cs=campus.courses(db);now=datetime.now()
        if not cs:
            self.layout("学期考勤对账",head("学期考勤对账","按课程与日期范围核对历史已结束场次。")+card(empty("先创建课程并发布关联场次。")+link("课程管理","/courses")));return
        cid=int(self.query.get("cid",cs[0]["id"]))
        start=self.query.get("start",(now-timedelta(days=180)).date().isoformat());end=self.query.get("end",now.date().isoformat())
        r=teaching.reconcile(db,cid,start,end)
        fields=["学号","姓名","应到","实到","准时","迟到","补签","批准请假且缺勤","待审请假且缺勤","其他缺勤","签到与批准请假并存","签退应参与","已签退","原始出勤率","调整后应到","请假调整参考率"]
        if export:
            self.send_data(smart.csv_rows(r["rows"],fields),ctype="text/csv; charset=utf-8",attachment=f"课程_{cid}_{start}_{end}_考勤对账.csv");return
        form='<form method="get" action="/reconcile">'+select("课程","cid",[(c["id"],c["name"]+" · "+c["term"]) for c in cs],cid)+'<div class="row">'+f("起始日期","start",start,"date")+f("结束日期","end",end,"date")+b("生成对账")+'</div></form>'
        t=r["total"]
        out=head("学期考勤对账","期末按课程、实际场次创建日期筛选，仅统计已结束场次。请假不伪记到课，同时提供可复核参考口径。")+card(form+link("导出完整课程对账 CSV",u("/reconcile-export",cid=cid,start=start,end=end)))
        out+='<div class="metrics">'+metric("已结束场次",r["sessions"])+metric("原始出勤率",t["原始出勤率"],"实到 / 原应到")+metric("批准请假未到",t["批准请假且缺勤"],"独立核算")+metric("请假调整参考率",t["请假调整参考率"],"非官方成绩规则")+'</div>'
        out+=card('<h2>核对摘要</h2>'+tbl(["指标","人次"],[(x,t[x]) for x in ("应到","实到","准时","迟到","补签","批准请假且缺勤","待审请假且缺勤","其他缺勤","签到与批准请假并存","调整后应到","签退应参与","已签退")])+'<p>原始口径保持不变；参考口径只从应到分母扣除已批准请假且缺勤的场次。已签到但同时批准请假是待人工核对的并存情况，不扣减分母。待审请假与其他缺勤分列；签退统计只纳入已经结束的签退窗口。不会自动生成学生成绩。</p>')
        out+=card('<h2>逐学生对账明细</h2>'+tbl(fields,[[x.get(k,"") for k in fields] for x in r["rows"]]))
        self.layout("学期考勤对账",out)
    @staticmethod
    def task_status(x):
        if not x["submitted_at"]:return "未提交"
        return ("已批阅" if x["reviewed_at"] else "待批阅")+(" · 迟交" if x["submitted_at"]>x["due_at"] else " · 按时")
    def tasks_page(self,message=""):
        self.route="/tasks";db=self.ctx.db;cs=campus.courses(db,True);ts=teaching.tasks(db)
        form=self.form("/task-create",select("归属课程","cid",[(c["id"],c["name"]) for c in cs])+f("任务标题","title",extra="required maxlength=80")+textarea("任务说明","instructions",extra="required minlength=3 maxlength=2500",rows=4)+f("截止时间","due",(datetime.now()+timedelta(days=2)).isoformat(timespec="minutes"),"datetime-local")+'<label class="consent"><input type="checkbox" name="allow_late" value="yes">允许迟交（明确标记迟交）</label>'+b("发布教学任务")) if cs else empty("先建立课程。")+link("课程管理","/courses")
        listing="".join(f'<div class="lessonitem"><div><a href="{e(u("/tasks",id=t["id"]))}">{e(t["title"])}</a><br><small>{e(t["course_name"])} · {t["submitted"]}/{t["expected"]} 已交 · {t["reviewed"]} 已批</small></div>{status("已关闭" if t["closed"] else "开放提交")}</div>' for t in ts)
        out=head("教学任务","发布课程文本作业或课堂任务，发布时保存名单快照；记录提交版本、截止时间、迟交及教师反馈。")+msg(message)+'<div class="layout">'+card('<h2>发布任务</h2>'+form)+card('<h2>任务清单</h2>'+(listing or empty("尚无任务")))+'</div>'
        t=next((x for x in ts if str(x["id"])==self.query.get("id",str(ts[0]["id"]) if ts else "")),None)
        if t:
            out+=card('<h2>'+e(t["title"])+'</h2><p class="preserve">'+e(t["instructions"])+'</p><p>截止 '+e(t["due_at"])+' · '+("允许迟交" if t["allow_late"] else "不允许迟交")+' · '+str(t["submitted"])+'/'+str(t["expected"])+' 已提交</p>'+link("导出任务台账",u("/tasks-export",id=t["id"]))+(self.form("/task-close",hid("id",t["id"])+b("关闭提交","danger")) if not t["closed"] else ""))
            rows=teaching.submissions(db,t["id"])
            out+=card('<h2>全名单提交情况</h2>'+tbl(["学号","姓名","状态","最后提交","版本","分数"],[(x["student_id"],x["name"],self.task_status(x),x["submitted_at"] or "",x["revision"] or "",x["score"] if x["score"] is not None else "") for x in rows]))
            for x in rows:
                if not x["submitted_at"]:continue
                content='<h2>'+e(x["name"])+' · '+e(x["student_id"])+'</h2><p>'+e(self.task_status(x))+' · 第 '+str(x["revision"])+' 版</p><div class="work-content preserve">'+e(x["content"])+'</div>'
                if x["reviewed_at"]:content+='<p class="preserve">教师反馈：'+e(x["feedback"])+'</p><p>分数：'+e(x["score"] if x["score"] is not None else "未评分")+'</p>'
                else:content+=self.form("/task-review",hid("tid",t["id"])+hid("sid",x["student_id"])+hid("revision",x["revision"])+textarea("反馈意见","feedback",extra="required minlength=2 maxlength=1000",rows=3)+f("参考分数（可空）","score",kind="number",extra="min=0 max=100 step=0.1")+b("确认批阅"))
                out+=card(content)
        self.layout("教学任务",out)
    def my_tasks(self,message=""):
        self.route="/my-tasks";db=self.ctx.db;sid=self.student_identity["student_id"];ts=teaching.tasks(db,sid)
        out=head("我的教学任务","仅展示本人发布时进入名单的任务，文本提交与反馈在本地持久化。")+msg(message)
        for t in ts:
            x=teaching.submissions(db,t["id"],sid)[0]
            outbody='<h2>'+e(t["course_name"])+' · '+e(t["title"])+'</h2><p class="preserve">'+e(t["instructions"])+'</p><p>截止 '+e(t["due_at"])+' · '+("允许迟交" if t["allow_late"] else "不允许迟交")+' · '+e(self.task_status(x))+'</p>'
            if x["submitted_at"]:outbody+='<p>第 '+str(x["revision"])+' 版 · '+e(x["submitted_at"])+'</p>'
            if x["reviewed_at"]:
                outbody+='<div class="work-content preserve">'+e(x["content"])+'</div><p class="preserve">教师反馈：'+e(x["feedback"])+'</p><p>分数：'+e(x["score"] if x["score"] is not None else "未评分")+'</p>'
            elif not t["closed"] and (campus.stamp()<=t["due_at"] or t["allow_late"]):
                outbody+=self.form("/task-submit",hid("tid",t["id"])+textarea("任务提交（文本）","content",x["content"] or "",extra="required minlength=2 maxlength=4000",rows=6)+b("保存当前提交"))
            else:outbody+=('<div class="work-content preserve">'+e(x["content"])+'</div>' if x["submitted_at"] else "")+empty("已截止或关闭，不再接受提交。")
            out+=card(outbody)
        if not ts:out+=card(empty("目前没有分配至本人名单的教学任务。"))
        self.layout("我的教学任务",out)
    def lab_page(self):
        self.route="/lab";db=self.ctx.db;ls=smart.lessons(db)
        out=head("考勤策略沙盘与课堂复盘","只读分析工作台。检验定位阈值的历史敏感性，识别证据与教学流程中的待办。")
        if not ls:
            self.layout("策略沙盘",out+card(empty("先发布并完成课堂签到，即可在此查看实际记录。")+link("教师工作台","/teacher")));return
        geo_ls=[l for l in ls if evidence.policy(db,l["id"])["mode"] in ("geo","both")]
        default=geo_ls[0] if geo_ls else ls[0]
        lid=int(self.query.get("id",default["id"]));l=next((x for x in ls if x["id"]==lid),None)
        if not l:raise ValueError("场次不存在。")
        p=evidence.policy(db,lid)
        radius=self.query.get("radius",str(p["radius"] or 100));accuracy=self.query.get("accuracy",str(p["max_accuracy"] or 60));target=self.query.get("target","90")
        d=lab.sandbox(db,lid,radius,accuracy,target)
        selector='<form method="get" action="/lab">'+select("选择场次","id",[(x["id"],x["title"]+" · "+x["phase"]) for x in ls],lid)+'<div class="row">'+f("假设半径（米）","radius",radius,"number","required min=20 max=1000 step=any")+f("假设精度上限（米）","accuracy",accuracy,"number","required min=5 max=500 step=any")+f("目标确定留存（%）","target",target,"number","required min=50 max=100 step=1")+'</div>'+b("运行策略沙盘")+'</form>'
        x=d["current"];r=lab.review(db,lid);report=r["report"]
        out+=card('<h2>位置规则敏感性实验</h2><p>原规则：'+e(evidence.MODES[p["mode"]])+(' · 半径 '+e(p["radius"])+' 米；精度上限 '+e(p["max_accuracy"])+' 米' if p["radius"] is not None else '')+'</p>'+selector+'<p class="muted">仅使用已通过签到保存的距离 d 与精度 a（0.1 米舍入）。检验 d+a ≤ R、a ≤ A；边界考虑舍入误差，不回推原始坐标，也不修改任何签到。样本存在选择偏差，不能估计全体学生通过率、误拒率或定位作弊率。</p>')
        out+='<div class="metrics">'+metric("有效历史样本",x["n"],"已通过定位的记录")+metric("确定符合",x["yes"],"假设新规则")+metric("边界不确定",x["uncertain"],"舍入影响")+metric("确定不符",x["no"],"假设新规则")+'</div>'
        if d["n"]:
            bars=""
            for v in d["candidates"]:
                n=v["n"]
                bars+=f'<div class="scenario-row"><b>{e(v["radius"])} m</b><div class="stackbar"><i style="width:{v["yes"]/n*100:.3f}%;background:#168e76"></i><i style="width:{v["uncertain"]/n*100:.3f}%;background:#d3a43d"></i><i style="width:{v["no"]/n*100:.3f}%;background:#bb625c"></i></div><small>{v["yes"]}/{n} 确定符合</small></div>'
            rec=("在给定精度限制下，为使至少 "+e(d["target"])+"% 已通过历史样本确定符合，计算的最小整数半径为 "+str(d["recommend"])+" 米。需教师结合教室实际范围与误差风险判断，不自动应用。") if d["recommend"] else "给定精度限制和目标留存下，没有满足条件的半径。检查采集质量与参数，勿自动放宽规则。"
            out+=card('<h2>多半径对比</h2><p>绿色确定符合；黄色边界不确定；红色确定不符。</p>'+bars+'<h3>目标留存求解</h3><p>'+rec+'</p>')
        else:out+=card(empty("此场次没有已通过定位的历史样本。无样本时不生成建议或虚构通过率。"))
        ex=r["exit"];pulse=r["pulse"]
        out+=card('<h2>课堂流程复盘</h2><div class="metrics">'+metric("应到",report["total"])+metric("实到",report["present"],"含补签")+metric("签退",str(ex["count"])+"/"+str(ex["total"]) if ex else "未开","独立于反馈")+metric("反馈人数",str(pulse["n"])+"/"+str(report["present"]) if pulse else "未开","已签到者限答一次")+'</div><p>批准请假 '+str(r["approved_leave"])+' 人（单独台账，未计为实到）。'+(' 反馈平均 '+e(pulse["avg"])+' / 5 分。' if pulse and pulse["avg"] is not None else '')+' 签到至签退不证明全程在场。反馈和签退不是互相包含的漏斗。</p>')
        actions="".join(f'<div class="lessonitem"><div><b>{e(label)}</b>'+(' · '+str(n)+' 条' if n is not None else '')+'</div>'+link("去处理",u("/"+path,id=lid))+'</div>' for label,n,path in r["actions"])
        out+=card('<h2>人工处理建议</h2>'+(actions or empty("当前未发现这些规则下的待办。不得将此结果等同无缺勤或无风险。")))
        cid=self.query.get("cid","")
        cs=campus.courses(db)
        if cid and not any(str(c["id"])==cid for c in cs):raise ValueError("课程不存在。")
        cols,students=lab.matrix(db,int(cid) if cid else None)
        form='<form method="get" action="/lab">'+hid("id",lid)+hid("radius",radius)+hid("accuracy",accuracy)+hid("target",target)+select("矩阵课程筛选","cid",[("","全部场次")]+[(c["id"],c["name"]) for c in cs],cid)+b("更新矩阵","secondary")+'</form>'
        # 空课程选项需要允许空值，取消 required。
        form=form.replace('<select name="cid" required>','<select name="cid">')
        cells={"准时":("准","green"),"迟到":("迟","amber"),"补签":("补","blue"),"缺勤":("缺","red")}
        tablehtml=""
        if students:
            tablehtml='<div class="table-wrap"><table><thead><tr><th>学生</th>'+''.join(f'<th title="{e(v["title"])}">#{v["id"]}<br>{e(v["opened_at"][5:10])}</th>' for v in cols)+'</tr></thead><tbody>'
            for student in students:
                tablehtml+='<tr><td>'+e(student["name"])+'<br><small>'+e(student["sid"])+'</small></td>'
                for v in cols:
                    state=student["states"].get(v["id"]);abbr,color=cells.get(state,("—","gray"))
                    tablehtml+=f'<td><span class="matrix-cell {color}" title="{e(state or "不在场次名单")}">{abbr}</span></td>'
                tablehtml+='</tr>'
            tablehtml+='</tbody></table></div>'
        out+=card('<h2>个人场次状态矩阵</h2><p>最近最多6个已结束场次。准=准时，迟=迟到，补=补签，缺=缺勤，—=不在当时名单。仅教师可见，按学号排序，不按所谓风险等级排名。</p>'+form+(tablehtml or empty("没有符合条件的已结束场次。")))
        self.layout("策略沙盘与复盘",out)
    def guide(self):
        out=head("使用指南","一键启动统一门户，无需切换多个服务。")
        out+=card('<h2>教师端流程</h2><ol><li>使用桌面控制台或启动终端显示的教师口令登录。</li><li>建立课程、调整名单并排课。</li><li>给学生单独发放私人访问码，在课表中发布考勤。</li><li>组织签到、签退与反馈，在审批中心处理请假和补签。</li><li>查看洞察、下载报表、备份数据库。</li></ol>'+link("教师工作台","/teacher"))
        out+=card('<h2>学生端流程</h2><ol><li>使用学号和访问码登录个人中心。</li><li>从课表进入已发布场次，按要求完成口令、位置或照片签到。</li><li>查询个人记录、请假及审批结果。</li></ol>'+link("学生登录","/student-account"))
        out+=card('<h2>运行与安全边界</h2><p>本机版默认只绑定本机；局域网演示使用虚构名单；独立网站版由 HTTPS 反向代理提供服务且真实名单需登录。真实手机定位、摄像头预览通常需要浏览器信任的 HTTPS。教师审核证据；不使用人脸识别、活体识别或反定位伪造技术。本地兼容旧实验签到仍只验证姓名、学号和口令，不等同账户认证；独立网站所有学生操作均需本人账户登录。</p>')
        self.layout("使用指南",out)

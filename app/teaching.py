"""面向现实教学流程的批量开户、考勤对账、教学任务、课表日历导出。"""
from __future__ import annotations
from datetime import datetime,date,timezone
import secrets, hashlib
from core import connect
import campus

def init(db):
    with connect(db) as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS tasks(
            id INTEGER PRIMARY KEY, course_id INTEGER NOT NULL REFERENCES courses(id),
            title TEXT NOT NULL, instructions TEXT NOT NULL, created_at TEXT NOT NULL,
            due_at TEXT NOT NULL, allow_late INTEGER NOT NULL DEFAULT 0 CHECK(allow_late IN(0,1)),
            closed INTEGER NOT NULL DEFAULT 0 CHECK(closed IN(0,1)));
        CREATE TABLE IF NOT EXISTS task_roster(
            task_id INTEGER NOT NULL REFERENCES tasks(id),student_id TEXT NOT NULL REFERENCES students(student_id),
            PRIMARY KEY(task_id,student_id));
        CREATE TABLE IF NOT EXISTS task_submissions(
            task_id INTEGER NOT NULL,student_id TEXT NOT NULL,content TEXT NOT NULL,
            first_at TEXT NOT NULL,submitted_at TEXT NOT NULL,revision INTEGER NOT NULL DEFAULT 1,
            reviewed_at TEXT,feedback TEXT,score REAL CHECK(score IS NULL OR score BETWEEN 0 AND 100),
            PRIMARY KEY(task_id,student_id), FOREIGN KEY(task_id,student_id) REFERENCES task_roster(task_id,student_id));
        """)

def issue_unopened(db,cid=None):
    """批量仅创建从未开通的账号，不重置现有或停用的账户。
    返回一次性凭证供教师安全交付，数据库与审计不保存明文。
    """
    with connect(db) as c:
        c.execute("BEGIN IMMEDIATE")
        if cid and not c.execute("SELECT 1 FROM courses WHERE id=? AND archived=0",(cid,)).fetchone():raise ValueError("课程不存在或已归档。")
        rows=c.execute("""SELECT s.student_id,s.name FROM students s LEFT JOIN student_accounts a USING(student_id)
            WHERE a.student_id IS NULL AND (? IS NULL OR EXISTS(SELECT 1 FROM course_students cs WHERE cs.course_id=? AND cs.student_id=s.student_id))
            ORDER BY s.student_id""",(cid,cid)).fetchall()
        result=[]
        for r in rows:
            code="CC-"+secrets.token_urlsafe(18);sid=r["student_id"]
            c.execute("INSERT INTO student_accounts(student_id,digest) VALUES(?,?)",(sid,campus.credential_digest(sid,code)))
            result.append({"学号":sid,"姓名":r["name"],"访问码":code})
        if result:campus.audit(c,"批量开通学生账户",f"新开通 {len(result)} 人；既有账户及停用账户不改动")
        return result

def reconcile(db,cid,start,end,now=None):
    """按实际签到场次创建日期筛选，仅结束场次，原始与请假调整口径并列。
    已批准请假且无到课才是可扣减的分母；有签到又有批准请假提示核对。
    """
    a=date.fromisoformat(start);b=date.fromisoformat(end)
    if a>b:raise ValueError("开始日期不能晚于结束日期。")
    now=campus.stamp(now)
    with connect(db) as c:
        course=c.execute("SELECT name,code FROM courses WHERE id=?",(cid,)).fetchone()
        if not course:raise ValueError("课程不存在。")
        rows=c.execute("""SELECT lr.student_id,s.name,l.id,att.state,lv.state AS leave_state,
                CASE WHEN ew.ends_at<=? THEN 1 ELSE 0 END AS exit_closed,
                CASE WHEN so.student_id IS NOT NULL THEN 1 ELSE 0 END AS signed_out
                FROM course_lessons cl JOIN lessons l ON l.id=cl.lesson_id
                JOIN lesson_roster lr ON lr.lesson_id=l.id JOIN students s ON s.student_id=lr.student_id
                LEFT JOIN lesson_checkins att ON att.lesson_id=l.id AND att.student_id=lr.student_id
                LEFT JOIN meetings m ON m.lesson_id=l.id
                LEFT JOIN leave_requests lv ON lv.meeting_id=m.id AND lv.student_id=lr.student_id
                LEFT JOIN exit_windows ew ON ew.lesson_id=l.id
                LEFT JOIN signouts so ON so.lesson_id=l.id AND so.student_id=lr.student_id
                WHERE cl.course_id=? AND substr(l.opened_at,1,10) BETWEEN ? AND ?
                AND (l.closed_at IS NOT NULL OR l.ends_at<=?) ORDER BY lr.student_id,l.id""",(now,cid,a.isoformat(),b.isoformat(),now)).fetchall()
    fields=("应到","实到","准时","迟到","补签","批准请假且缺勤","待审请假且缺勤","其他缺勤","签到与批准请假并存","签退应参与","已签退")
    def zero():return dict.fromkeys(fields,0)
    per={};ids=set()
    for r in rows:
        ids.add(r["id"]);x=per.setdefault(r["student_id"],{"学号":r["student_id"],"姓名":r["name"],**zero()})
        x["应到"]+=1
        if r["state"]:
            x["实到"]+=1;x[r["state"]]+=1
            if r["leave_state"]=="已通过":x["签到与批准请假并存"]+=1
            if r["exit_closed"]:
                x["签退应参与"]+=1;x["已签退"]+=r["signed_out"]
        elif r["leave_state"]=="已通过":x["批准请假且缺勤"]+=1
        elif r["leave_state"]=="待审核":x["待审请假且缺勤"]+=1
        else:x["其他缺勤"]+=1
    def rates(x):
        x["原始出勤率"]=f'{100*x["实到"]/x["应到"]:.1f}%' if x["应到"] else "—"
        n=x["应到"]-x["批准请假且缺勤"];x["调整后应到"]=n
        x["请假调整参考率"]=f'{100*x["实到"]/n:.1f}%' if n else "—"
        return x
    total=zero()
    for x in per.values():
        for k in fields:total[k]+=x[k]
    return {"course":dict(course),"sessions":len(ids),"rows":[rates(x) for x in per.values()],"total":rates(total),"start":a.isoformat(),"end":b.isoformat()}

def publish_task(db,cid,title,instructions,due,allow_late=False,now=None):
    now=now or datetime.now();title=campus.clean(title,"任务标题",80);instructions=campus.clean(instructions,"任务说明",2500,3)
    due=campus.parse_dt(due)
    if due<=now:raise ValueError("截止时间必须晚于当前时间。")
    with connect(db) as c:
        c.execute("BEGIN IMMEDIATE")
        if not c.execute("SELECT 1 FROM courses WHERE id=? AND archived=0",(cid,)).fetchone():raise ValueError("课程不存在或已归档。")
        if not c.execute("SELECT 1 FROM course_students WHERE course_id=?",(cid,)).fetchone():raise ValueError("课程名单为空。")
        tid=c.execute("INSERT INTO tasks(course_id,title,instructions,created_at,due_at,allow_late) VALUES(?,?,?,?,?,?)",(cid,title,instructions,campus.stamp(now),campus.stamp(due),int(bool(allow_late)))).lastrowid
        c.execute("INSERT INTO task_roster SELECT ?,student_id FROM course_students WHERE course_id=?",(tid,cid))
        campus.audit(c,"发布教学任务",f"任务 #{tid} · "+title)
        return tid

def tasks(db,sid=None):
    with connect(db) as c:return [dict(r) for r in c.execute("""SELECT t.*,c.name AS course_name,
        (SELECT COUNT(*) FROM task_roster tr WHERE tr.task_id=t.id) AS expected,
        (SELECT COUNT(*) FROM task_submissions ts WHERE ts.task_id=t.id) AS submitted,
        (SELECT COUNT(*) FROM task_submissions ts WHERE ts.task_id=t.id AND ts.reviewed_at IS NOT NULL) AS reviewed
        FROM tasks t JOIN courses c ON c.id=t.course_id WHERE ? IS NULL OR EXISTS(SELECT 1 FROM task_roster tr WHERE tr.task_id=t.id AND tr.student_id=?)
        ORDER BY t.id DESC""",(sid,sid))]

def submit_task(db,tid,sid,content,now=None):
    now=now or datetime.now();ts=campus.stamp(now);content=campus.clean(content,"提交内容",4000,2)
    with connect(db) as c:
        c.execute("BEGIN IMMEDIATE")
        task=c.execute("""SELECT t.* FROM tasks t JOIN task_roster r ON t.id=r.task_id WHERE t.id=? AND r.student_id=?""",(tid,sid)).fetchone()
        if not task:raise ValueError("任务不在本人名单内。")
        if task["closed"] or (ts>task["due_at"] and not task["allow_late"]):raise ValueError("任务已关闭或超过截止时间。")
        prev=c.execute("SELECT reviewed_at FROM task_submissions WHERE task_id=? AND student_id=?",(tid,sid)).fetchone()
        if prev and prev["reviewed_at"]:raise ValueError("教师已批阅，不能覆盖已批阅版本。")
        if prev:c.execute("UPDATE task_submissions SET content=?,submitted_at=?,revision=revision+1 WHERE task_id=? AND student_id=?",(content,ts,tid,sid))
        else:c.execute("INSERT INTO task_submissions(task_id,student_id,content,first_at,submitted_at) VALUES(?,?,?,?,?)",(tid,sid,content,ts,ts))
        campus.audit(c,"提交教学任务",f"任务 #{tid} · "+("修改" if prev else "首次提交"),sid=sid)

def submissions(db,tid,sid=None):
    with connect(db) as c:return [dict(r) for r in c.execute("""SELECT r.student_id,s.name,t.due_at,x.content,x.first_at,x.submitted_at,x.revision,x.reviewed_at,x.feedback,x.score
        FROM task_roster r JOIN students s USING(student_id) JOIN tasks t ON t.id=r.task_id
        LEFT JOIN task_submissions x ON x.task_id=r.task_id AND x.student_id=r.student_id
        WHERE r.task_id=? AND (? IS NULL OR r.student_id=?) ORDER BY r.student_id""",(tid,sid,sid))]

def review_task(db,tid,sid,feedback,score=None,now=None,expected_revision=None):
    feedback=campus.clean(feedback,"反馈意见",1000,2)
    if score not in (None,""):
        import math
        score=float(score)
        if not math.isfinite(score) or not 0<=score<=100:raise ValueError("分数须为0–100。")
    else:score=None
    with connect(db) as c:
        c.execute("BEGIN IMMEDIATE")
        row=c.execute("SELECT reviewed_at,revision FROM task_submissions WHERE task_id=? AND student_id=?",(tid,sid)).fetchone()
        if not row or row["reviewed_at"]:raise ValueError("未提交或已完成批阅。")
        if expected_revision is not None and row["revision"]!=int(expected_revision):raise ValueError("学生版本已更新，请刷新页面再批阅。")
        c.execute("UPDATE task_submissions SET feedback=?,score=?,reviewed_at=? WHERE task_id=? AND student_id=?",(feedback,score,campus.stamp(now),tid,sid))
        campus.audit(c,"批阅教学任务",f"任务 #{tid} · 已批阅",sid=sid)

def close_task(db,tid):
    with connect(db) as c:
        if c.execute("UPDATE tasks SET closed=1 WHERE id=? AND closed=0",(tid,)).rowcount!=1:raise ValueError("任务不存在或已停止提交。")
        campus.audit(c,"关闭教学任务",f"任务 #{tid} · 停止提交")

def ical_escape(value):
    return str(value).replace("\\","\\\\").replace("\r\n","\n").replace("\r","\n").replace("\n","\\n").replace(";","\\;").replace(",","\\,")

def fold_line(line):
    # 按 UTF-8 字节数折行，续行前缀一个空格，不切断多字节字符。
    chunks=[];s="";limit=75
    for ch in line:
        if len((s+ch).encode("utf-8"))>limit:
            chunks.append(s);s=" "+ch
        else:s+=ch
    chunks.append(s);return "\r\n".join(chunks)

def calendar(db,sid,now=None):
    now=now or datetime.now();stamp=now.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines=["BEGIN:VCALENDAR","VERSION:2.0","PRODID:-//ClassroomPro//Course Calendar//ZH","CALSCALE:GREGORIAN"]
    for m in campus.meetings(db,sid):
        if m["cancelled"] or m["archived"] or m["end_at"]<=campus.stamp(now):continue
        fmt=lambda s:datetime.fromisoformat(s).strftime("%Y%m%dT%H%M%S")
        # DB path hash provides local-instance separation without including any student identifier.
        instance=hashlib.sha256(str(db).encode()).hexdigest()[:16]
        lines.extend(["BEGIN:VEVENT",f"UID:{instance}-{m['id']}@classroompro.local",f"DTSTAMP:{stamp}",
            f"DTSTART:{fmt(m['start_at'])}",f"DTEND:{fmt(m['end_at'])}","SUMMARY:"+ical_escape(m["course_name"]+" · "+m["topic"]),
            "LOCATION:"+ical_escape(m["room"]),"DESCRIPTION:"+ical_escape("课堂通课表导出；采用课表所在本地时间。变更后需重新导出。"),"END:VEVENT"])
    lines.append("END:VCALENDAR");return ("\r\n".join(fold_line(l) for l in lines)+"\r\n").encode("utf-8")

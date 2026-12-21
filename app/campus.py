"""毕业设计扩展：课程与排课、一次性发放的学生账户、公告、请假、个人中心。
所有写操作由网页路由鉴权，关键约束在事务中复核。
"""
from __future__ import annotations
import hashlib, hmac, secrets
from datetime import datetime
from core import connect
from pathlib import Path

def stamp(now=None): return (now or datetime.now()).isoformat(sep=" ",timespec="seconds")

def init(db):
    with connect(db) as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS courses(
            id INTEGER PRIMARY KEY, code TEXT NOT NULL UNIQUE, name TEXT NOT NULL,
            term TEXT NOT NULL, location TEXT NOT NULL, archived INTEGER NOT NULL DEFAULT 0 CHECK(archived IN(0,1)));
        CREATE TABLE IF NOT EXISTS course_students(
            course_id INTEGER NOT NULL REFERENCES courses(id), student_id TEXT NOT NULL REFERENCES students(student_id),
            PRIMARY KEY(course_id,student_id));
        CREATE TABLE IF NOT EXISTS meetings(
            id INTEGER PRIMARY KEY, course_id INTEGER NOT NULL REFERENCES courses(id), topic TEXT NOT NULL,
            start_at TEXT NOT NULL, end_at TEXT NOT NULL, room TEXT NOT NULL,
            lesson_id INTEGER UNIQUE REFERENCES lessons(id), cancelled INTEGER DEFAULT 0 CHECK(cancelled IN(0,1)),
            UNIQUE(course_id,start_at), CHECK(end_at>start_at));
        CREATE TABLE IF NOT EXISTS course_lessons(
            lesson_id INTEGER PRIMARY KEY REFERENCES lessons(id), course_id INTEGER NOT NULL REFERENCES courses(id));
        CREATE TABLE IF NOT EXISTS student_accounts(
            student_id TEXT PRIMARY KEY REFERENCES students(student_id), digest TEXT NOT NULL,
            version INTEGER NOT NULL DEFAULT 1, enabled INTEGER NOT NULL DEFAULT 1 CHECK(enabled IN(0,1)));
        CREATE TABLE IF NOT EXISTS notices(
            id INTEGER PRIMARY KEY, title TEXT NOT NULL, body TEXT NOT NULL,
            created_at TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1 CHECK(active IN(0,1)));
        CREATE TABLE IF NOT EXISTS leave_requests(
            id INTEGER PRIMARY KEY, meeting_id INTEGER NOT NULL REFERENCES meetings(id),
            student_id TEXT NOT NULL REFERENCES students(student_id), reason TEXT NOT NULL,
            requested_at TEXT NOT NULL, state TEXT NOT NULL DEFAULT '待审核' CHECK(state IN('待审核','已通过','已驳回')),
            note TEXT, reviewed_at TEXT, UNIQUE(meeting_id,student_id));
        CREATE INDEX IF NOT EXISTS meeting_time ON meetings(start_at);
        CREATE INDEX IF NOT EXISTS leave_state ON leave_requests(state);
        """)

def audit(c,event,detail,lid=None,sid=None):
    c.execute("INSERT INTO audit(event,lesson_id,student_id,event_at,detail) VALUES(?,?,?,?,?)",
              (event,lid,sid,stamp(),detail))

def clean(value, label, maxlen, minlen=1):
    v=str(value or "").strip()
    if not minlen<=len(v)<=maxlen:raise ValueError(f"{label}需为 {minlen}–{maxlen} 字。")
    return v

def roster(db):
    with connect(db) as c:return [dict(x) for x in c.execute("SELECT s.student_id,s.name,CASE WHEN a.enabled=1 THEN '已启用' WHEN a.enabled=0 THEN '已停用' ELSE '未开通' END AS account FROM students s LEFT JOIN student_accounts a USING(student_id) ORDER BY s.student_id")]

def courses(db,active_only=False,sid=None):
    with connect(db) as c:
        return [dict(r) for r in c.execute("""SELECT c.*,(SELECT COUNT(*) FROM course_students cs WHERE cs.course_id=c.id) AS size,
        (SELECT COUNT(*) FROM course_lessons cl WHERE cl.course_id=c.id) AS sessions FROM courses c
        WHERE (?=0 OR c.archived=0) AND (? IS NULL OR EXISTS(SELECT 1 FROM course_students z WHERE z.course_id=c.id AND z.student_id=?))
        ORDER BY c.archived,c.id DESC""",(int(active_only),sid,sid))]

def create_course(db,code,name,term,location):
    code=clean(code,"课程编号",30);name=clean(name,"课程名称",80);term=clean(term,"学期",30);location=clean(location,"默认教室",80)
    with connect(db) as c:
        c.execute("BEGIN IMMEDIATE")
        if c.execute("SELECT 1 FROM courses WHERE code=?",(code,)).fetchone():raise ValueError("课程编号已经存在。")
        cid=c.execute("INSERT INTO courses(code,name,term,location) VALUES(?,?,?,?)",(code,name,term,location)).lastrowid
        c.execute("INSERT INTO course_students SELECT ?,student_id FROM students",(cid,))
        audit(c,"新增课程",code+" · "+name)
        return cid

def set_enrollment(db,cid,ids):
    ids=list(dict.fromkeys(str(s).strip() for s in ids if str(s).strip()))
    if not ids:raise ValueError("课程至少需选择一名学生。")
    with connect(db) as c:
        c.execute("BEGIN IMMEDIATE")
        if not c.execute("SELECT 1 FROM courses WHERE id=? AND archived=0",(cid,)).fetchone():raise ValueError("课程不存在或已归档。")
        known={r[0] for r in c.execute("SELECT student_id FROM students")}
        if not set(ids)<=known:raise ValueError("存在名单外的学号，未更改选课。")
        c.execute("DELETE FROM course_students WHERE course_id=?",(cid,))
        c.executemany("INSERT INTO course_students VALUES(?,?)",[(cid,sid) for sid in ids])
        audit(c,"更新课程名单",f"课程 #{cid} · {len(ids)} 人；历史场次名单不变")

def course_members(db,cid):
    with connect(db) as c:return [r[0] for r in c.execute("SELECT student_id FROM course_students WHERE course_id=? ORDER BY student_id",(cid,))]

def archive_course(db,cid):
    with connect(db) as c:
        c.execute("BEGIN IMMEDIATE")
        if c.execute("UPDATE courses SET archived=1 WHERE id=? AND archived=0",(cid,)).rowcount!=1:raise ValueError("课程已归档或不存在。")
        audit(c,"归档课程",f"课程 #{cid} · 保留历史记录")

def parse_dt(s):
    return datetime.fromisoformat(str(s)).replace(tzinfo=None,second=0,microsecond=0)

def create_meeting(db,cid,topic,start,end,room):
    topic=clean(topic,"教学主题",80);room=clean(room,"教室",80)
    start=parse_dt(start);end=parse_dt(end)
    if not start<end or (end-start).total_seconds()>12*3600:raise ValueError("结束时间须晚于开始，单场最长12小时。")
    a=stamp(start);b=stamp(end)
    with connect(db) as c:
        c.execute("BEGIN IMMEDIATE")
        if not c.execute("SELECT 1 FROM courses WHERE id=? AND archived=0",(cid,)).fetchone():raise ValueError("课程不存在或已归档。")
        # 避免同一课程、同一教室的排课重叠。不推断不同教室的教师身份。
        if c.execute("""SELECT 1 FROM meetings WHERE cancelled=0 AND (course_id=? OR room=?)
                      AND start_at<? AND end_at>?""",(cid,room,b,a)).fetchone():raise ValueError("同一课程或教室存在重叠排课。")
        if c.execute("SELECT 1 FROM meetings WHERE course_id=? AND start_at=?",(cid,a)).fetchone():raise ValueError("该课程已有相同开始时间的排课记录。")
        mid=c.execute("INSERT INTO meetings(course_id,topic,start_at,end_at,room) VALUES(?,?,?,?,?)",(cid,topic,a,b,room)).lastrowid
        audit(c,"新增排课",f"课程 #{cid} · {topic} · {a}")
        return mid

def meetings(db,sid=None):
    with connect(db) as c:return [dict(r) for r in c.execute("""SELECT m.*,c.name AS course_name,c.code,c.archived
        FROM meetings m JOIN courses c ON m.course_id=c.id
        WHERE ? IS NULL OR EXISTS(SELECT 1 FROM course_students cs WHERE cs.course_id=m.course_id AND cs.student_id=?)
        OR EXISTS(SELECT 1 FROM lesson_roster lr WHERE lr.lesson_id=m.lesson_id AND lr.student_id=?)
        ORDER BY m.start_at DESC,m.id DESC""",(sid,sid,sid))]

def cancel_meeting(db,mid):
    with connect(db) as c:
        c.execute("BEGIN IMMEDIATE")
        if c.execute("UPDATE meetings SET cancelled=1 WHERE id=? AND cancelled=0 AND lesson_id IS NULL",(mid,)).rowcount!=1:
            raise ValueError("已发布签到的排课不能取消，或排课已取消。")
        audit(c,"取消排课",f"排课 #{mid}")

def attach_lesson(c,lid,cid,mid):
    if mid:
        row=c.execute("SELECT * FROM meetings WHERE id=? AND cancelled=0 AND lesson_id IS NULL",(mid,)).fetchone()
        if not row:raise ValueError("排课不存在、已取消或已发布签到。")
        if cid and cid!=row["course_id"]:raise ValueError("排课与课程不匹配。")
        cid=row["course_id"]
    if cid:
        if not c.execute("SELECT 1 FROM courses WHERE id=? AND archived=0",(cid,)).fetchone():raise ValueError("课程不存在或已归档。")
        if not c.execute("SELECT 1 FROM course_students WHERE course_id=?",(cid,)).fetchone():raise ValueError("课程名单为空。")
        c.execute("INSERT INTO course_lessons VALUES(?,?)",(lid,cid))
        c.execute("INSERT INTO lesson_roster SELECT ?,student_id FROM course_students WHERE course_id=?",(lid,cid))
        if mid:c.execute("UPDATE meetings SET lesson_id=? WHERE id=?",(lid,mid))
    else:c.execute("INSERT INTO lesson_roster SELECT ?,student_id FROM students",(lid,))

def linked_course(db,lid):
    with connect(db) as c:return c.execute("SELECT course_id FROM course_lessons WHERE lesson_id=?",(lid,)).fetchone() is not None

def credential_digest(sid,code):
    # 随机 144 bit 访问码不需要用户选择低熵口令；不存明文。
    return hashlib.sha256((sid+"\0"+code).encode()).hexdigest()

def issue_account(db,sid):
    code=secrets.token_urlsafe(18)
    with connect(db) as c:
        c.execute("BEGIN IMMEDIATE")
        if not c.execute("SELECT 1 FROM students WHERE student_id=?",(sid,)).fetchone():raise ValueError("学号不存在。")
        c.execute("""INSERT INTO student_accounts(student_id,digest) VALUES(?,?)
           ON CONFLICT(student_id) DO UPDATE SET digest=excluded.digest,version=student_accounts.version+1,enabled=1""",(sid,credential_digest(sid,code)))
        audit(c,"发放学生访问码","新访问码只展示一次，旧会话失效",sid=sid)
    return code

def revoke_account(db,sid):
    with connect(db) as c:
        c.execute("BEGIN IMMEDIATE")
        if c.execute("UPDATE student_accounts SET enabled=0,version=version+1 WHERE student_id=? AND enabled=1",(sid,)).rowcount!=1:
            raise ValueError("账户未开通或已停用。")
        audit(c,"停用学生账户","现有访问码及会话失效",sid=sid)

def authenticate(db,sid,code):
    if len(sid)>30 or len(code)>128:return None
    with connect(db) as c:
        row=c.execute("SELECT a.*,s.name FROM student_accounts a JOIN students s USING(student_id) WHERE student_id=? AND enabled=1",(sid,)).fetchone()
        if row and hmac.compare_digest(row["digest"],credential_digest(sid,code)):
            return {k:row[k] for k in ("student_id","name","version")}
    return None

def validate_session(db,student):
    if not student:return False
    with connect(db) as c:return c.execute("SELECT 1 FROM student_accounts WHERE student_id=? AND version=? AND enabled=1",(student["student_id"],student["version"])).fetchone() is not None

def publish_notice(db,title,body):
    title=clean(title,"标题",80);body=clean(body,"公告内容",1000)
    with connect(db) as c:
        nid=c.execute("INSERT INTO notices(title,body,created_at) VALUES(?,?,?)",(title,body,stamp())).lastrowid
        audit(c,"发布教学公告",f"公告 #{nid} · "+title)
        return nid

def notices(db,all_records=False):
    with connect(db) as c:return [dict(x) for x in c.execute("SELECT * FROM notices WHERE active=1 OR ?=1 ORDER BY id DESC LIMIT 100",(int(all_records),))]

def withdraw_notice(db,nid):
    with connect(db) as c:
        if c.execute("UPDATE notices SET active=0 WHERE id=? AND active=1",(nid,)).rowcount!=1:raise ValueError("公告已撤回或不存在。")
        audit(c,"撤回公告",f"公告 #{nid}")

def apply_leave(db,sid,mid,reason,now=None):
    reason=clean(reason,"原因",300,3);now=now or datetime.now()
    with connect(db) as c:
        c.execute("BEGIN IMMEDIATE")
        m=c.execute("""SELECT m.* FROM meetings m JOIN courses c ON c.id=m.course_id
            JOIN course_students cs ON cs.course_id=m.course_id
            WHERE m.id=? AND cs.student_id=? AND m.cancelled=0 AND c.archived=0""",(mid,sid)).fetchone()
        if not m or m["end_at"]<=stamp(now):raise ValueError("只能为本人选修、未结束且未取消的排课申请请假。")
        if c.execute("SELECT 1 FROM leave_requests WHERE meeting_id=? AND student_id=?",(mid,sid)).fetchone():raise ValueError("已提交该排课的请假申请。")
        rid=c.execute("INSERT INTO leave_requests(meeting_id,student_id,reason,requested_at) VALUES(?,?,?,?)",(mid,sid,reason,stamp(now))).lastrowid
        audit(c,"提交请假",f"请假 #{rid} · 待审核",m["lesson_id"],sid)
        return rid

def review_leave(db,rid,approve,note):
    note=clean(note,"审核意见",200,2)
    with connect(db) as c:
        c.execute("BEGIN IMMEDIATE")
        row=c.execute("""SELECT r.*,m.lesson_id,m.cancelled FROM leave_requests r JOIN meetings m ON m.id=r.meeting_id WHERE r.id=?""",(rid,)).fetchone()
        if not row or row["state"]!="待审核":raise ValueError("申请不存在或已经审核。")
        if approve and row["cancelled"]:raise ValueError("已取消的排课不能批准请假。")
        state="已通过" if approve else "已驳回"
        c.execute("UPDATE leave_requests SET state=?,note=?,reviewed_at=? WHERE id=?",(state,note,stamp(),rid))
        audit(c,"请假审核",f"请假 #{rid} · {state}",row["lesson_id"],row["student_id"])

def leaves(db,sid=None):
    with connect(db) as c:return [dict(x) for x in c.execute("""SELECT r.*,s.name,m.topic,m.start_at,m.cancelled,c.name AS course_name
        FROM leave_requests r JOIN students s USING(student_id) JOIN meetings m ON m.id=r.meeting_id
        JOIN courses c ON c.id=m.course_id WHERE (? IS NULL OR r.student_id=?) ORDER BY r.state='待审核' DESC,r.id DESC""",(sid,sid))]

def personal(db,sid,now=None):
    now=stamp(now)
    with connect(db) as c:
        rows=[dict(r) for r in c.execute("""SELECT l.id,l.title,l.opened_at,l.ends_at,l.closed_at,a.state,a.recorded_at,
            o.recorded_at AS left_at,k.state AS makeup_state,c.name AS course_name
            FROM lesson_roster lr JOIN lessons l ON l.id=lr.lesson_id
            LEFT JOIN lesson_checkins a ON a.lesson_id=l.id AND a.student_id=lr.student_id
            LEFT JOIN signouts o ON o.lesson_id=l.id AND o.student_id=lr.student_id
            LEFT JOIN makeup k ON k.lesson_id=l.id AND k.student_id=lr.student_id
            LEFT JOIN course_lessons cl ON cl.lesson_id=l.id LEFT JOIN courses c ON c.id=cl.course_id
            WHERE lr.student_id=? ORDER BY l.id DESC""",(sid,))]
        for r in rows:
            r["ended"]=bool(r["closed_at"] or r["ends_at"]<=now)
            r["status"]=r["state"] or ("缺勤" if r["ended"] else "未签到")
        return rows

def summary(db):
    from smart import lessons, requests
    ls=lessons(db)
    with connect(db) as c:
        return {"courses":c.execute("SELECT COUNT(*) FROM courses WHERE archived=0").fetchone()[0],
                "active":sum(l["phase"]!="已结束" for l in ls),
                "makeup":sum(r["state"]=="待审核" for r in requests(db)),
                "leave":c.execute("SELECT COUNT(*) FROM leave_requests WHERE state='待审核'").fetchone()[0],
                "accounts":c.execute("SELECT COUNT(*) FROM student_accounts WHERE enabled=1").fetchone()[0],
                "meetings":c.execute("SELECT COUNT(*) FROM meetings WHERE cancelled=0 AND lesson_id IS NULL").fetchone()[0]}

def diagnostics(db):
    with connect(db) as c:return {"integrity":c.execute("PRAGMA quick_check").fetchone()[0],"foreign":len(c.execute("PRAGMA foreign_key_check").fetchall()),
          "schema":c.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchone()[0],
          "bytes":Path(db).stat().st_size}

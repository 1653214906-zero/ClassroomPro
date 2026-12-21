"""增强课堂场次考勤：标准库、SQLite 事务、动态口令与可追溯审核。"""
from __future__ import annotations
import csv, io, secrets, hmac, hashlib
from datetime import datetime, timedelta
from core import connect, normalize_name
import evidence
import campus
import teaching

def iso(now):
    return now.isoformat(sep=" ", timespec="seconds")

def init_smart(db):
    with connect(db) as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS lessons(
            id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL,
            opened_at TEXT NOT NULL, late_at TEXT NOT NULL, ends_at TEXT NOT NULL,
            closed_at TEXT, secret TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS lesson_roster(
            lesson_id INTEGER NOT NULL REFERENCES lessons(id),
            student_id TEXT NOT NULL REFERENCES students(student_id),
            PRIMARY KEY(lesson_id, student_id));
        CREATE TABLE IF NOT EXISTS lesson_checkins(
            lesson_id INTEGER NOT NULL, student_id TEXT NOT NULL,
            recorded_at TEXT NOT NULL, state TEXT NOT NULL CHECK(state IN ('准时','迟到','补签')),
            PRIMARY KEY(lesson_id,student_id),
            FOREIGN KEY(lesson_id,student_id) REFERENCES lesson_roster(lesson_id,student_id));
        CREATE TABLE IF NOT EXISTS makeup(
            id INTEGER PRIMARY KEY AUTOINCREMENT, lesson_id INTEGER NOT NULL, student_id TEXT NOT NULL,
            reason TEXT NOT NULL, requested_at TEXT NOT NULL,
            state TEXT NOT NULL DEFAULT '待审核' CHECK(state IN ('待审核','已通过','已驳回')),
            reviewed_at TEXT, note TEXT,
            UNIQUE(lesson_id,student_id),
            FOREIGN KEY(lesson_id,student_id) REFERENCES lesson_roster(lesson_id,student_id));
        CREATE TABLE IF NOT EXISTS audit(
            id INTEGER PRIMARY KEY AUTOINCREMENT, event TEXT NOT NULL,
            lesson_id INTEGER REFERENCES lessons(id), student_id TEXT,
            event_at TEXT NOT NULL, detail TEXT NOT NULL);
        """)
    evidence.init(db)
    campus.init(db)
    teaching.init(db)

def _audit(c,event,lid,sid,now,detail):
    c.execute("INSERT INTO audit(event,lesson_id,student_id,event_at,detail) VALUES(?,?,?,?,?)",
              (event,lid,sid,iso(now),detail))

def create_lesson(db,title,late_minutes,duration,now=None,*,mode="pin",latitude=None,longitude=None,radius=100,max_accuracy=60,retention_days=7,course_id=None,meeting_id=None):
    now=now or datetime.now()
    title=title.strip()
    if not title or len(title)>80: raise ValueError("课程名称需为 1–80 字。")
    if not 1<=late_minutes<duration<=180: raise ValueError("须满足 1 ≤ 准时分钟 < 签到总分钟 ≤ 180。")
    policy_values=evidence.validate_policy(mode,latitude,longitude,radius,max_accuracy,retention_days)
    with connect(db) as c:
        cur=c.execute("INSERT INTO lessons(title,opened_at,late_at,ends_at,secret) VALUES(?,?,?,?,?)",
          (title,iso(now),iso(now+timedelta(minutes=late_minutes)),iso(now+timedelta(minutes=duration)),secrets.token_hex(32)))
        lid=cur.lastrowid
        campus.attach_lesson(c,lid,course_id,meeting_id)
        c.execute("INSERT INTO lesson_policy VALUES(?,?,?,?,?,?,?)",(lid,*policy_values))
        _audit(c,"创建场次",lid,None,now,title)
        return lid

def _lesson(c,lid):
    r=c.execute("SELECT * FROM lessons WHERE id=?",(lid,)).fetchone()
    if not r: raise ValueError("场次不存在。")
    return dict(r)

def phase(lesson, now=None):
    t=iso(now or datetime.now())
    if lesson["closed_at"] or t>=lesson["ends_at"]: return "已结束"
    return "迟到通道" if t>=lesson["late_at"] else "签到中"

def lessons(db, now=None):
    with connect(db) as c:
        return [{**dict(r),"phase":phase(r,now)} for r in c.execute("SELECT id,title,opened_at,late_at,ends_at,closed_at FROM lessons ORDER BY id DESC")]

def _pin(lesson,slot):
    digest=hmac.new(bytes.fromhex(lesson["secret"]),str(slot).encode(),hashlib.sha256).digest()
    return str(int.from_bytes(digest[:8],"big")%1000000).zfill(6)

def _slot(now):
    return int(now.timestamp())//60

def current_pin(db,lid,now=None):
    now=now or datetime.now()
    with connect(db) as c:
        l=_lesson(c,lid)
        if phase(l,now)=="已结束": return None,0
        return _pin(l,_slot(now)),60-int(now.timestamp())%60

def _identity(c,sid,name,lid):
    return c.execute("""SELECT 1 FROM lesson_roster r JOIN students s USING(student_id)
            WHERE r.lesson_id=? AND r.student_id=? AND s.name=?""",
                     (lid,sid.strip(),normalize_name(name))).fetchone() is not None

def lesson_sign(db,lid,sid,name,pin,now=None,*,location=None,photo=None,consent=False):
    now=now or datetime.now(); sid=sid.strip()
    with connect(db) as c:
        c.execute("BEGIN IMMEDIATE")
        l=_lesson(c,lid)
        if not _identity(c,sid,name,lid): return "身份信息与该场次名单不匹配。"
        exists=c.execute("SELECT state FROM lesson_checkins WHERE lesson_id=? AND student_id=?",(lid,sid)).fetchone()
        if exists: return "已签到，无需重复提交（"+exists[0]+"）。"
        p=phase(l,now)
        if p=="已结束": return "本场签到已截止，可提交补签申请。"
        # 仅接受当前分钟及切换后5秒内的上一分钟，降低刷新边界误伤。
        slots=[_slot(now)]+([_slot(now)-1] if int(now.timestamp())%60<5 else [])
        if not (pin.isascii() and pin.isdigit() and len(pin)==6 and any(hmac.compare_digest(pin,_pin(l,s)) for s in slots)):
            return "口令不正确或已过期，请向教师确认最新口令。"
        proof,error=evidence.prepare(c,lid,location,photo,consent,now)
        if error:return error
        state="迟到" if p=="迟到通道" else "准时"
        c.execute("INSERT INTO lesson_checkins VALUES(?,?,?,?)",(lid,sid,iso(now),state))
        evidence.save(c,lid,sid,proof,now)
        _audit(c,"场次签到",lid,sid,now,state)
        # 如之前申请尚未审核（正常情况下不可能），保持审核和记录一致。
        return "签到成功："+state+" · "+iso(now)

def close_lesson(db,lid,now=None):
    now=now or datetime.now()
    with connect(db) as c:
        c.execute("BEGIN IMMEDIATE")
        l=_lesson(c,lid)
        if phase(l,now)=="已结束": return False
        c.execute("UPDATE lessons SET closed_at=? WHERE id=?",(iso(now),lid))
        _audit(c,"结束场次",lid,None,now,"教师手动结束")
        return True

def request_makeup(db,lid,sid,name,reason,now=None):
    now=now or datetime.now(); sid=sid.strip(); reason=reason.strip()
    if not 3<=len(reason)<=200: return "请输入 3–200 字补签原因。"
    with connect(db) as c:
        c.execute("BEGIN IMMEDIATE")
        l=_lesson(c,lid)
        if not _identity(c,sid,name,lid): return "身份信息与该场次名单不匹配。"
        if phase(l,now)!="已结束": return "签到未截止，请优先正常签到。"
        if c.execute("SELECT 1 FROM lesson_checkins WHERE lesson_id=? AND student_id=?",(lid,sid)).fetchone(): return "已有签到记录，不需要补签。"
        if c.execute("SELECT 1 FROM makeup WHERE lesson_id=? AND student_id=?",(lid,sid)).fetchone(): return "已有补签申请，请等待或联系教师。"
        c.execute("INSERT INTO makeup(lesson_id,student_id,reason,requested_at) VALUES(?,?,?,?)",(lid,sid,reason,iso(now)))
        _audit(c,"提交补签",lid,sid,now,"待审核")
        return "补签申请已提交，等待教师审核。"

def review(db,rid,approve,note,now=None):
    now=now or datetime.now(); note=note.strip()
    if not 2<=len(note)<=200: raise ValueError("审核意见需为 2–200 字。")
    with connect(db) as c:
        c.execute("BEGIN IMMEDIATE")
        r=c.execute("SELECT * FROM makeup WHERE id=?",(rid,)).fetchone()
        if not r or r["state"]!="待审核": return False
        state="已通过" if approve else "已驳回"
        if approve:
            c.execute("INSERT INTO lesson_checkins VALUES(?,?,?,?)",(r["lesson_id"],r["student_id"],iso(now),"补签"))
        c.execute("UPDATE makeup SET state=?,reviewed_at=?,note=? WHERE id=?",(state,iso(now),note,rid))
        _audit(c,"补签审核",r["lesson_id"],r["student_id"],now,state+"："+note)
        return True

def requests(db,lid=None):
    with connect(db) as c:
        return [dict(r) for r in c.execute("""SELECT m.*,s.name,l.title FROM makeup m
                JOIN students s USING(student_id) JOIN lessons l ON l.id=m.lesson_id
                WHERE (? IS NULL OR m.lesson_id=?) ORDER BY m.state='待审核' DESC,m.id DESC""",(lid,lid))]

def lesson_report(db,lid,now=None):
    now=now or datetime.now()
    with connect(db) as c:
        l=_lesson(c,lid); p=phase(l,now)
        rows=c.execute("""SELECT s.student_id,s.name,a.state,a.recorded_at,m.state AS request_state
        FROM lesson_roster r JOIN students s USING(student_id)
        LEFT JOIN lesson_checkins a ON a.lesson_id=r.lesson_id AND a.student_id=r.student_id
        LEFT JOIN makeup m ON m.lesson_id=r.lesson_id AND m.student_id=r.student_id
        WHERE r.lesson_id=? ORDER BY s.student_id""",(lid,))
        records=[{"学号":r["student_id"],"姓名":r["name"],"状态":r["state"] or ("缺勤" if p=="已结束" else "未签到"),
                 "时间":r["recorded_at"] or "", "补签申请":r["request_state"] or ""} for r in rows]
    counts={k:sum(r["状态"]==k for r in records) for k in ["准时","迟到","补签","缺勤","未签到"]}
    total=len(records); present=sum(counts[k] for k in ["准时","迟到","补签"])
    return {"id":lid,"title":l["title"],"phase":p,"opened_at":l["opened_at"],"late_at":l["late_at"],"ends_at":l["ends_at"],"total":total,
            "present":present,"rate":round(present/total*100,1) if total else 0,"counts":counts,"records":records}

def personal_status(db,lid,sid,name):
    with connect(db) as c:
        if not _identity(c,sid,name,lid): return "身份信息与名单不匹配。"
        a=c.execute("SELECT state,recorded_at FROM lesson_checkins WHERE lesson_id=? AND student_id=?",(lid,sid.strip())).fetchone()
        m=c.execute("SELECT state,note FROM makeup WHERE lesson_id=? AND student_id=?",(lid,sid.strip())).fetchone()
        return ("签到状态："+a["state"]+" · "+a["recorded_at"] if a else "尚无签到记录") + ("；补签："+m["state"]+(" · "+m["note"] if m["note"] else "") if m else "")

def insights(db,now=None):
    """只分析已结束教学场次；每场以当时名单快照为分母。"""
    ended=sorted([l for l in lessons(db,now) if l["phase"]=="已结束"],key=lambda x:x["id"])
    reports=[lesson_report(db,l["id"],now) for l in ended]
    per={}
    for r in reports:
        for row in r["records"]:
            a=per.setdefault(row["学号"],{"学号":row["学号"],"姓名":row["姓名"],"应到":0,"缺勤":0,"迟到":0,"补签":0,"连续缺勤":0})
            a["应到"]+=1
            for k in ("缺勤","迟到","补签"): a[k]+=row["状态"]==k
            a["连续缺勤"]=a["连续缺勤"]+1 if row["状态"]=="缺勤" else 0
    attention=[]
    for a in per.values():
        # 明示可解释规则，不声称预测、不评价学生能力。
        if a["连续缺勤"]>=2 or a["迟到"]>=2:
            attention.append({**a,"提醒原因":("连续缺勤≥2场" if a["连续缺勤"]>=2 else "")+("；" if a["连续缺勤"]>=2 and a["迟到"]>=2 else "")+("累计迟到≥2场" if a["迟到"]>=2 else "")})
    return {"trend":[{"场次":f'{r["id"]} · {r["title"]}',"出勤率":r["rate"],"应到":r["total"],"实到":r["present"],"迟到":r["counts"]["迟到"]} for r in reports],
            "attention":sorted(attention,key=lambda x:(-x["连续缺勤"],-x["迟到"],x["学号"])),
            "sessions":len(reports),"rate":round(100*sum(r["present"] for r in reports)/sum(r["total"] for r in reports),1) if reports and sum(r["total"] for r in reports) else None}

def audit_rows(db):
    with connect(db) as c:
        return [dict(r) for r in c.execute("SELECT event AS 事件,lesson_id AS 场次,student_id AS 学号,event_at AS 时间,detail AS 详情 FROM audit ORDER BY id DESC LIMIT 500")]

def csv_rows(rows, fields):
    buf=io.StringIO(newline=""); w=csv.DictWriter(buf,fieldnames=fields,extrasaction="ignore",lineterminator="\r\n"); w.writeheader()
    for row in rows:
        # 防止用户输入的课程名/意见被电子表格解释为公式。
        w.writerow({k:("'"+v if isinstance(v,str) and v.lstrip().startswith(("=","+","-","@")) else v) for k,v in row.items() if k in fields})
    return buf.getvalue().encode("utf-8-sig")

"""签到证据、课堂位置围栏、签退、聚合课堂反馈。仅标准库。"""
from __future__ import annotations
import math, hmac, hashlib, secrets, struct, zlib
from datetime import datetime,timedelta
from core import connect,normalize_name

MAX_PHOTO=3*1024*1024
MODES={"pin":"动态口令", "geo":"口令 + 位置", "photo":"口令 + 照片", "both":"口令 + 位置 + 照片"}
def stamp(now=None):return (now or datetime.now()).isoformat(sep=" ",timespec="seconds")
def init(db):
    with connect(db) as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS lesson_policy(
          lesson_id INTEGER PRIMARY KEY REFERENCES lessons(id),
          mode TEXT NOT NULL CHECK(mode IN ('pin','geo','photo','both')),
          latitude REAL, longitude REAL, radius REAL, max_accuracy REAL,
          retention_days INTEGER NOT NULL DEFAULT 7 CHECK(retention_days BETWEEN 1 AND 30));
        CREATE TABLE IF NOT EXISTS checkin_evidence(
          lesson_id INTEGER NOT NULL, student_id TEXT NOT NULL,
          distance_m REAL, accuracy_m REAL, consent_at TEXT NOT NULL,
          photo BLOB, mime TEXT, sha256 TEXT, expires_at TEXT, photo_deleted_at TEXT,
          review_state TEXT NOT NULL DEFAULT '待核验' CHECK(review_state IN ('待核验','已核验','需复核')),
          review_note TEXT, reviewed_at TEXT,
          PRIMARY KEY(lesson_id,student_id),
          FOREIGN KEY(lesson_id,student_id) REFERENCES lesson_checkins(lesson_id,student_id));
        CREATE TABLE IF NOT EXISTS exit_windows(
          lesson_id INTEGER PRIMARY KEY REFERENCES lessons(id),
          opened_at TEXT NOT NULL, ends_at TEXT NOT NULL, secret TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS signouts(
          lesson_id INTEGER NOT NULL, student_id TEXT NOT NULL, recorded_at TEXT NOT NULL,
          PRIMARY KEY(lesson_id,student_id),
          FOREIGN KEY(lesson_id,student_id) REFERENCES lesson_checkins(lesson_id,student_id));
        CREATE TABLE IF NOT EXISTS pulse_windows(
          lesson_id INTEGER PRIMARY KEY REFERENCES lessons(id), question TEXT NOT NULL,
          opened_at TEXT NOT NULL, ends_at TEXT NOT NULL, secret TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS pulse_responses(
          lesson_id INTEGER NOT NULL REFERENCES pulse_windows(lesson_id),
          token TEXT NOT NULL, score INTEGER NOT NULL CHECK(score BETWEEN 1 AND 5),
          PRIMARY KEY(lesson_id,token));
        """)
def validate_policy(mode="pin",latitude=None,longitude=None,radius=100,max_accuracy=60,retention_days=7):
    if mode not in MODES:raise ValueError("请选择有效签到方式。")
    days=int(retention_days)
    if not 1<=days<=30:raise ValueError("照片保留期应为1–30天。")
    if mode in ("geo","both"):
        try:lat=float(latitude);lon=float(longitude);r=float(radius);a=float(max_accuracy)
        except (TypeError,ValueError):raise ValueError("位置签到需要填写有效教室经纬度、半径与精度上限。") from None
        if not all(math.isfinite(v) for v in (lat,lon,r,a)) or not -90<=lat<=90 or not -180<=lon<=180 or not 20<=r<=1000 or not 5<=a<=500 or a>r:
            raise ValueError("经纬度须合法；半径20–1000米；精度上限5–500米且不大于半径。")
        return (mode,lat,lon,r,a,days)
    return (mode,None,None,None,None,days)
def policy_in(c,lid):
    r=c.execute("SELECT * FROM lesson_policy WHERE lesson_id=?",(lid,)).fetchone()
    return dict(r) if r else {"mode":"pin","latitude":None,"longitude":None,"radius":None,"max_accuracy":None,"retention_days":7}
def policy(db,lid):
    with connect(db) as c:return policy_in(c,lid)
def haversine(lat1,lon1,lat2,lon2):
    p1,p2=math.radians(lat1),math.radians(lat2);dp=p2-p1;dl=math.radians(lon2-lon1)
    a=math.sin(dp/2)**2+math.cos(p1)*math.cos(p2)*math.sin(dl/2)**2
    return 6371008.8*2*math.asin(math.sqrt(max(0,min(1,a))))
def geo_result(p,location):
    try:
        lat,lon,acc=(float(location[k]) for k in ("lat","lon","accuracy"))
        if not all(map(math.isfinite,(lat,lon,acc))) or not -90<=lat<=90 or not -180<=lon<=180 or not 0<acc<=p["max_accuracy"]:raise ValueError
    except (TypeError,KeyError,ValueError):
        return None,"定位不可用或精度不足，请到信号更好的位置重新定位；无法定位可联系教师补签。"
    dist=haversine(p["latitude"],p["longitude"],lat,lon)
    # 保守判定：定位误差圆须完全位于围栏内；不存原始定位坐标。
    if dist>p["radius"]:return None,"当前位置超出课堂签到围栏，请到教室附近重新定位。"
    if dist+acc>p["radius"]:return None,"定位精度与围栏边界重叠，请重新定位或联系教师。"
    return (round(dist,1),round(acc,1)),None

def validate_photo(data):
    """拒绝伪装文件、尺寸异常和过大上传；仅接受结构有效 JPEG/PNG。
    不是完整图像取证或解码器，不证明照片时间、本人身份和活体。"""
    if not isinstance(data,bytes) or not 20<=len(data)<=MAX_PHOTO:raise ValueError("照片需小于3 MB且为JPEG或PNG。")
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        pos=8;ihdr=False;idat=False
        while pos+12<=len(data):
            n=int.from_bytes(data[pos:pos+4],"big");tag=data[pos+4:pos+8];end=pos+12+n
            if end>len(data):break
            chunk=data[pos+8:pos+8+n]
            if zlib.crc32(tag+chunk)&0xffffffff!=int.from_bytes(data[pos+8+n:end],"big"):break
            if not ihdr:
                if tag!=b"IHDR" or n!=13:break
                w,h=struct.unpack(">II",chunk[:8])
                if not 1<=w<=4096 or not 1<=h<=4096 or w*h>12_000_000:break
                ihdr=True
            if tag==b"IDAT":idat=True
            if tag==b"IEND" and n==0 and end==len(data) and ihdr and idat:return "image/png"
            pos=end
    elif data.startswith(b"\xff\xd8") and data.endswith(b"\xff\xd9"):
        pos=2;dims=False
        while pos+4<=len(data):
            if data[pos]!=255:break
            while pos<len(data) and data[pos]==255:pos+=1
            if pos>=len(data):break
            marker=data[pos];pos+=1
            if marker in (0xd9,0xd8):break
            if pos+2>len(data):break
            n=int.from_bytes(data[pos:pos+2],"big")
            if n<2 or pos+n>len(data):break
            if marker in (0xc0,0xc1,0xc2,0xc3,0xc5,0xc6,0xc7,0xc9,0xca,0xcb,0xcd,0xce,0xcf) and n>=8:
                h,w=struct.unpack(">HH",data[pos+3:pos+7])
                dims=1<=w<=4096 and 1<=h<=4096 and w*h<=12_000_000
            if marker==0xda and dims and len(data)>pos+n+2:return "image/jpeg"
            pos+=n
    raise ValueError("照片格式或大小无效，请使用正常JPEG/PNG图片。")

def strip_metadata(data,mime):
    """Remove common metadata chunks/segments; no promise of forensic sanitization."""
    if mime=="image/png":
        out=bytearray(data[:8]);pos=8
        while pos+12<=len(data):
            n=int.from_bytes(data[pos:pos+4],"big");tag=data[pos+4:pos+8];end=pos+12+n
            if tag in (b"IHDR",b"PLTE",b"tRNS",b"IDAT",b"IEND"):out.extend(data[pos:end])
            pos=end
        return bytes(out)
    out=bytearray(data[:2]);pos=2
    while pos+4<=len(data):
        start=pos
        while pos<len(data) and data[pos]==255:pos+=1
        marker=data[pos];pos+=1
        if marker==0xda:return bytes(out)+data[start:]
        n=int.from_bytes(data[pos:pos+2],"big");end=pos+n
        if not (0xe0<=marker<=0xef or marker==0xfe):out.extend(data[start:end])
        pos=end
    return data

def prepare(c,lid,location,photo,consent,now):
    p=policy_in(c,lid);mode=p["mode"]
    if mode=="pin":return None,None
    if not consent:return None,"请先确认本场证据采集说明；不愿提供时可联系教师人工核验。"
    result={"distance":None,"accuracy":None,"photo":None,"mime":None,"hash":None,"expires":None}
    if mode in ("geo","both"):
        result_geo,error=geo_result(p,location)
        if error:return None,error
        result["distance"],result["accuracy"]=result_geo
    if mode in ("photo","both"):
        try:result["mime"]=validate_photo(photo)
        except ValueError as ex:return None,str(ex)
        photo=strip_metadata(photo,result["mime"]);result["photo"]=photo;result["hash"]=hashlib.sha256(photo).hexdigest()
        result["expires"]=stamp(now+timedelta(days=p["retention_days"]))
    return result,None
def save(c,lid,sid,result,now):
    if result is None:return
    c.execute("""INSERT INTO checkin_evidence(lesson_id,student_id,distance_m,accuracy_m,consent_at,photo,mime,sha256,expires_at)
      VALUES(?,?,?,?,?,?,?,?,?)""",(lid,sid,result["distance"],result["accuracy"],stamp(now),result["photo"],result["mime"],result["hash"],result["expires"]))
def cleanup(db,now=None):
    """到期证据在启动或访问教师证据中心时自动逻辑删除；不承诺磁盘级擦除。"""
    t=stamp(now)
    with connect(db) as c:
        c.execute("PRAGMA secure_delete=ON")
        return c.execute("UPDATE checkin_evidence SET photo=NULL,photo_deleted_at=? WHERE photo IS NOT NULL AND expires_at<=?",(t,t)).rowcount
def records(db,lid):
    cleanup(db)
    with connect(db) as c:
        return [dict(r) for r in c.execute("""SELECT e.lesson_id,e.student_id,s.name,distance_m,accuracy_m,consent_at,
            photo IS NOT NULL AS has_photo,sha256,expires_at,photo_deleted_at,review_state,review_note,reviewed_at
            FROM checkin_evidence e JOIN students s USING(student_id) WHERE lesson_id=? ORDER BY e.student_id""",(lid,))]
def photo_bytes(db,lid,sid):
    cleanup(db)
    with connect(db) as c:
        r=c.execute("SELECT photo,mime FROM checkin_evidence WHERE lesson_id=? AND student_id=? AND photo IS NOT NULL",(lid,sid)).fetchone()
        return (r["photo"],r["mime"]) if r else None
def review_evidence(db,lid,sid,state,note,now=None):
    if state not in ("已核验","需复核") or not 2<=len(note.strip())<=200:raise ValueError("请选择核验状态并填写2–200字意见。")
    with connect(db) as c:
        c.execute("BEGIN IMMEDIATE")
        changed=c.execute("UPDATE checkin_evidence SET review_state=?,review_note=?,reviewed_at=? WHERE lesson_id=? AND student_id=?",(state,note.strip(),stamp(now),lid,sid)).rowcount
        if changed:c.execute("INSERT INTO audit(event,lesson_id,student_id,event_at,detail) VALUES(?,?,?,?,?)",("证据核验",lid,sid,stamp(now),state+"："+note.strip()))
        return bool(changed)
def delete_photo(db,lid,sid,now=None):
    with connect(db) as c:
        c.execute("PRAGMA secure_delete=ON")
        changed=c.execute("UPDATE checkin_evidence SET photo=NULL,photo_deleted_at=? WHERE lesson_id=? AND student_id=? AND photo IS NOT NULL",(stamp(now),lid,sid)).rowcount
        if changed:c.execute("INSERT INTO audit(event,lesson_id,student_id,event_at,detail) VALUES(?,?,?,?,?)",("删除照片",lid,sid,stamp(now),"保留核验记录及哈希，照片已逻辑删除"))
        return bool(changed)
def _pin(secret,now):
    return str(int.from_bytes(hmac.new(bytes.fromhex(secret),str(int(now.timestamp())//60).encode(),hashlib.sha256).digest()[:8],"big")%1000000).zfill(6)
def open_exit(db,lid,minutes=10,now=None):
    now=now or datetime.now()
    if not 1<=minutes<=30:raise ValueError("签退窗口为1–30分钟。")
    with connect(db) as c:
        c.execute("BEGIN IMMEDIATE")
        l=c.execute("SELECT ends_at,closed_at FROM lessons WHERE id=?",(lid,)).fetchone()
        if not l or not (l["closed_at"] or stamp(now)>=l["ends_at"]):raise ValueError("先结束签到场次，再开启签退。")
        if c.execute("SELECT 1 FROM exit_windows WHERE lesson_id=?",(lid,)).fetchone():return False
        c.execute("INSERT INTO exit_windows VALUES(?,?,?,?)",(lid,stamp(now),stamp(now+timedelta(minutes=minutes)),secrets.token_hex(32)))
        c.execute("INSERT INTO audit(event,lesson_id,event_at,detail) VALUES(?,?,?,?)",("开启签退",lid,stamp(now),str(minutes)+"分钟"))
        return True
def exit_info(db,lid,now=None,teacher=False):
    now=now or datetime.now()
    with connect(db) as c:
        r=c.execute("SELECT * FROM exit_windows WHERE lesson_id=?",(lid,)).fetchone()
        if not r:return None
        total=c.execute("SELECT count(*) FROM lesson_checkins WHERE lesson_id=?",(lid,)).fetchone()[0]
        count=c.execute("SELECT count(*) FROM signouts WHERE lesson_id=?",(lid,)).fetchone()[0]
        info={"ends":r["ends_at"],"active":stamp(now)<r["ends_at"],"count":count,"total":total}
        if teacher and info["active"]:info["pin"]=_pin(r["secret"],now)
        return info
def signout(db,lid,sid,name,pin,now=None):
    now=now or datetime.now();sid=sid.strip()
    with connect(db) as c:
        c.execute("BEGIN IMMEDIATE")
        row=c.execute("SELECT a.recorded_at FROM lesson_checkins a JOIN students s USING(student_id) WHERE a.lesson_id=? AND a.student_id=? AND s.name=?",(lid,sid,normalize_name(name))).fetchone()
        if not row:return "未找到本人签到记录，不能签退。"
        if c.execute("SELECT 1 FROM signouts WHERE lesson_id=? AND student_id=?",(lid,sid)).fetchone():return "已签退，无需重复。"
        r=c.execute("SELECT * FROM exit_windows WHERE lesson_id=?",(lid,)).fetchone()
        if not r or stamp(now)>=r["ends_at"]:return "签退未开放或已截止。"
        pins=[_pin(r["secret"],now)]
        if int(now.timestamp())%60<5:pins.append(_pin(r["secret"],now-timedelta(minutes=1)))
        if not isinstance(pin,str) or not pin.isascii() or not any(hmac.compare_digest(pin,v) for v in pins):return "签退口令错误或已过期。"
        c.execute("INSERT INTO signouts VALUES(?,?,?)",(lid,sid,stamp(now)))
        c.execute("INSERT INTO audit(event,lesson_id,student_id,event_at,detail) VALUES(?,?,?,?,?)",("签退",lid,sid,stamp(now),"已确认签退"))
        return "签退成功："+stamp(now)
def exit_rows(db,lid):
    with connect(db) as c:
        rows=c.execute("""SELECT a.student_id,s.name,a.recorded_at,x.recorded_at AS out_at FROM lesson_checkins a
          JOIN students s USING(student_id) LEFT JOIN signouts x ON a.lesson_id=x.lesson_id AND a.student_id=x.student_id WHERE a.lesson_id=? ORDER BY a.student_id""",(lid,))
        return [{"学号":r["student_id"],"姓名":r["name"],"签到时间":r["recorded_at"],"签退时间":r["out_at"] or "",
                 "签到至签退分钟":round((datetime.fromisoformat(r["out_at"])-datetime.fromisoformat(r["recorded_at"])).total_seconds()/60,1) if r["out_at"] else ""} for r in rows]
def open_pulse(db,lid,question,minutes=20,now=None):
    now=now or datetime.now();question=question.strip()
    if not 3<=len(question)<=100 or not 1<=minutes<=60:raise ValueError("反馈题需3–100字，开放时长1–60分钟。")
    with connect(db) as c:
        if not c.execute("SELECT 1 FROM lessons WHERE id=?",(lid,)).fetchone():raise ValueError("场次不存在。")
        cur=c.execute("INSERT OR IGNORE INTO pulse_windows VALUES(?,?,?,?,?)",(lid,question,stamp(now),stamp(now+timedelta(minutes=minutes)),secrets.token_hex(32)))
        return bool(cur.rowcount)
def pulse_info(db,lid,now=None):
    with connect(db) as c:
        r=c.execute("SELECT question,ends_at FROM pulse_windows WHERE lesson_id=?",(lid,)).fetchone()
        if not r:return None
        counts={i:0 for i in range(1,6)}
        for score,n in c.execute("SELECT score,count(*) FROM pulse_responses WHERE lesson_id=? GROUP BY score",(lid,)):counts[score]=n
        n=sum(counts.values())
        return {"question":r["question"],"ends":r["ends_at"],"active":stamp(now)<r["ends_at"],"counts":counts,"n":n,"avg":round(sum(k*v for k,v in counts.items())/n,2) if n else None}
def pulse_vote(db,lid,sid,name,score,now=None):
    now=now or datetime.now();sid=sid.strip()
    if not isinstance(score,int) or not 1<=score<=5:return "请选择1–5分。"
    with connect(db) as c:
        c.execute("BEGIN IMMEDIATE")
        r=c.execute("SELECT * FROM pulse_windows WHERE lesson_id=?",(lid,)).fetchone()
        if not r or stamp(now)>=r["ends_at"]:return "反馈未开放或已截止。"
        if not c.execute("SELECT 1 FROM lesson_checkins a JOIN students s USING(student_id) WHERE a.lesson_id=? AND a.student_id=? AND s.name=?",(lid,sid,normalize_name(name))).fetchone():return "仅本场已签到学生可以反馈。"
        # 不保存明文学号及时间；教师界面仅显示汇总。数据库管理员持密钥仍可能重识别。
        token=hmac.new(bytes.fromhex(r["secret"]),sid.encode(),hashlib.sha256).hexdigest()
        cur=c.execute("INSERT OR IGNORE INTO pulse_responses VALUES(?,?,?)",(lid,token,score))
        return "反馈已提交，感谢参与。" if cur.rowcount else "该场次已提交反馈。"

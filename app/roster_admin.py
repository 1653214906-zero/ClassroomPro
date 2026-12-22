"""教师授权名单导入；不依赖第三方库，不记录名单内容或密码。"""
from __future__ import annotations
import csv, io, re, zipfile, xml.etree.ElementTree as ET, json, os, sqlite3, tempfile, secrets, time, hmac, shutil
from collections import Counter
from pathlib import Path
from core import normalize_name, connect
from web import Context, card, header, e, field, btn, hidden, table, link
import campus

MAX_UPLOAD=512*1024
MAX_UNZIP=8*1024*1024
MAX_ROWS=500
DB_RE=re.compile(r"classroom_(?:demo|class_[0-9a-f]{16})\.db")
NS="{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
REL="{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
PR="{http://schemas.openxmlformats.org/package/2006/relationships}"

def xml(z,name):
    b=z.read(name)
    if b'<!DOCTYPE' in b.upper() or b'<!ENTITY' in b.upper():raise ValueError("不支持包含DTD的工作簿。")
    return ET.fromstring(b)

def excel_rows(data):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        infos=z.infolist()
        if len(infos)>500 or sum(i.file_size for i in infos)>MAX_UNZIP:raise ValueError("Excel解压体积超过限制。")
        if len({x.filename for x in infos})!=len(infos):raise ValueError("Excel包含重复文件。")
        wb=xml(z,"xl/workbook.xml"); ws=wb.find(NS+"sheets")
        if ws is None or len(ws)!=1:raise ValueError("请使用仅有一个工作表的Excel名单。")
        rid=ws[0].get(REL+"id"); rel=xml(z,"xl/_rels/workbook.xml.rels")
        target=next((x.get("Target","") for x in rel if x.get("Id")==rid and x.get("TargetMode")!="External"),"")
        target=target.lstrip("/") if target.startswith("/") else "xl/"+target
        if not re.fullmatch(r"xl/worksheets/[A-Za-z0-9_.-]+\.xml",target):raise ValueError("无法识别工作表。")
        shared=[]
        if "xl/sharedStrings.xml" in z.namelist():
            shared=["".join(n.text or "" for n in x.iter(NS+"t")) for x in xml(z,"xl/sharedStrings.xml").findall(NS+"si")]
        rows=[]
        for row in xml(z,target).iter(NS+"row"):
            cells={};
            for c in row.findall(NS+"c"):
                col=re.match(r"([A-Z]+)[0-9]+$",c.get("r",""))
                if col is None:raise ValueError("无法识别Excel列。")
                v=c.find(NS+"v"); val=v.text or "" if v is not None else ""
                typ=c.get("t","n")
                if c.find(NS+"f") is not None:raise ValueError("名单不能含公式，请复制并粘贴为值。")
                if typ=="inlineStr": val="".join(n.text or "" for n in c.iter(NS+"t"))
                elif typ=="s":
                    if not val.isdigit() or int(val)>=len(shared):raise ValueError("Excel共享字符串异常。")
                    val=shared[int(val)]
                elif typ not in ("n","str"):raise ValueError("名单含不支持的单元格类型。")
                if val.strip():
                    if col[1] not in ("A","B"):raise ValueError("名单只允许学号和姓名两列。")
                    if typ=="n" and not val.isdigit():raise ValueError("请把学号设置为文本或普通整数，不使用科学计数法。")
                    cells[col[1]]=val
            if cells:rows.append([cells.get("A",""),cells.get("B","")])
            if len(rows)>MAX_ROWS+1:raise ValueError("最多导入500人。")
        return rows

def parse_roster(data,filename):
    if not data or len(data)>MAX_UPLOAD:raise ValueError("名单文件大小必须在512KB以内。")
    ext=Path(filename).suffix.lower()
    try:
        if ext==".xlsx":rows=excel_rows(data)
        elif ext==".csv":
            try:t=data.decode("utf-8-sig")
            except UnicodeDecodeError:t=data.decode("gb18030")
            rows=[r for r in csv.reader(io.StringIO(t),strict=True) if any(x.strip() for x in r)]
        else:raise ValueError("仅支持CSV或.xlsx（不支持老式.xls）。")
    except (UnicodeError,csv.Error,zipfile.BadZipFile,ET.ParseError,KeyError,IndexError,OverflowError):
        raise ValueError("无法读取名单文件，请检查格式。") from None
    if not rows or len(rows[0])!=2 or set(x.strip() for x in rows[0])!={"学号","姓名"}:raise ValueError("第一行须为学号、姓名，两列顺序不限。")
    i=[x.strip() for x in rows[0]].index("学号")
    out=[]; seen=set()
    for n,row in enumerate(rows[1:],2):
        if len(row)!=2:raise ValueError(f"第{n}行列数不正确。")
        sid=row[i].strip(); name=normalize_name(row[1-i])
        if not re.fullmatch(r"[0-9]{1,30}",sid):raise ValueError(f"第{n}行学号须为1至30位数字文本。")
        if sid in seen:raise ValueError(f"第{n}行学号重复；请修正后重新导入。")
        if not name or len(name)>50 or any(ord(ch)<32 for ch in name) or name.startswith(("=","+","-","@")):raise ValueError(f"第{n}行姓名为空或格式不正确。")
        seen.add(sid); out.append((sid,name))
    if not 1<=len(out)<=MAX_ROWS:raise ValueError("名单须为1至500人。")
    return out

def db_roster(db):
    with connect(db) as c:
        return [(r[0],r[1]) for r in c.execute("SELECT student_id,name FROM students ORDER BY student_id")]

def context_for(db,rows,password,instance,demo=False):
    with tempfile.TemporaryDirectory(prefix="cc-roster-") as tmp:
        path=Path(tmp)/"roster.csv"
        with path.open("w",encoding="utf-8-sig",newline="") as f:
            w=csv.writer(f);w.writerow(["学号","姓名"]);w.writerows(rows)
        return Context(db,path,password,demo=demo,cloud=True,instance_id=instance)

def get_active(root):
    p=root/"active_class.json"
    if not p.exists():return root/"classroom_demo.db"
    data=json.loads(p.read_text(encoding="utf-8")); name=data["db"]
    if not DB_RE.fullmatch(name) or name=="classroom_demo.db" or not (root/name).is_file():raise ValueError("Active class database missing or invalid.")
    return root/name

def set_active(root,name):
    tmp=root/("active-"+secrets.token_hex(8)+".tmp")
    with tmp.open("x",encoding="utf-8") as f:
        json.dump({"db":name},f);f.flush();os.fsync(f.fileno())
    os.replace(tmp,root/"active_class.json")
    fd=os.open(root,os.O_RDONLY)
    try:os.fsync(fd)
    finally:os.close(fd)

def replace_class(server,old,rows):
    # New generation; preserve the complete previous DB including historical records.
    # In-flight requests can finish on their original database, never on the new roster.
    with server.roster_lock:
        if server.context is not old:raise ValueError("名单已经变化，请重新登录并预览。")
        if set(rows)==set(db_roster(old.db)):raise ValueError("名单未变化，不需要替换。")
        root=server.roster_root
        if shutil.disk_usage(root).free<16*1024*1024:raise ValueError("剩余空间不足，请先下载存档并清理。")
        path=root/f"classroom_class_{secrets.token_hex(8)}.db"
        new=context_for(path,rows,old.password,old.instance_id)
        with connect(path) as c:
            if c.execute("PRAGMA integrity_check").fetchone()[0]!="ok" or c.execute("PRAGMA foreign_key_check").fetchone():raise ValueError("新库校验失败，旧库未被改动。")
            campus.audit(c,"名单导入",f"新班级 {len(rows)} 人；旧班级独立存档")
        set_active(root,path.name)
        server.context=new
        return new

class RosterAdminMixin:
    def admin_guard(self):
        if not self.session.get("teacher"):
            self.send_data("仅教师登录后可以操作名单。".encode(),403,"text/plain; charset=utf-8");return False
        return True

    def roster_page(self,message="",preview=None):
        body=header("名单管理","导入真实班级前，须取得学校对当前境外托管及个人信息处理的授权。")+card("<p>"+e(message)+"</p><p>当前登记人数："+str(self.ctx.count)+"；旧班级完整保留为独立数据库，历史不会冒充新学生的记录。替换后所有人重新登录、重新发放访问码；建议先下载备份并结束正在进行的课堂。</p>")
        if self.server.allow_roster:
            if preview:
                rows=preview["rows"]; dup=Counter(n for _,n in rows)
                body+=card(f"<h2>预览：{len(rows)} 人，{sum(c>1 for c in dup.values())} 组重名</h2>"+table([{"学号":s,"姓名":n,"提示":"同名，按学号区分" if dup[n]>1 else ""} for s,n in rows],["学号","姓名","提示"])+self.form("/roster-confirm",hidden("nonce",preview["nonce"])+field("再次输入教师密码","password",kind="password",extra="required maxlength=128")+ '<label><input type="checkbox" name="authorize" value="yes" required>我已取得学校授权，并确认旧班级独立归档、新班级从空业务记录开始</label>'+btn("确认替换名单","danger"))+link("取消并重新导入","/roster-admin"))
            else:
                body+=card("<h2>导入名单</h2>"+self.form("/roster-preview",'<label>名单文件（CSV 或 .xlsx）<input type="file" name="roster" accept=".csv,.xlsx" required></label><p>仅两列：学号、姓名；重名允许，重复学号拒绝。</p>'+btn("预览并检查"),multipart=True))
        else:body+=card("<p>真实名单导入未启用。经学校授权后，可在 Railway 添加 CHECKIN_ALLOW_REAL_ROSTER=1，再重新部署。</p>")
        paths=[p for p in self.server.roster_root.glob("classroom_*.db") if DB_RE.fullmatch(p.name) and p!=self.ctx.db]
        body+=card("<h2>历史班级存档</h2><p>仅教师可下载；存档不参与当前班级考勤。含私密数据，请安全保存。</p>"+("".join('<p>'+e(p.name)+' · '+str(p.stat().st_size)+' 字节 '+link("下载存档","/roster-archive?name="+p.name)+"</p>" for p in sorted(paths)) or "<p>暂无历史存档。</p>")+link("备份当前班级","/backup")+link("学生账户","/accounts"))
        self.layout("名单管理",body)

    def roster_get(self):
        self.initialize_request()
        if not self.admin_guard():return
        if self.route=="/roster-archive":
            name=self.query.get("name",""); path=self.server.roster_root/name
            if not DB_RE.fullmatch(name) or not path.is_file() or path==self.ctx.db:
                self.send_data(b"Not found",404,"text/plain");return
            with tempfile.TemporaryDirectory() as tmp:
                dest=Path(tmp)/"archive.db"
                from contextlib import closing
                with closing(sqlite3.connect(path)) as src, closing(sqlite3.connect(dest)) as dst:src.backup(dst)
                self.send_data(dest.read_bytes(),ctype="application/octet-stream",attachment=name)
        else:
            self.session.pop("roster_preview",None)
            self.roster_page()

    def roster_post(self):
        from email.parser import BytesParser
        from email.policy import default
        from urllib.parse import parse_qs
        self.initialize_request()
        if not self.admin_guard():return
        if not self.server.allow_roster:
            self.send_data(b"Roster import disabled",403,"text/plain");return
        try:
            n=int(self.headers.get("Content-Length","0"))
            if not 0<n<=MAX_UPLOAD+16384:raise ValueError("上传大小超过限制。")
            ct=self.headers.get("Content-Type",""); raw=self.rfile.read(n); data=None;filename=""
            if self.route=="/roster-preview":
                if not ct.startswith("multipart/form-data"):raise ValueError("请使用文件上传表单。")
                msg=BytesParser(policy=default).parsebytes(("Content-Type: "+ct+"\r\nMIME-Version: 1.0\r\n\r\n").encode()+raw)
                f={}
                for part in msg.iter_parts():
                    key=part.get_param("name",header="content-disposition")
                    if key not in ("csrf","roster") or key in f:raise ValueError("表单格式异常。")
                    val=part.get_payload(decode=True) or b""
                    f[key]=val
                    if key=="roster":data=val;filename=part.get_filename() or ""
                csrf=f.get("csrf",b"").decode()
            else:
                if not ct.startswith("application/x-www-form-urlencoded"):raise ValueError("确认表单格式异常。")
                f={k:v[-1] for k,v in parse_qs(raw.decode(),max_num_fields=8).items()}
                csrf=f.get("csrf","")
            if not hmac.compare_digest(csrf.encode(),self.session["csrf"].encode()):
                self.send_data(b"Invalid CSRF",403,"text/plain");return
            if self.route=="/roster-preview":
                self.session.pop("roster_preview",None)
                rows=parse_roster(data or b"",filename)
                preview={"rows":rows,"nonce":secrets.token_urlsafe(24),"expires":time.monotonic()+600}
                self.session["roster_preview"]=preview;self.roster_page(preview=preview);return
            p=self.session.pop("roster_preview",None)
            if not p or p["expires"]<time.monotonic() or not hmac.compare_digest(p["nonce"].encode(),f.get("nonce","").encode()):raise ValueError("预览已过期，请重新导入。")
            if f.get("authorize")!="yes":raise ValueError("必须确认授权。")
            if not self.ctx.permitted(("roster-confirm",self.client_ip),5) or not hmac.compare_digest(f.get("password","").encode(),self.ctx.password.encode()):raise ValueError("教师密码不正确或操作过频。")
            new=replace_class(self.server,self.ctx,p["rows"])
            self.ctx=new;self.token,self.session=new.activate("",True)
            self.portal_redirect("/accounts","名单替换成功。旧班级记录已独立归档，请重新发放学生访问码。")
        except (ValueError,UnicodeError,sqlite3.Error,OSError) as ex:
            # Avoid exposing private filesystem or SQL details.
            msg=str(ex) if isinstance(ex,ValueError) else "导入失败，原班级数据仍保留；请检查存储空间。"
            self.roster_page(msg)

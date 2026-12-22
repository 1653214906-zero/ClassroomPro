import io, re, json, http.client, tempfile, threading, unittest
from pathlib import Path
from test_railway_deploy import Client,PASS,DOMAIN,SID
from railway_entry import make_server
from roster_admin import parse_roster,db_roster,replace_class
from core import connect
import campus,smart
DATA="学号,姓名\n700000000001,测试同名\n700000000002,测试同名\n".encode()
def upload(c,data=DATA,filename="test.csv",csrf=None):
    if csrf is None:csrf=re.search(r'name="csrf" value="([^"]+)"',c.req("/roster-admin")[1]).group(1)
    boundary="RosterBoundaryTest"; raw=(f"--{boundary}\r\nContent-Disposition: form-data; name=\"csrf\"\r\n\r\n{csrf}\r\n--{boundary}\r\nContent-Disposition: form-data; name=\"roster\"; filename=\"{filename}\"\r\nContent-Type: application/octet-stream\r\n\r\n").encode()+data+f"\r\n--{boundary}--\r\n".encode()
    h=dict(c.headers);h["Cookie"]=c.cookie;h["Content-Type"]="multipart/form-data; boundary="+boundary
    conn=http.client.HTTPConnection("127.0.0.1",c.port,timeout=10);conn.request("POST","/roster-preview",raw,h);r=conn.getresponse();res=(r.status,r.read().decode());conn.close();return res
def confirm(c,html,**kwargs):
    csrf=re.search(r'name="csrf" value="([^"]+)"',html).group(1)
    nonce=re.search(r'name="nonce" value="([^"]+)"',html).group(1)
    f=dict(csrf=csrf,nonce=nonce,password=PASS,authorize="yes");f.update(kwargs)
    return c.req("/roster-confirm",f)
class ParserTest(unittest.TestCase):
    def test_csv_duplicate_name_and_ids(self):
        self.assertEqual(len(parse_roster(DATA,"test.csv")),2)
        with self.assertRaises(ValueError):parse_roster("学号,姓名\n1,甲\n1,乙".encode(),"x.csv")
    def test_csv_reverse_gb18030(self):
        self.assertEqual(parse_roster("姓名,学号\n测试,0001".encode("gb18030"),"x.csv"),[("0001","测试")])
    def test_invalid_file_and_data(self):
        for data,name in [(b"x","x.xlsx"),(b"x","x.xls"),("学号,姓名\n1,=1+1".encode(),"x.csv"),("学号,姓名\n1E+10,测试".encode(),"x.csv"),(b"x"*600000,"x.csv")]:
            with self.assertRaises(ValueError):parse_roster(data,name)
    def test_xlsx(self):
        # Construct a real Excel workbook using openpyxl if installed; no runtime dependency.
        from openpyxl import Workbook
        wb=Workbook();ws=wb.active;ws.append(["学号","姓名"]);ws.append(["0001","测试同名"]);ws.append([700000000002,"测试同名"])
        b=io.BytesIO();wb.save(b)
        self.assertEqual(parse_roster(b.getvalue(),"x.xlsx"),[("0001","测试同名"),("700000000002","测试同名")])
        ws["B2"]="=1+1";b=io.BytesIO();wb.save(b)
        with self.assertRaises(ValueError):parse_roster(b.getvalue(),"x.xlsx")
class HTTPTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name);self.server=None
    def start(self,allow=True):
        self.server=make_server(self.root,PASS,0,"127.0.0.1",DOMAIN,allow_roster=allow)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
        self.t=Client(self.server.server_address[1]);self.s=Client(self.server.server_address[1],"203.0.113.50")
    def stop(self):
        if self.server:self.server.shutdown();self.server.server_close();self.thread.join(3);self.server=None
    def tearDown(self):self.stop()
    def test_disabled_and_roles(self):
        self.start(False)
        self.assertEqual(self.s.req("/roster-admin")[0],403)
        self.assertEqual(upload(self.s,csrf="bad")[0],403)
        self.t.teacher();self.assertIn("未启用",self.t.req("/roster-admin")[1])
        self.assertEqual(upload(self.t,csrf="bad")[0],403)
    def test_preview_csrf_authorization(self):
        self.start();self.t.teacher()
        self.assertEqual(upload(self.t,csrf="bad")[0],403)
        _,page=upload(self.t);self.assertIn("重名",page)
        self.assertTrue(self.server.context.demo)
        _,page=confirm(self.t,page,authorize="")
        self.assertIn("必须确认授权",page);self.assertTrue(self.server.context.demo)
        _,page=upload(self.t);_,page=confirm(self.t,page,password="wrong")
        self.assertIn("教师密码不正确",page);self.assertTrue(self.server.context.demo)
    def test_switch_preserves_demo_new_login_restart_privacy(self):
        self.start();self.t.teacher();oldcode=self.t.issue();self.s.student(oldcode)
        old=self.server.context;oldid=smart.create_lesson(old.db,"旧课堂",5,30)
        _,page=upload(self.t);self.assertIn("700000000001",page)
        _,body=confirm(self.t,page);self.assertIn("名单替换成功",body)
        new=self.server.context;self.assertFalse(new.demo);self.assertNotEqual(old.db,new.db)
        self.assertEqual(new.instance_id,old.instance_id)
        with connect(old.db) as c:self.assertEqual(c.execute("SELECT count(*) FROM lessons").fetchone()[0],1)
        with connect(new.db) as c:self.assertEqual(c.execute("SELECT count(*) FROM lessons").fetchone()[0],0)
        self.assertNotIn("演示学生01 的个人中心",self.s.req("/me")[1])
        code=campus.issue_account(new.db,"700000000001")
        self.assertIn("测试同名 的个人中心",self.s.student(code,"700000000001")[1])
        self.assertNotIn("700000000002",self.s.req("/class-roster")[1])
        self.assertEqual(self.s.req("/roster-archive?name=classroom_demo.db")[0],403)
        self.assertIn("classroom_demo.db",self.t.req("/roster-admin")[1])
        self.assertEqual(len(db_roster(new.db)),2)
        self.stop();self.start();self.assertEqual(self.server.context.db,new.db)
        self.assertIn("测试同名 的个人中心",self.s.student(code,"700000000001")[1])
        self.assertFalse(json.loads(self.s.req("/healthz")[1])["demo"])
    def test_replacement_again_and_stale_context(self):
        self.start();old=self.server.context;new=replace_class(self.server,old,[("700000000001","测试甲")])
        with self.assertRaises(ValueError):replace_class(self.server,old,[("700000000002","测试乙")])
        with self.assertRaises(ValueError):replace_class(self.server,new,[("700000000001","测试甲")])
        newer=replace_class(self.server,new,[("700000000002","测试乙")])
        self.assertTrue(old.db.exists());self.assertTrue(new.db.exists());self.assertTrue(newer.db.exists())
if __name__=="__main__":unittest.main()

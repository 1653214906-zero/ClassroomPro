"""Cross-device acceptance: independent cookies and distinct simulated remote IPs.

One and only one centralized SQLite database. HTTP upstream test speaks the same
protocol as the HTTPS reverse proxy, not a claim of actual Internet deployment.
No real student names or credential values are printed.
"""
import http.client,json,re,sqlite3,tempfile,threading,unittest,urllib.parse
from pathlib import Path
from datetime import datetime
import campus,smart
from web import Context,Handler
from cloud_entry import BoundedServer
from db_migration import import_backup
from core import connect
ROSTER=Path(__file__).parent/"mobile_demo.csv"
SID="900000000001"
PASS="online-test-password-not-deployed"
INSTANCE="6A3F125D"
class Client:
    def __init__(self,port,ip):
        self.port=port;self.ip=ip;self.cookie=""
    def req(self,path,fields=None,follow=True):
        h={"X-Forwarded-Proto":"https","X-Real-IP":self.ip}
        if self.cookie:h["Cookie"]=self.cookie
        if fields is not None:h["Content-Type"]="application/x-www-form-urlencoded"
        c=http.client.HTTPConnection("127.0.0.1",self.port,timeout=10)
        c.request("GET" if fields is None else "POST",path,urllib.parse.urlencode(fields) if fields is not None else None,h)
        r=c.getresponse();body=r.read().decode();ck=r.getheader("Set-Cookie");code=r.status;loc=r.getheader("Location");c.close()
        if ck:
            assert "Secure" in ck and "HttpOnly" in ck
            self.cookie=ck.split(";")[0]
        if follow and code in (302,303):return self.req(loc)
        return code,body
    def csrf(self,path):
        return re.search(r'name="csrf" value="([^"]+)"',self.req(path)[1]).group(1)
    def post(self,path,form_path,**fields):
        fields["csrf"]=self.csrf(form_path);return self.req(path,fields)
    def teacher(self):
        return self.post("/login","/teacher",password=PASS)
    def issue(self,sid=SID):
        status,body=self.post("/account-issue","/accounts",sid=sid)
        assert status==200
        return re.search(r'<code class="access-code">([^<]+)</code>',body).group(1)
    def student(self,code,sid=SID):
        return self.post("/student-login","/student-account",sid=sid,code=code)

class SharedTest(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.db=self.root/"online.db";self.server=None
    def start(self,db=None):
        self.ctx=Context(db or self.db,ROSTER,PASS,cloud=True,instance_id=INSTANCE)
        self.server=BoundedServer(("127.0.0.1",0),Handler);self.server.context=self.ctx
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
        self.teacher=Client(self.server.server_address[1],"198.51.100.10")
        self.student=Client(self.server.server_address[1],"203.0.113.20")
        self.other=Client(self.server.server_address[1],"198.51.100.30")
    def stop(self):
        if self.server:
            self.server.shutdown();self.server.server_close();self.thread.join(3);self.server=None
    def tearDown(self):self.stop()
    def test_01_independent_clients_issue_and_login(self):
        self.start()
        self.assertIn("教师验证成功",self.teacher.teacher()[1])
        code=self.teacher.issue()
        self.assertNotEqual(self.teacher.cookie,self.student.cookie)
        status,body=self.student.student(code)
        self.assertEqual(status,200);self.assertIn("林一 的个人中心",body)
        self.assertIn(INSTANCE,body)
        self.assertNotEqual(self.teacher.cookie,self.student.cookie)
        self.assertNotIn("本次新发放访问码",self.student.req("/accounts")[1])
    def test_02_sign_in_immediately_visible_to_teacher(self):
        self.start();self.teacher.teacher();code=self.teacher.issue();self.student.student(code)
        self.teacher.post("/create","/teacher",title="联机验收课堂",late=5,duration=30)
        with connect(self.db) as c:lid=c.execute("SELECT id FROM lessons").fetchone()[0]
        pin=smart.current_pin(self.db,lid,datetime.now())[0]
        _,body=self.student.post("/sign","/?id="+str(lid),id=lid,sid=SID,name="林一",pin=pin)
        self.assertIn("签到成功",body)
        _,body=self.teacher.req("/teacher?id="+str(lid))
        self.assertIn("联机验收课堂",body);self.assertIn("准时",body)
        self.assertIn(SID,body)
    def test_03_reset_revokes_existing_remote_session(self):
        self.start();self.teacher.teacher();old=self.teacher.issue();self.student.student(old)
        new=self.teacher.issue();self.assertNotEqual(old,new)
        self.assertNotIn("林一 的个人中心",self.student.req("/me")[1])
        self.assertIn("访问码无效",self.other.student(old)[1])
        self.assertIn("林一 的个人中心",self.other.student(new)[1])
    def test_04_server_restart_keeps_remote_access_code(self):
        self.start();self.teacher.teacher();code=self.teacher.issue()
        self.stop();self.start()
        self.assertIn("林一 的个人中心",self.student.student(code)[1])
        status,body=self.other.req("/healthz");self.assertEqual(status,200)
        health=json.loads(body);self.assertEqual(health["instance"],INSTANCE);self.assertEqual(health["mode"],"online")
        self.assertEqual(self.other.cookie,"")
        self.assertNotIn(SID,body)
    def test_05_old_backup_import_preserves_access_code(self):
        offline=self.root/"offline.db";Context(offline,ROSTER,"offline-password",desktop=True)
        old=campus.issue_account(offline,SID)
        lid=smart.create_lesson(offline,"历史课程",5,30)
        pin=smart.current_pin(offline,lid,datetime.now())[0]
        self.assertIn("签到成功",smart.lesson_sign(offline,lid,SID,"林一",pin))
        counts=import_backup(offline,ROSTER,self.db)
        self.assertEqual(counts["students"],5);self.assertEqual(counts["student_accounts"],1)
        self.start();self.assertIn("林一 的个人中心",self.student.student(old)[1])
        self.teacher.teacher();self.assertIn("历史课程",self.teacher.req("/teacher?id="+str(lid))[1])
    def test_06_import_refuses_overwrite_and_other_roster(self):
        old=self.root/"old.db";Context(old,ROSTER,"offline-password",desktop=True)
        import_backup(old,ROSTER,self.db)
        before=self.db.read_bytes()
        with self.assertRaises(FileExistsError):import_backup(old,ROSTER,self.db)
        self.assertEqual(before,self.db.read_bytes())
        with self.assertRaises(ValueError):import_backup(old,Path(__file__).parent.parent/"demo_roster.csv",self.root/"wrong.db")
        self.assertFalse((self.root/"wrong.db").exists())
    def test_07_anonymous_health_and_role_isolation(self):
        self.start();self.teacher.teacher();code=self.teacher.issue();self.student.student(code)
        self.assertNotIn(SID,self.other.req("/class-roster")[1])
        self.assertNotIn("本次新发放访问码",self.student.req("/accounts")[1])
        _,raw=self.other.req("/healthz");self.assertNotIn(code,raw);self.assertNotIn(PASS,raw)
if __name__=="__main__":unittest.main()

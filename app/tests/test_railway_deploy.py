from __future__ import annotations
import http.client,json,re,tempfile,threading,unittest,urllib.parse
from pathlib import Path
from core import connect
from railway_entry import make_server
from datetime import datetime
import smart
PASS="Private-TEST-ONLY-password"
DOMAIN="classroom-demo-test.up.railway.app"
SID="990000000001"
class Client:
    def __init__(self,port,ip="198.51.100.20"):
        self.port=port;self.cookie="";self.headers={"X-Forwarded-Proto":"https","X-Real-IP":ip,"X-Railway-Edge":"test-edge","X-Forwarded-Host":DOMAIN}
    def req(self,path,fields=None,headers=None,follow=True):
        h=self.headers.copy() if headers is None else headers.copy()
        if self.cookie:h["Cookie"]=self.cookie
        if fields is not None:h["Content-Type"]="application/x-www-form-urlencoded"
        c=http.client.HTTPConnection("127.0.0.1",self.port,timeout=10)
        c.request("GET" if fields is None else "POST",path,urllib.parse.urlencode(fields) if fields is not None else None,h)
        r=c.getresponse();body=r.read().decode();ck=r.getheader("Set-Cookie");status=r.status;loc=r.getheader("Location");c.close()
        if ck:
            assert "Secure" in ck and "HttpOnly" in ck
            self.cookie=ck.split(";")[0]
        if follow and status in (302,303):return self.req(loc)
        return status,body
    def post(self,path,form_path,**fields):
        fields["csrf"]=re.search(r'name="csrf" value="([^"]+)"',self.req(form_path)[1]).group(1)
        return self.req(path,fields)
    def teacher(self):return self.post("/login","/teacher",password=PASS)
    def issue(self):
        status,body=self.post("/account-issue","/accounts",sid=SID)
        assert status==200
        return re.search(r'<code class="access-code">([^<]+)</code>',body).group(1)
    def student(self,code,sid=SID):return self.post("/student-login","/student-account",sid=sid,code=code)
class RailwayTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name);self.server=None
    def start(self):
        self.server=make_server(self.root,PASS,0,"127.0.0.1",DOMAIN)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
        self.teacher=Client(self.server.server_address[1]);self.student=Client(self.server.server_address[1],"203.0.113.40")
    def stop(self):
        if self.server:
            self.server.shutdown();self.server.server_close();self.thread.join(3);self.server=None
    def tearDown(self):self.stop()
    def test_01_health_and_ingress(self):
        self.start()
        status,body=self.teacher.req("/healthz",headers={});self.assertEqual(status,200)
        self.assertTrue(json.loads(body)["demo"]);self.assertNotIn(SID,body);self.assertFalse(self.teacher.cookie)
        self.assertEqual(self.teacher.req("/home",headers={})[0],403)
        for key,value in [("X-Forwarded-Proto","http"),("X-Forwarded-Host","evil.example"),("X-Railway-Edge",""),("X-Real-IP","not-ip")]:
            h=dict(self.teacher.headers);h[key]=value
            self.assertEqual(self.teacher.req("/home",headers=h)[0],403)
        self.assertEqual(self.teacher.req("/home")[0],200)
    def test_02_real_shared_database_demo(self):
        self.start()
        self.assertIn("教师验证成功",self.teacher.teacher()[1]);code=self.teacher.issue()
        self.assertIn("演示学生01 的个人中心",self.student.student(code)[1])
        self.assertNotEqual(self.teacher.cookie,self.student.cookie)
        self.teacher.post("/create","/teacher",title="课堂测试",late=5,duration=30)
        with connect(self.root/"classroom_demo.db") as c:
            lid=c.execute("SELECT id FROM lessons").fetchone()[0]
            self.assertEqual(c.execute("SELECT count(*) FROM students").fetchone()[0],57)
        pin=smart.current_pin(self.root/"classroom_demo.db",lid,datetime.now())[0]
        _,body=self.student.post("/sign","/?id="+str(lid),id=lid,sid=SID,name="演示学生01",pin=pin)
        self.assertIn("签到成功",body)
        self.assertIn("准时",self.teacher.req("/teacher?id="+str(lid))[1])
        instance=json.loads(self.teacher.req("/healthz")[1])["instance"]
        self.stop();self.start()
        self.assertEqual(json.loads(self.teacher.req("/healthz")[1])["instance"],instance)
        self.assertIn("演示学生01 的个人中心",self.student.student(code)[1])
        self.teacher.teacher();self.assertIn("准时",self.teacher.req("/teacher?id="+str(lid))[1])
    def test_03_invalid_password_and_missing_dir_rejected(self):
        with self.assertRaises(ValueError):make_server(self.root,"short",0)
        with self.assertRaises(ValueError):make_server(self.root/"no",PASS,0)
    def test_04_57_students_same_nat_can_login(self):
        import campus
        self.start()
        for i in range(1,58):
            sid=f"99000000{i:04d}"
            code=campus.issue_account(self.root/"classroom_demo.db",sid)
            c=Client(self.server.server_address[1],"203.0.113.40")
            self.assertIn(f"演示学生{i:02d} 的个人中心",c.student(code,sid)[1])
    def test_05_other_roster_rejected(self):
        from core import initialize
        initialize(self.root/"classroom_demo.db",Path(__file__).parent/"mobile_demo.csv")
        with self.assertRaises(ValueError):make_server(self.root,PASS,0)
if __name__=="__main__":unittest.main()

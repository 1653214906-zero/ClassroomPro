"""Cloud mode routes, role isolation and HTTPS proxy simulation.
Uses a temporary fictional roster, no real class data.
"""
import unittest,tempfile,threading,http.client,re,urllib.parse
from pathlib import Path
from web import Context
from cloud_entry import BoundedServer
from web import Handler
import campus,smart
from datetime import datetime

class CloudModeTest(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory();self.addCleanup(d.cleanup)
        self.ctx=Context(Path(d.name)/"demo.db",Path(__file__).parent/"mobile_demo.csv","cloud-demo-test-password",cloud=True)
        self.server=BoundedServer(("127.0.0.1",0),Handler)
        self.server.context=self.ctx
        threading.Thread(target=self.server.serve_forever,daemon=True).start()
        self.addCleanup(self.server.server_close);self.addCleanup(self.server.shutdown)
        self.cookie=""
    def req(self,path,fields=None,https=True):
        c=http.client.HTTPConnection("127.0.0.1",self.server.server_address[1],timeout=5)
        h={"X-Forwarded-Proto":"https" if https else "http","X-Real-IP":"198.51.100.5"}
        if self.cookie:h["Cookie"]=self.cookie
        data=None
        if fields is not None:h["Content-Type"]="application/x-www-form-urlencoded";data=urllib.parse.urlencode(fields).encode()
        c.request("GET" if fields is None else "POST",path,data,h)
        r=c.getresponse();out=r.read().decode();cookie=r.getheader("Set-Cookie","")
        if cookie:self.cookie=cookie.split(";")[0];self.assertIn("; Secure",cookie);self.assertIn("HttpOnly",cookie)
        status=r.status;c.close()
        return status,out
    def csrf(self,p):
        _,s=self.req(p);return re.search(r'name="csrf" value="([^"]+)"',s).group(1)
    def test_01_http_proxy_gate(self):
        self.assertEqual(self.req("/home",https=False)[0],403)
        self.assertEqual(self.req("/home")[0],200)
        self.assertIn("班级智慧课堂",self.req("/home")[1])
    def test_02_anonymous_privacy(self):
        for p in ("/home","/class-roster","/daily","/","/accounts","/data"):
            _,s=self.req(p)
            self.assertNotIn("900000000001",s);self.assertNotIn("林一",s)
    def test_03_anonymous_lookup_rejected(self):
        csrf=self.csrf("/student-account")
        self.assertEqual(self.req("/lookup",{"csrf":csrf,"name":"林一"})[0],403)
    def test_04_teacher_roster_complete(self):
        self.req("/login",{"csrf":self.csrf("/teacher"),"password":"cloud-demo-test-password"})
        _,s=self.req("/class-roster")
        self.assertIn("900000000001",s);self.assertIn("900000000004",s)
    def test_05_student_mask_and_no_other_lookup(self):
        code=campus.issue_account(self.ctx.db,"900000000001")
        self.req("/student-login",{"csrf":self.csrf("/student-account"),"sid":"900000000001","code":code})
        _,s=self.req("/class-roster")
        self.assertIn("900000000001",s);self.assertNotIn("900000000004",s);self.assertIn("••••••0004",s)
        _,s=self.req("/lookup",{"csrf":self.csrf("/daily"),"name":"林一"})
        self.assertIn("900000000001",s);self.assertNotIn("900000000004",s)
        _,s=self.req("/lookup",{"csrf":self.csrf("/daily"),"name":"陈安"})
        self.assertNotIn("900000000002",s)
    def test_06_unlinked_legacy_sign_requires_account(self):
        lid=smart.create_lesson(self.ctx.db,"临时课堂",5,30)
        pin=smart.current_pin(self.ctx.db,lid,datetime.now())[0]
        f={"csrf":self.csrf("/student-account"),"id":lid,"name":"林一","sid":"900000000001","pin":pin}
        self.assertEqual(self.req("/sign",f)[0],403)

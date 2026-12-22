"""新增场次风控与 HTTP 集成测试；所有写操作使用临时数据库。"""
import csv, io, tempfile, unittest, threading, re, urllib.request, urllib.parse, urllib.error, http.cookiejar
from unittest.mock import patch
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timedelta
from pathlib import Path
from core import initialize,connect,attendance
import smart
from web import Context,create_server,seed_demo

BASE=Path(__file__).resolve().parents[1]
T=datetime(2026,12,20,8,0,10)

class SmartTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.db=Path(self.tmp.name)/"test.db";initialize(self.db,BASE/"tests/mobile_demo.csv");smart.init_smart(self.db)
        self.sid="900000000001";self.name="林一"
        self.lid=smart.create_lesson(self.db,"课堂 A",5,15,T)
    def pin(self,t=T):return smart.current_pin(self.db,self.lid,t)[0]
    def sign(self,t=T,sid=None,name=None,pin=None):
        return smart.lesson_sign(self.db,self.lid,sid or self.sid,name or self.name,self.pin(t) if pin is None else pin,t)
    def test_01_invalid_window(self):
        with self.assertRaises(ValueError):smart.create_lesson(self.db,"test",10,5,T)
    def test_02_snapshot(self):
        with connect(self.db) as c:c.execute("INSERT INTO students VALUES('1','新成员')")
        self.assertEqual(smart.lesson_report(self.db,self.lid,T)["total"],5)
    def test_03_right_pin(self):
        self.assertTrue(self.sign().startswith("签到成功：准时"))
    def test_04_wrong_pin(self):
        wrong="000000" if self.pin()!="000000" else "111111"
        self.assertIn("口令不正确",self.sign(pin=wrong))
    def test_05_previous_slot_expired(self):
        now=T+timedelta(minutes=2)
        with patch("smart._pin",side_effect=lambda lesson,slot: str(slot%1000000).zfill(6)):
            self.assertIn("口令不正确",self.sign(now,pin=self.pin()))
    def test_06_previous_slot_grace(self):
        now=T.replace(second=0)+timedelta(minutes=1,seconds=2)
        self.assertTrue(self.sign(now,pin=self.pin()).startswith("签到成功"))
    def test_07_invalid_identity(self):
        self.assertIn("不匹配",self.sign(name="不匹配"))
    def test_08_duplicate(self):
        self.sign();self.assertIn("已签到",self.sign())
    def test_09_multiple_sessions_same_day(self):
        self.sign()
        lid=smart.create_lesson(self.db,"课堂 B",5,15,T);pin,_=smart.current_pin(self.db,lid,T)
        self.assertIn("签到成功",smart.lesson_sign(self.db,lid,self.sid,self.name,pin,T))
        self.assertEqual(attendance(self.db,T.date())["已签到"],0)
    def test_10_late_boundary(self):
        self.assertTrue(self.sign(T+timedelta(minutes=5)).startswith("签到成功：迟到"))
    def test_11_end_boundary(self):
        self.assertIn("截止",self.sign(T+timedelta(minutes=15),pin="123456"))
        self.assertIsNone(smart.current_pin(self.db,self.lid,T+timedelta(minutes=15))[0])
    def test_12_manual_close(self):
        self.assertTrue(smart.close_lesson(self.db,self.lid,T+timedelta(minutes=2)))
        self.assertFalse(smart.close_lesson(self.db,self.lid,T+timedelta(minutes=3)))
        self.assertEqual(smart.lesson_report(self.db,self.lid,T+timedelta(minutes=3))["counts"]["缺勤"],5)
    def test_13_makeup_only_after_close(self):
        self.assertIn("未截止",smart.request_makeup(self.db,self.lid,self.sid,self.name,"手机故障",T))
    def request(self):
        t=T+timedelta(minutes=16);msg=smart.request_makeup(self.db,self.lid,self.sid,self.name,"手机故障",t)
        self.assertIn("已提交",msg);return smart.requests(self.db,self.lid)[0]["id"],t
    def test_14_approval_and_audit(self):
        rid,t=self.request()
        self.assertTrue(smart.review(self.db,rid,True,"现场核实",t))
        self.assertEqual(smart.lesson_report(self.db,self.lid,t)["counts"]["补签"],1)
        self.assertIn("已通过",smart.personal_status(self.db,self.lid,self.sid,self.name))
        self.assertTrue(any(x["事件"]=="补签审核" for x in smart.audit_rows(self.db)))
    def test_15_reject(self):
        rid,t=self.request();self.assertTrue(smart.review(self.db,rid,False,"未能核实",t))
        self.assertEqual(smart.lesson_report(self.db,self.lid,t)["counts"]["缺勤"],5)
    def test_16_duplicate_review(self):
        rid,t=self.request();smart.review(self.db,rid,True,"现场核实",t)
        self.assertFalse(smart.review(self.db,rid,False,"重复提交",t))
    def test_17_concurrent_signup(self):
        with ThreadPoolExecutor(max_workers=8) as p:results=list(p.map(lambda n:self.sign(),range(12)))
        self.assertEqual(sum(x.startswith("签到成功") for x in results),1)
    def test_18_concurrent_review(self):
        rid,t=self.request()
        with ThreadPoolExecutor(max_workers=6) as p:results=list(p.map(lambda n:smart.review(self.db,rid,True,"现场核实",t),range(8)))
        self.assertEqual(sum(results),1)
    def test_19_active_excluded(self):
        self.assertEqual(smart.insights(self.db,T)["sessions"],0)
    def test_20_explainable_attention(self):
        smart.close_lesson(self.db,self.lid,T+timedelta(minutes=1))
        lid=smart.create_lesson(self.db,"B",5,15,T+timedelta(minutes=2))
        smart.close_lesson(self.db,lid,T+timedelta(minutes=3))
        d=smart.insights(self.db,T+timedelta(minutes=4))
        self.assertEqual(d["sessions"],2);self.assertEqual(len(d["attention"]),5)
        self.assertEqual(d["rate"],0)
    def test_21_safe_csv(self):
        data=smart.csv_rows([{"课程":"=1+1","姓名":"林一"}],["课程","姓名"]).decode("utf-8-sig")
        self.assertIn("'=1+1",data)
    def test_22_demo_no_daily_fabrication(self):
        seed_demo(self.db);self.assertEqual(attendance(self.db,T.date())["已签到"],0)

class HttpTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.ctx=Context(Path(self.tmp.name)/"demo.db",BASE/"tests/mobile_demo.csv","teacher123",True)
        self.server=create_server(self.ctx)
        th=threading.Thread(target=self.server.serve_forever,daemon=True);th.start()
        self.addCleanup(self.server.server_close);self.addCleanup(self.server.shutdown)
        self.base="http://127.0.0.1:"+str(self.server.server_address[1])
        self.client=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    def get(self,path):
        with self.client.open(self.base+path) as r:return r.read().decode("utf-8-sig")
    def post(self,path,html,**data):
        token=re.search(r'name="csrf" value="([^"]+)"',html).group(1)
        with self.client.open(self.base+path,urllib.parse.urlencode({"csrf":token,**data}).encode()) as r:return r.read().decode("utf-8-sig")
    def login(self):return self.post("/login",self.get("/teacher"),password="teacher123")
    def test_23_get_unauthorized(self):
        self.assertIn("教师口令",self.get("/export?day=2026-12-20"))
        self.assertIn("教师口令",self.get("/project?id=1"))
    def test_24_invalid_csrf(self):
        with self.assertRaises(urllib.error.HTTPError) as cm:self.client.open(self.base+"/login",b"csrf=wrong&password=teacher123")
        self.assertEqual(cm.exception.code,403)
    def test_25_full_http_flow(self):
        html=self.login();self.assertIn("发布签到场次",html)
        html=self.post("/create",html,title="集成演示",late=5,duration=15)
        lid=smart.lessons(self.ctx.db)[0]["id"];pin,_=smart.current_pin(self.ctx.db,lid)
        self.assertIn(pin,html)
        stu=self.get("/?id="+str(lid))
        self.assertIn("签到成功",self.post("/sign",stu,id=lid,sid="900000000001",name="林一",pin=pin))
        self.assertIn("已签到",self.post("/sign",stu,id=lid,sid="900000000001",name="林一",pin=pin))
        self.assertIn("场次名单与记录",self.get("/teacher?id="+str(lid)))
        self.assertIn("投影模式",self.get("/project?id="+str(lid)))
        self.assertIn("准时",self.get("/lesson-export?id="+str(lid)))
        self.assertIn("场次已结束",self.post("/close",self.get("/teacher?id="+str(lid)),id=lid))
        self.assertIn("补签申请已提交",self.post("/makeup",self.get("/?id="+str(lid)),id=lid,sid="900000000002",name="陈安",reason="手机临时故障"))
        rid=smart.requests(self.ctx.db,lid)[0]["id"]
        self.assertIn("审核完成",self.post("/review",self.get("/teacher?id="+str(lid)),rid=rid,lid=lid,decision="approve",note="现场核实"))
        self.assertIn("补签",self.get("/lesson-export?id="+str(lid)))
        self.assertIn("逐场出勤率",self.get("/insights"))
    def test_26_legacy_http(self):
        html=self.get("/daily")
        html=self.post("/lookup",html,name="林一")
        self.assertIn("找到 2 条",html)
        html=self.post("/daily-sign",html,name="林一",sid="900000000001")
        self.assertIn("签到成功",html)
        self.assertIn("已经签到",self.post("/daily-sign",html,name="林一",sid="900000000001"))
    def test_27_logout(self):
        html=self.login();self.post("/logout",html)
        self.assertIn("教师口令",self.get("/audit"))
    def test_28_unauthorized_mutation(self):
        html=self.get("/")
        # 未发布场次，首页不含表单，使用教师登录页中的匿名 CSRF。
        html=self.get("/teacher")
        self.assertIn("教师口令",self.post("/create",html,title="越权",late=5,duration=15))
        self.assertFalse(smart.lessons(self.ctx.db))

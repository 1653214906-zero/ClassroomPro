"""原创策略沙盘的边界、目标求解、选样限制与隔离测试。"""
import tempfile,unittest,threading,urllib.request,urllib.parse,http.cookiejar,re
from pathlib import Path
from datetime import datetime,timedelta
from core import initialize,connect
import smart,campus,lab,evidence
from web import Context,create_server
BASE=Path(__file__).resolve().parents[1]
T=datetime(2026,12,20,8,0)
SID="900000000001"
class LabTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);self.db=Path(tmp.name)/"lab.db"
        initialize(self.db,BASE/"tests/mobile_demo.csv");smart.init_smart(self.db)
        self.lid=smart.create_lesson(self.db,"合成位置场次",5,15,T,mode="geo",latitude=0,longitude=0,radius=100,max_accuracy=50)
    def test_01_rounding_uncertainty(self):self.assertEqual(lab.compare([(70,30)],100,50),{"n":1,"yes":0,"no":0,"uncertain":1})
    def test_02_accuracy_gate(self):self.assertEqual(lab.compare([(5,60)],100,50)["no"],1)
    def test_03_true_pass(self):self.assertEqual(lab.compare([(20,20)],100,50)["yes"],1)
    def test_04_distance_gate(self):self.assertEqual(lab.compare([(95,10)],100,50)["no"],1)
    def test_05_empty_sample_no_recommendation(self):self.assertIsNone(lab.sandbox(self.db,self.lid,100,50,90)["recommend"])
    def test_06_target_minimum(self):
        data=[(10,10),(30,10),(50,10),(70,10)]
        radius=lab.recommend(data,20,75)
        self.assertEqual(radius,61)
        self.assertEqual(lab.compare(data,radius,20)["yes"],3)
        self.assertLess(lab.compare(data,radius-1,20)["yes"],3)
    def test_07_infeasible_precision(self):self.assertIsNone(lab.recommend([(1,60),(1,70),(1,10)],50,100))
    def test_08_parameter_validation(self):
        for v in [(float("nan"),5,90),(10,5,90),(50,60,90),(50,5,101)]:
            with self.assertRaises(ValueError):lab.validate(*v)
    def test_09_read_only_replay(self):
        pin=smart.current_pin(self.db,self.lid,T)[0]
        self.assertIn("签到成功",smart.lesson_sign(self.db,self.lid,SID,"林一",pin,T,location={"lat":0,"lon":0,"accuracy":10},consent=True))
        before=smart.lesson_report(self.db,self.lid,T);policy=evidence.policy(self.db,self.lid)
        r=lab.sandbox(self.db,self.lid,30,10,100);self.assertEqual(r["n"],1)
        self.assertEqual(smart.lesson_report(self.db,self.lid,T),before);self.assertEqual(evidence.policy(self.db,self.lid),policy)
    def test_10_matrix_missing_roster_not_absent(self):
        cid=campus.create_course(self.db,"C","选修","秋","A")
        campus.set_enrollment(self.db,cid,[SID])
        lid=smart.create_lesson(self.db,"小名单",5,15,T,course_id=cid)
        smart.close_lesson(self.db,self.lid,T+timedelta(minutes=1));smart.close_lesson(self.db,lid,T+timedelta(minutes=1))
        cols,rs=lab.matrix(self.db,now=T+timedelta(minutes=2))
        other=next(x for x in rs if x["sid"]=="900000000002")
        self.assertNotIn(lid,other["states"]);self.assertEqual(other["states"][self.lid],"缺勤")
    def test_11_review_open_signout_no_fabricated_rate(self):
        r=lab.review(self.db,self.lid,T)
        self.assertIsNone(r["exit"]);self.assertIsNone(r["pulse"]);self.assertFalse(r["actions"])
class LabHttpTests(unittest.TestCase):
    def test_12_teacher_only_sandbox_and_real_http(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx=Context(Path(tmp)/"db",BASE/"tests/mobile_demo.csv","teacher",True)
            lid=smart.create_lesson(ctx.db,"合成测试课",5,15,mode="geo",latitude=0,longitude=0,radius=100,max_accuracy=50)
            pin=smart.current_pin(ctx.db,lid)[0]
            smart.lesson_sign(ctx.db,lid,SID,"林一",pin,location={"lat":0,"lon":0,"accuracy":8},consent=True)
            server=create_server(ctx);threading.Thread(target=server.serve_forever,daemon=True).start()
            try:
                op=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
                base="http://127.0.0.1:"+str(server.server_address[1])
                def get(path):
                    with op.open(base+path) as r:return r.read().decode("utf-8")
                html=get("/lab");self.assertIn("教师口令",html)
                token=re.search(r'name="csrf" value="([^"]+)"',html).group(1)
                op.open(base+"/login",urllib.parse.urlencode({"csrf":token,"password":"teacher"}).encode()).close()
                html=get(f"/lab?id={lid}&radius=100&accuracy=50&target=100")
                self.assertIn("目标留存求解",html);self.assertIn("1/1 确定符合",html);self.assertIn("不能估计全体学生通过率",html)
                self.assertEqual(smart.lesson_report(ctx.db,lid)["present"],1)
            finally:server.shutdown();server.server_close()

"""照片/定位/签退/反馈和真实HTTP权限与上传测试。所有位置及图像均为合成测试夹具。"""
import hashlib,struct,zlib,tempfile,unittest,threading,re,urllib.request,urllib.parse,urllib.error,http.cookiejar,sqlite3
from pathlib import Path
from datetime import datetime,timedelta
from concurrent.futures import ThreadPoolExecutor
from core import initialize,connect
import smart,evidence
from web import Context,create_server

BASE=Path(__file__).resolve().parents[1]
SID="900000000001";NAME="林一";LOC={"lat":30.0,"lon":120.0,"accuracy":6}
def png_chunk(tag,data):return struct.pack(">I",len(data))+tag+data+struct.pack(">I",zlib.crc32(tag+data)&0xffffffff)
def png_fixture():
    return b"\x89PNG\r\n\x1a\n"+png_chunk(b"IHDR",struct.pack(">IIBBBBB",1,1,8,2,0,0,0))+png_chunk(b"tEXt",b"test\0synthetic")+png_chunk(b"IDAT",zlib.compress(b"\0\x23\x82\x65"))+png_chunk(b"IEND",b"")
PNG=png_fixture()
class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.db=Path(self.tmp.name)/"test.db";initialize(self.db,BASE/"tests/mobile_demo.csv");smart.init_smart(self.db)
        self.now=datetime.now()
    def lesson(self,mode="both"):
        return smart.create_lesson(self.db,"虚构测试",5,15,self.now,mode=mode,latitude=30,longitude=120,radius=100,max_accuracy=50,retention_days=1)
    def sign(self,lid,**kwargs):
        pin,_=smart.current_pin(self.db,lid,self.now)
        return smart.lesson_sign(self.db,lid,SID,NAME,pin,self.now,**kwargs)
    def test_01_geo_distance(self):
        self.assertAlmostEqual(evidence.haversine(0,0,0,1),111195,delta=2)
    def test_02_invalid_center(self):
        with self.assertRaises(ValueError):evidence.validate_policy("geo",91,0,100,50)
    def test_03_invalid_accuracy_limit(self):
        with self.assertRaises(ValueError):evidence.validate_policy("geo",30,120,20,50)
    def test_04_valid_geo(self):
        lid=self.lesson("geo");self.assertIn("签到成功",self.sign(lid,location=LOC,consent=True))
        rec=evidence.records(self.db,lid)[0];self.assertEqual(rec["distance_m"],0);self.assertEqual(rec["accuracy_m"],6)
        self.assertNotIn("lat",rec)
    def test_05_far_rejected(self):
        lid=self.lesson("geo");self.assertIn("超出",self.sign(lid,location={"lat":31,"lon":120,"accuracy":6},consent=True));self.assertEqual(smart.lesson_report(self.db,lid)["present"],0)
    def test_06_low_accuracy(self):
        lid=self.lesson("geo");self.assertIn("精度不足",self.sign(lid,location={**LOC,"accuracy":150},consent=True))
    def test_07_edge_uncertain(self):
        lid=self.lesson("geo");self.assertIn("边界重叠",self.sign(lid,location={"lat":30.0008,"lon":120,"accuracy":20},consent=True))
    def test_08_nonfinite(self):
        lid=self.lesson("geo");self.assertIn("精度不足",self.sign(lid,location={**LOC,"lat":"nan"},consent=True))
    def test_09_missing_consent(self):
        lid=self.lesson();self.assertIn("确认",self.sign(lid,location=LOC,photo=PNG))
    def test_10_valid_photo(self):
        lid=self.lesson("photo");self.assertIn("签到成功",self.sign(lid,photo=PNG,consent=True));b,m=evidence.photo_bytes(self.db,lid,SID);self.assertEqual(m,"image/png");self.assertNotIn(b"synthetic",b)
        self.assertEqual(hashlib.sha256(b).hexdigest(),evidence.records(self.db,lid)[0]["sha256"])
    def test_11_invalid_photo(self):
        lid=self.lesson("photo");self.assertIn("照片",self.sign(lid,photo=b"<svg><script>evil</script></svg>",consent=True));self.assertEqual(smart.lesson_report(self.db,lid)["present"],0)
    def test_12_tampered_png(self):
        with self.assertRaises(ValueError):evidence.validate_photo(PNG[:-1]+b"!")
    def test_13_oversize(self):
        with self.assertRaises(ValueError):evidence.validate_photo(b"A"*(evidence.MAX_PHOTO+1))
    def test_14_both_atomic(self):
        lid=self.lesson();self.assertIn("照片",self.sign(lid,location=LOC,consent=True));self.assertEqual(smart.lesson_report(self.db,lid)["present"],0)
        self.assertEqual(evidence.records(self.db,lid),[])
        self.assertIn("签到成功",self.sign(lid,location=LOC,photo=PNG,consent=True))
    def test_15_duplicate_evidence(self):
        lid=self.lesson("photo")
        with ThreadPoolExecutor(max_workers=6) as pool:r=list(pool.map(lambda _:self.sign(lid,photo=PNG,consent=True),range(8)))
        self.assertEqual(sum(x.startswith("签到成功") for x in r),1);self.assertEqual(len(evidence.records(self.db,lid)),1)
    def test_16_review_keeps_attendance(self):
        lid=self.lesson("photo");self.sign(lid,photo=PNG,consent=True)
        self.assertTrue(evidence.review_evidence(self.db,lid,SID,"需复核","课堂影像需要核对"))
        self.assertEqual(smart.lesson_report(self.db,lid)["present"],1)
        self.assertEqual(evidence.records(self.db,lid)[0]["review_state"],"需复核")
    def test_17_delete_photo(self):
        lid=self.lesson("photo");self.sign(lid,photo=PNG,consent=True)
        self.assertTrue(evidence.delete_photo(self.db,lid,SID));self.assertIsNone(evidence.photo_bytes(self.db,lid,SID))
        self.assertTrue(evidence.records(self.db,lid)[0]["sha256"])
    def test_18_expiry(self):
        lid=self.lesson("photo");self.sign(lid,photo=PNG,consent=True)
        self.assertEqual(evidence.cleanup(self.db,self.now+timedelta(days=2)),1)
        self.assertIsNone(evidence.photo_bytes(self.db,lid,SID))
    def test_19_exit_requires_closed(self):
        lid=self.lesson("pin")
        with self.assertRaises(ValueError):evidence.open_exit(self.db,lid,10,self.now)
    def test_20_exit_idempotent_and_duration(self):
        lid=self.lesson("pin");self.sign(lid);t=self.now+timedelta(minutes=3)
        smart.close_lesson(self.db,lid,t);self.assertTrue(evidence.open_exit(self.db,lid,10,t))
        self.assertFalse(evidence.open_exit(self.db,lid,10,t))
        pin=evidence.exit_info(self.db,lid,t,True)["pin"]
        self.assertIn("成功",evidence.signout(self.db,lid,SID,NAME,pin,t))
        self.assertIn("已签退",evidence.signout(self.db,lid,SID,NAME,pin,t))
        self.assertEqual(evidence.exit_rows(self.db,lid)[0]["签到至签退分钟"],3)
    def test_21_exit_unknown_attendance(self):
        lid=self.lesson("pin");t=self.now+timedelta(minutes=3);smart.close_lesson(self.db,lid,t);evidence.open_exit(self.db,lid,10,t);pin=evidence.exit_info(self.db,lid,t,True)["pin"]
        self.assertIn("未找到",evidence.signout(self.db,lid,SID,NAME,pin,t))
    def test_22_pulse_dedup(self):
        lid=self.lesson("pin");self.sign(lid);evidence.open_pulse(self.db,lid,"课堂内容掌握度",10,self.now)
        self.assertIn("已提交",evidence.pulse_vote(self.db,lid,SID,NAME,4,self.now))
        self.assertIn("已提交",evidence.pulse_vote(self.db,lid,SID,NAME,2,self.now))
        p=evidence.pulse_info(self.db,lid,self.now);self.assertEqual((p["n"],p["avg"]),(1,4))
        with connect(self.db) as c:self.assertNotIn(SID,c.execute("SELECT token FROM pulse_responses").fetchone()[0])
    def test_23_pulse_not_attended(self):
        lid=self.lesson("pin");evidence.open_pulse(self.db,lid,"课堂内容掌握度",10,self.now)
        self.assertIn("仅本场",evidence.pulse_vote(self.db,lid,SID,NAME,5,self.now))
    def test_24_pulse_closed(self):
        lid=self.lesson("pin");self.sign(lid);evidence.open_pulse(self.db,lid,"课堂内容掌握度",1,self.now)
        self.assertIn("截止",evidence.pulse_vote(self.db,lid,SID,NAME,5,self.now+timedelta(minutes=1)))

class EvidenceHttpTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.ctx=Context(Path(self.tmp.name)/"test.db",BASE/"tests/mobile_demo.csv","teacher123",True)
        self.server=create_server(self.ctx)
        threading.Thread(target=self.server.serve_forever,daemon=True).start();self.addCleanup(self.server.server_close);self.addCleanup(self.server.shutdown)
        self.base="http://127.0.0.1:"+str(self.server.server_address[1])
        self.client=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    def get(self,p):return self.client.open(self.base+p).read().decode("utf-8-sig")
    def csrf(self,html):return re.search(r'name="csrf" value="([^"]+)"',html).group(1)
    def post(self,p,html,**d):
        return self.client.open(self.base+p,urllib.parse.urlencode({"csrf":self.csrf(html),**d}).encode()).read().decode("utf-8-sig")
    def login(self):return self.post("/login",self.get("/teacher"),password="teacher123")
    def test_25_full_geo_photo_http(self):
        html=self.login();html=self.post("/create",html,title="组合验证课堂",late=5,duration=15,mode="both",latitude=30,longitude=120,radius=100,max_accuracy=50,retention=7)
        lid=smart.lessons(self.ctx.db)[0]["id"];pin=smart.current_pin(self.ctx.db,lid)[0]
        student=self.get(f"/?id={lid}");self.assertIn('data-geo="student"',student);self.assertIn("拍照签到",student)
        boundary="cc-test-boundary"
        fields={"csrf":self.csrf(student),"id":str(lid),"sid":SID,"name":NAME,"pin":pin,"lat":"30","lon":"120","accuracy":"6","consent":"yes"}
        body=b""
        for k,v in fields.items():body+=f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
        body+=f'--{boundary}\r\nContent-Disposition: form-data; name="photo"; filename="test.png"\r\nContent-Type: image/png\r\n\r\n'.encode()+PNG+f'\r\n--{boundary}--\r\n'.encode()
        req=urllib.request.Request(self.base+"/sign",body,{"Content-Type":f"multipart/form-data; boundary={boundary}"})
        html=self.client.open(req).read().decode();self.assertIn("签到成功",html)
        self.assertIn("人工结论",self.get(f"/evidence?id={lid}"))
        photo=self.client.open(self.base+f"/photo?id={lid}&sid={SID}")
        self.assertEqual(photo.headers["Content-Type"],"image/png")
        self.assertEqual(evidence.validate_photo(photo.read()),"image/png")
        self.assertIn("证据处理完成",self.post("/evidence-review",self.get(f"/evidence?id={lid}"),id=lid,sid=SID,review_state="已核验",note="教学测试核验"))
        self.assertIn("证据处理完成",self.post("/photo-delete",self.get(f"/evidence?id={lid}"),id=lid,sid=SID))
    def test_26_teacher_only_private_routes(self):
        for path in ("/photo?id=1&sid=900000000001","/backup","/all-export","/evidence"):
            self.assertIn("教师口令",self.get(path))
    def test_27_data_backup_http(self):
        self.login();self.assertIn("数据库备份",self.get("/data"))
        b=self.client.open(self.base+"/backup").read();self.assertTrue(b.startswith(b"SQLite format 3"))
        f=Path(self.tmp.name)/"snapshot.db";f.write_bytes(b)
        with sqlite3.connect(f) as c:self.assertEqual(c.execute("pragma integrity_check").fetchone()[0],"ok")
    def test_28_script_security(self):
        r=self.client.open(self.base+"/attendance.js");self.assertEqual(r.headers["Content-Type"],"application/javascript; charset=utf-8")
        self.assertIn("navigator.geolocation",r.read().decode())
    def test_29_http_geo_bypass_blocked(self):
        self.login();self.post("/create",self.get("/teacher"),title="定位课堂",late=5,duration=15,mode="geo",latitude=30,longitude=120,radius=100,max_accuracy=50,retention=7)
        lid=smart.lessons(self.ctx.db)[0]["id"];pin=smart.current_pin(self.ctx.db,lid)[0]
        self.assertIn("定位不可用",self.post("/sign",self.get(f"/?id={lid}"),id=lid,sid=SID,name=NAME,pin=pin,consent="yes"))
        self.assertEqual(smart.lesson_report(self.ctx.db,lid)["present"],0)
    def test_30_http_exit_and_feedback(self):
        html=self.login();html=self.post("/create",html,title="签退反馈课堂",late=5,duration=15)
        lid=smart.lessons(self.ctx.db)[0]["id"];pin=smart.current_pin(self.ctx.db,lid)[0]
        self.assertIn("签到成功",self.post("/sign",self.get(f"/?id={lid}"),id=lid,sid=SID,name=NAME,pin=pin))
        self.assertIn("场次已结束",self.post("/close",self.get(f"/teacher?id={lid}"),id=lid))
        self.assertIn("签退窗口已开启",self.post("/exit-open",self.get(f"/teacher?id={lid}"),id=lid,minutes=10))
        pin=evidence.exit_info(self.ctx.db,lid,teacher=True)["pin"]
        self.assertIn("签退动态口令",self.get(f"/project?id={lid}"))
        self.assertIn("签退成功",self.post("/signout",self.get(f"/?id={lid}"),id=lid,sid=SID,name=NAME,pin=pin))
        self.assertIn("课堂反馈已发布",self.post("/pulse-open",self.get(f"/teacher?id={lid}"),id=lid,minutes=20,question="课堂掌握程度如何"))
        self.assertIn("反馈已提交",self.post("/pulse",self.get(f"/?id={lid}"),id=lid,sid=SID,name=NAME,score=5))
        self.assertEqual(evidence.pulse_info(self.ctx.db,lid)["avg"],5)
    def test_31_unauthorized_evidence_mutation(self):
        html=self.get("/teacher")
        self.assertIn("教师口令",self.post("/photo-delete",html,id=1,sid=SID))
        self.assertIn("教师口令",self.post("/evidence-review",html,id=1,sid=SID,review_state="已核验",note="越权"))
    def test_32_cross_session_export(self):
        self.login();self.post("/create",self.get("/teacher"),title="导出验证课堂",late=5,duration=15)
        csv=self.get("/all-export");self.assertIn("场次编号",csv);self.assertIn("导出验证课堂",csv);self.assertIn("签退时间",csv);self.assertNotIn("photo",csv)

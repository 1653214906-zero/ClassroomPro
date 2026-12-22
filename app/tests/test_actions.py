import unittest,tempfile,threading,urllib.request,urllib.parse,http.cookiejar,re
from pathlib import Path
from datetime import datetime,timedelta
from core import initialize,connect
import smart,campus,teaching,evidence,actions
from web import Context,create_server
BASE=Path(__file__).resolve().parents[1];SID="900000000001";OTHER="900000000002";T=datetime(2026,12,20,8)
class ActionTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);self.db=Path(tmp.name)/"test.db"
        initialize(self.db,BASE/"tests/mobile_demo.csv");smart.init_smart(self.db)
        self.cid=campus.create_course(self.db,"M","课程","秋","A101")
    def meeting(self,hrs,topic="课程安排"):
        return campus.create_meeting(self.db,self.cid,topic,T+timedelta(hours=hrs),T+timedelta(hours=hrs+1),"A101")
    def test_01_teacher_horizon_no_cancelled(self):
        a=self.meeting(3);b=self.meeting(26);c=self.meeting(5);campus.cancel_meeting(self.db,c)
        self.assertEqual([x["id"] for x in actions.teacher_queue(self.db,T)["meetings"]],[a])
    def test_02_published_removed(self):
        m=self.meeting(1);lid=smart.create_lesson(self.db,"正式签到",5,15,T,meeting_id=m)
        q=actions.teacher_queue(self.db,T);self.assertFalse(q["meetings"]);self.assertEqual(q["active"][0]["id"],lid)
    def test_03_approval_refresh(self):
        m=self.meeting(2);r=campus.apply_leave(self.db,SID,m,"需要请假",T)
        self.assertEqual(actions.teacher_queue(self.db,T)["leaves"][0]["n"],1)
        campus.review_leave(self.db,r,True,"批准");self.assertFalse(actions.teacher_queue(self.db,T)["leaves"])
    def test_04_tasks_reviewed_and_closed(self):
        tid=teaching.publish_task(self.db,self.cid,"作业","写一段话",T+timedelta(hours=2),False,T)
        teaching.submit_task(self.db,tid,SID,"提交内容",T);teaching.close_task(self.db,tid)
        self.assertEqual(actions.teacher_queue(self.db,T)["tasks"][0]["n"],1)
        teaching.review_task(self.db,tid,SID,"已批阅",None,T,1);self.assertFalse(actions.teacher_queue(self.db,T)["tasks"])
    def test_05_personal_scope_and_completion(self):
        campus.set_enrollment(self.db,self.cid,[SID])
        m=self.meeting(1);lid=smart.create_lesson(self.db,"正式签到",5,15,T,meeting_id=m)
        self.assertEqual(len(actions.student_plan(self.db,SID,T)["active"]),1)
        self.assertFalse(actions.student_plan(self.db,OTHER,T)["active"])
        smart.lesson_sign(self.db,lid,SID,"林一",smart.current_pin(self.db,lid,T)[0],T)
        self.assertFalse(actions.student_plan(self.db,SID,T)["active"])
        smart.close_lesson(self.db,lid,T);evidence.open_exit(self.db,lid,10,T)
        self.assertEqual(len(actions.student_plan(self.db,SID,T)["exits"]),1)
    def test_06_task_deadline_buckets_and_completed(self):
        ids=[teaching.publish_task(self.db,self.cid,f"作业{i}","写一段话",T+timedelta(hours=1+i),i==1,T) for i in range(3)]
        teaching.submit_task(self.db,ids[2],SID,"已经提交",T)
        q=actions.student_plan(self.db,SID,T+timedelta(hours=3))["tasks"]
        self.assertEqual([(x["id"],x["timing"]) for x in q],[(ids[1],"可迟交")])
    def test_07_personal_pending_and_readonly(self):
        m=self.meeting(2);campus.apply_leave(self.db,SID,m,"个人请假",T)
        with connect(self.db) as c:before=c.execute("SELECT count(*) FROM audit").fetchone()[0]
        self.assertEqual(actions.student_plan(self.db,SID,T)["pending_leave"],1)
        self.assertEqual(actions.student_plan(self.db,OTHER,T)["pending_leave"],0)
        actions.teacher_queue(self.db,T)
        with connect(self.db) as c:self.assertEqual(c.execute("SELECT count(*) FROM audit").fetchone()[0],before)
    def test_08_evidence_grouping(self):
        lid=smart.create_lesson(self.db,"定位课堂",5,15,T,mode="geo",latitude=0,longitude=0,radius=100,max_accuracy=50)
        smart.lesson_sign(self.db,lid,SID,"林一",smart.current_pin(self.db,lid,T)[0],T,location={"lat":0,"lon":0,"accuracy":10},consent=True)
        self.assertEqual(actions.teacher_queue(self.db,T)["evidence"][0]["n"],1)
        evidence.review_evidence(self.db,lid,SID,"已核验","确认",T)
        self.assertFalse(actions.teacher_queue(self.db,T)["evidence"])
class ActionHTTPTests(unittest.TestCase):
    def test_09_role_guard_and_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx=Context(Path(tmp)/"db",BASE/"tests/mobile_demo.csv","teacher",True);server=create_server(ctx)
            threading.Thread(target=server.serve_forever,daemon=True).start()
            try:
                base="http://127.0.0.1:"+str(server.server_address[1]);op=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
                def get(path):
                    with op.open(base+path) as r:return r.read().decode()
                def post(path,html,**d):
                    d["csrf"]=re.search(r'name="csrf" value="([^"]+)"',html).group(1)
                    with op.open(base+path,urllib.parse.urlencode(d).encode()) as r:return r.read().decode()
                html=get("/action-center");self.assertIn("教师口令",html)
                post("/login",html,password="teacher")
                self.assertIn("24小时内待发布",get("/action-center"))
                html=get("/my-plan");self.assertIn("学生访问码",html)
                code=campus.issue_account(ctx.db,SID);post("/student-login",html,sid=SID,code=code)
                self.assertIn("未来七天课表",get("/my-plan"));self.assertIn("教师口令",get("/action-center"))
            finally:server.shutdown();server.server_close()

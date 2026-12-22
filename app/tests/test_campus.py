"""毕业设计核心业务与网站权限的可复核验收，全部使用虚构临时数据。"""
import tempfile,unittest,threading,re,urllib.request,urllib.parse,http.cookiejar
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from datetime import datetime,timedelta
from core import connect,initialize
import campus,smart
from web import Context,create_server
BASE=Path(__file__).resolve().parents[1]
SID="900000000001";OTHER="900000000002"
T=datetime(2026,12,29,10,0)

class CampusTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);self.db=Path(tmp.name)/"test.db"
        initialize(self.db,BASE/"tests/mobile_demo.csv");smart.init_smart(self.db)
        self.cid=campus.create_course(self.db,"MIS-1","信息系统","2026秋","A101")
    def meeting(self,room="A101",start=T,end=T+timedelta(hours=1),cid=None):
        return campus.create_meeting(self.db,cid or self.cid,"测试堂课",start,end,room)
    def test_01_init_idempotent(self):
        campus.init(self.db);self.assertEqual(len(campus.courses(self.db)),1)
        self.assertEqual(campus.diagnostics(self.db)["foreign"],0)
    def test_02_course_code_unique(self):
        with self.assertRaises(ValueError):campus.create_course(self.db,"MIS-1","重复","秋","A102")
    def test_03_default_enrollment(self):self.assertEqual(campus.courses(self.db)[0]["size"],5)
    def test_04_invalid_enrollment_atomic(self):
        with self.assertRaises(ValueError):campus.set_enrollment(self.db,self.cid,[SID,"999"])
        self.assertEqual(len(campus.course_members(self.db,self.cid)),5)
    def test_05_course_snapshot(self):
        campus.set_enrollment(self.db,self.cid,[SID,OTHER])
        lid=smart.create_lesson(self.db,"A",5,15,T,course_id=self.cid)
        campus.set_enrollment(self.db,self.cid,[SID])
        self.assertEqual(smart.lesson_report(self.db,lid,T)["total"],2)
        new=smart.create_lesson(self.db,"B",5,15,T,course_id=self.cid)
        self.assertEqual(smart.lesson_report(self.db,new,T)["total"],1)
    def test_06_conflict_same_course(self):
        self.meeting()
        with self.assertRaises(ValueError):self.meeting("B102",T+timedelta(minutes=15),T+timedelta(hours=2))
    def test_07_conflict_same_room(self):
        self.meeting();cid=campus.create_course(self.db,"MIS-2","另一课","秋","A101")
        with self.assertRaises(ValueError):self.meeting(cid=cid)
    def test_08_adjacent_meetings(self):
        self.meeting();self.meeting(start=T+timedelta(hours=1),end=T+timedelta(hours=2))
        self.assertEqual(len(campus.meetings(self.db)),2)
    def test_09_invalid_time(self):
        with self.assertRaises(ValueError):self.meeting(end=T)
    def test_10_meeting_atomic_link(self):
        mid=self.meeting();lid=smart.create_lesson(self.db,"正式课",5,15,T,meeting_id=mid,course_id=self.cid)
        self.assertEqual(campus.meetings(self.db)[0]["lesson_id"],lid)
        with self.assertRaises(ValueError):smart.create_lesson(self.db,"重复课",5,15,T,meeting_id=mid)
        self.assertEqual(len(smart.lessons(self.db)),1)
    def test_11_concurrent_meeting_link(self):
        mid=self.meeting()
        def call(_):
            try:return smart.create_lesson(self.db,"课",5,15,T,meeting_id=mid)
            except ValueError:return None
        with ThreadPoolExecutor(max_workers=6) as pool:res=list(pool.map(call,range(8)))
        self.assertEqual(sum(x is not None for x in res),1)
    def test_12_archive_prevents_creation_but_retains_history(self):
        mid=self.meeting();lid=smart.create_lesson(self.db,"课",5,15,T,meeting_id=mid)
        campus.archive_course(self.db,self.cid)
        with self.assertRaises(ValueError):smart.create_lesson(self.db,"课",5,15,T,course_id=self.cid)
        self.assertEqual(smart.lesson_report(self.db,lid,T)["total"],5)
    def test_13_cancellation(self):
        mid=self.meeting();campus.cancel_meeting(self.db,mid)
        with self.assertRaises(ValueError):smart.create_lesson(self.db,"取消课",5,10,T,meeting_id=mid)
        self.assertFalse(smart.lessons(self.db))
    def test_14_account_digest_only(self):
        code=campus.issue_account(self.db,SID);self.assertTrue(campus.authenticate(self.db,SID,code))
        with connect(self.db) as c:self.assertNotEqual(c.execute("SELECT digest FROM student_accounts").fetchone()[0],code)
        self.assertNotIn(code,str(smart.audit_rows(self.db)))
    def test_15_reset_revokes_old_session(self):
        code=campus.issue_account(self.db,SID);who=campus.authenticate(self.db,SID,code)
        campus.issue_account(self.db,SID)
        self.assertFalse(campus.validate_session(self.db,who));self.assertIsNone(campus.authenticate(self.db,SID,code))
    def test_16_disable(self):
        code=campus.issue_account(self.db,SID);who=campus.authenticate(self.db,SID,code);campus.revoke_account(self.db,SID)
        self.assertFalse(campus.validate_session(self.db,who));self.assertIsNone(campus.authenticate(self.db,SID,code))
    def test_17_notice_withdraw(self):
        nid=campus.publish_notice(self.db,"上课通知","明日正常上课")
        self.assertEqual(len(campus.notices(self.db)),1);campus.withdraw_notice(self.db,nid)
        self.assertEqual(len(campus.notices(self.db)),0);self.assertEqual(len(campus.notices(self.db,True)),1)
    def test_18_leave_not_enrolled(self):
        campus.set_enrollment(self.db,self.cid,[SID]);mid=self.meeting()
        with self.assertRaises(ValueError):campus.apply_leave(self.db,OTHER,mid,"需要请假",T)
    def test_19_leave_dedup(self):
        mid=self.meeting();campus.apply_leave(self.db,SID,mid,"需要请假",T)
        with self.assertRaises(ValueError):campus.apply_leave(self.db,SID,mid,"再次请假",T)
    def test_20_leave_review_separate_from_attendance(self):
        mid=self.meeting();rid=campus.apply_leave(self.db,SID,mid,"需要请假",T)
        campus.review_leave(self.db,rid,True,"事由核实")
        lid=smart.create_lesson(self.db,"课",5,15,T,meeting_id=mid);smart.close_lesson(self.db,lid,T+timedelta(minutes=1))
        self.assertEqual(smart.lesson_report(self.db,lid,T+timedelta(hours=2))["present"],0)
        self.assertEqual(campus.leaves(self.db,SID)[0]["state"],"已通过")
    def test_21_duplicate_review_rejected(self):
        rid=campus.apply_leave(self.db,SID,self.meeting(),"需要请假",T);campus.review_leave(self.db,rid,False,"请补材料")
        with self.assertRaises(ValueError):campus.review_leave(self.db,rid,True,"重复审批")
    def test_22_exclude_ended_schedule(self):
        with self.assertRaises(ValueError):campus.apply_leave(self.db,SID,self.meeting(),"过期申请",T+timedelta(hours=2))
    def test_23_personal_rows_isolated(self):
        campus.set_enrollment(self.db,self.cid,[SID]);lid=smart.create_lesson(self.db,"个人课程",5,15,T,course_id=self.cid)
        self.assertEqual(len(campus.personal(self.db,SID,T)),1);self.assertFalse(campus.personal(self.db,OTHER,T))
    def test_24_cancelled_meeting_blocks_leave(self):
        mid=self.meeting();campus.cancel_meeting(self.db,mid)
        with self.assertRaises(ValueError):campus.apply_leave(self.db,SID,mid,"请假申请",T)

class PortalHttpTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.ctx=Context(Path(tmp.name)/"portal.db",BASE/"tests/mobile_demo.csv","testteacher",True)
        self.db=self.ctx.db;self.server=create_server(self.ctx);threading.Thread(target=self.server.serve_forever,daemon=True).start()
        self.addCleanup(self.server.server_close);self.addCleanup(self.server.shutdown)
        self.base="http://127.0.0.1:"+str(self.server.server_address[1])
        self.teacher=self.client();self.student=self.client()
    def client(self):return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    def get(self,c,path):
        with c.open(self.base+path) as r:return r.read().decode("utf-8-sig")
    def post(self,c,path,html,**d):
        token=re.search(r'name="csrf" value="([^"]+)"',html).group(1)
        with c.open(self.base+path,urllib.parse.urlencode({"csrf":token,**d}).encode()) as r:return r.read().decode("utf-8-sig")
    def login(self):return self.post(self.teacher,"/login",self.get(self.teacher,"/teacher"),password="testteacher")
    def student_login(self):
        code=campus.issue_account(self.db,SID)
        return self.post(self.student,"/student-login",self.get(self.student,"/me"),sid=SID,code=code)
    def course(self):
        return campus.create_course(self.db,"MIS","测试课程","秋","A101")
    def test_25_home_portal(self):
        self.assertIn("智慧课堂统一门户",self.get(self.student,"/home"))
        self.login();html=self.get(self.teacher,"/home")
        for x in ("课程管理","教学课表","请假审批","系统维护"):self.assertIn(x,html)
    def test_26_anonymous_private_access(self):
        for route in ("/courses","/accounts","/schedule","/leave","/leave-export","/system","/notices"):
            self.assertIn("教师口令",self.get(self.student,route))
        self.assertIn("学生访问码",self.get(self.student,"/my-export"))
    def test_27_course_and_schedule_http(self):
        self.login()
        self.assertIn("课程已建立",self.post(self.teacher,"/course-create",self.get(self.teacher,"/courses"),code="MID",name="教学课",term="秋",location="A101"))
        cid=campus.courses(self.db)[0]["id"];now=datetime.now()+timedelta(hours=1)
        h=self.post(self.teacher,"/meeting-create",self.get(self.teacher,"/schedule"),cid=cid,topic="课堂主题",start=now.isoformat(),end=(now+timedelta(hours=1)).isoformat(),room="A101")
        self.assertIn("排课已保存",h);mid=campus.meetings(self.db)[0]["id"]
        h=self.get(self.teacher,f"/teacher?mid={mid}");self.assertIn("从课表发布",h)
        self.assertIn("场次已创建",self.post(self.teacher,"/create",h,title="课堂主题",late=5,duration=15,course_id=cid,meeting_id=mid))
        self.assertTrue(campus.meetings(self.db)[0]["lesson_id"])
    def test_28_student_requires_auth_for_course(self):
        lid=smart.create_lesson(self.db,"关联课",5,15,course_id=self.course())
        self.assertIn("正式课程需登录",self.get(self.student,f"/?id={lid}"))
        h=self.get(self.student,"/me");pin=smart.current_pin(self.db,lid)[0]
        self.assertIn("必须用本人学生账户",self.post(self.student,"/sign",h,id=lid,sid=SID,name="林一",pin=pin))
        self.assertEqual(smart.lesson_report(self.db,lid)["present"],0)
    def test_29_signed_in_student_is_bound_to_identity(self):
        lid=smart.create_lesson(self.db,"关联课",5,15,course_id=self.course())
        self.assertIn("林一 的个人中心",self.student_login())
        h=self.get(self.student,f"/?id={lid}");pin=smart.current_pin(self.db,lid)[0]
        self.assertIn("必须用本人学生账户",self.post(self.student,"/sign",h,id=lid,sid=OTHER,name="陈安",pin=pin))
        h=self.get(self.student,f"/?id={lid}");pin=smart.current_pin(self.db,lid)[0]
        self.assertIn("签到成功",self.post(self.student,"/sign",h,id=lid,sid=SID,name="林一",pin=pin))
        self.assertIn("关联课",self.get(self.student,"/my-export"))
    def test_30_student_session_revoke_http(self):
        self.student_login();campus.issue_account(self.db,SID)
        self.assertIn("学生账户登录",self.get(self.student,"/me"))
    def test_31_leave_http_and_teacher_review(self):
        cid=self.course();start=datetime.now()+timedelta(hours=1)
        mid=campus.create_meeting(self.db,cid,"未来课",start,start+timedelta(hours=1),"A101")
        h=self.student_login()
        self.assertIn("请假申请已提交",self.post(self.student,"/leave-apply",h,mid=mid,reason="学校活动"))
        rid=campus.leaves(self.db)[0]["id"];self.login()
        self.assertIn("请假审批完成",self.post(self.teacher,"/leave-review",self.get(self.teacher,"/leave"),id=rid,decision="approve",note="事由确认"))
        self.assertIn("已通过",self.get(self.student,"/me"));self.assertIn("学校活动",self.get(self.teacher,"/leave-export"))
    def test_32_unauthorized_course_mutation(self):
        h=self.get(self.student,"/teacher")
        self.assertIn("教师口令",self.post(self.student,"/course-create",h,code="X",name="越权",term="秋",location="A101"))
        self.assertFalse(campus.courses(self.db))
    def test_33_public_notice_escaped_and_withdrawn(self):
        self.login()
        self.post(self.teacher,"/notice-create",self.get(self.teacher,"/notices"),title="<script>alert(1)</script>",body="测试公告")
        h=self.get(self.student,"/home");self.assertIn("&lt;script&gt;",h);self.assertNotIn("<script>alert(1)</script>",h)
        nid=campus.notices(self.db)[0]["id"]
        self.post(self.teacher,"/notice-withdraw",self.get(self.teacher,"/notices"),id=nid)
        self.assertNotIn("测试公告",self.get(self.student,"/home"))
    def test_34_account_issue_http(self):
        self.login();h=self.post(self.teacher,"/account-issue",self.get(self.teacher,"/accounts"),sid=SID)
        code=re.search(r'class="access-code">([^<]+)',h).group(1)
        self.assertIsNotNone(campus.authenticate(self.db,SID,code))
        self.assertNotIn(code,self.get(self.teacher,"/accounts"))
        self.assertNotIn(code,self.get(self.teacher,"/audit"))
    def test_35_student_role_cannot_reach_teacher(self):
        self.student_login();self.assertIn("教师口令",self.get(self.student,"/accounts"))
    def test_36_system_diagnostics(self):
        self.login();html=self.get(self.teacher,"/system")
        self.assertIn("正常",html);self.assertIn("外键异常",html)

"""现实教学需求的批量账户、对账、任务、日历及权限验收。"""
import unittest,tempfile,threading,re,urllib.request,urllib.parse,http.cookiejar
from pathlib import Path
from datetime import datetime,timedelta
from concurrent.futures import ThreadPoolExecutor
from core import connect,initialize
import smart,campus,teaching,evidence
from web import Context,create_server
BASE=Path(__file__).resolve().parents[1]
SID="900000000001";OTHER="900000000002";T=datetime(2026,12,20,8,0)
class TeachingTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);self.db=Path(tmp.name)/"test.db"
        initialize(self.db,BASE/"tests/mobile_demo.csv");smart.init_smart(self.db)
        self.cid=campus.create_course(self.db,"MID","课程","秋","A101")
    def task(self,late=False):return teaching.publish_task(self.db,self.cid,"作业","完成材料并说明理由",T+timedelta(hours=1),late,T)
    def test_01_batch_no_reset_disable(self):
        code=campus.issue_account(self.db,SID);campus.issue_account(self.db,OTHER);campus.revoke_account(self.db,OTHER)
        rows=teaching.issue_unopened(self.db)
        self.assertEqual(len(rows),3);self.assertIsNotNone(campus.authenticate(self.db,SID,code));self.assertEqual(teaching.issue_unopened(self.db),[])
        self.assertIsNotNone(campus.authenticate(self.db,rows[0]["学号"],rows[0]["访问码"]))
    def test_02_batch_course_scope(self):
        campus.set_enrollment(self.db,self.cid,[SID]);rows=teaching.issue_unopened(self.db,self.cid)
        self.assertEqual([r["学号"] for r in rows],[SID])
    def test_03_batch_concurrent(self):
        with ThreadPoolExecutor(max_workers=4) as pool: rows=list(pool.map(lambda _:teaching.issue_unopened(self.db),range(5)))
        self.assertEqual(sum(len(x) for x in rows),5)
    def test_04_task_snapshot(self):
        campus.set_enrollment(self.db,self.cid,[SID]);tid=self.task();campus.set_enrollment(self.db,self.cid,[SID,OTHER])
        self.assertEqual(len(teaching.submissions(self.db,tid)),1)
        with self.assertRaises(ValueError):teaching.submit_task(self.db,tid,OTHER,"没有选中",T)
    def test_05_task_revision(self):
        tid=self.task();teaching.submit_task(self.db,tid,SID,"第一版回答",T);teaching.submit_task(self.db,tid,SID,"第二版回答",T+timedelta(minutes=1))
        r=teaching.submissions(self.db,tid,SID)[0];self.assertEqual(r["revision"],2);self.assertEqual(r["content"],"第二版回答");self.assertNotEqual(r["first_at"],r["submitted_at"])
    def test_06_task_deadline(self):
        with self.assertRaises(ValueError):teaching.submit_task(self.db,self.task(),SID,"迟交内容",T+timedelta(hours=2))
    def test_07_allow_late(self):
        tid=self.task(True);teaching.submit_task(self.db,tid,SID,"迟交内容",T+timedelta(hours=2))
        self.assertGreater(teaching.submissions(self.db,tid,SID)[0]["submitted_at"],teaching.submissions(self.db,tid,SID)[0]["due_at"])
    def test_08_review_locks_version(self):
        tid=self.task();teaching.submit_task(self.db,tid,SID,"答案内容",T);teaching.review_task(self.db,tid,SID,"回答合理",88,T,1)
        with self.assertRaises(ValueError):teaching.submit_task(self.db,tid,SID,"改答案",T)
        self.assertEqual(teaching.submissions(self.db,tid,SID)[0]["score"],88)
    def test_09_stale_review_version(self):
        tid=self.task();teaching.submit_task(self.db,tid,SID,"答案版本一",T);teaching.submit_task(self.db,tid,SID,"答案版本二",T)
        with self.assertRaises(ValueError):teaching.review_task(self.db,tid,SID,"反馈内容",90,T,1)
        self.assertIsNone(teaching.submissions(self.db,tid,SID)[0]["score"])
    def test_10_invalid_score(self):
        tid=self.task();teaching.submit_task(self.db,tid,SID,"答案内容",T)
        for score in (-1,101,"nan"):
            with self.assertRaises(ValueError):teaching.review_task(self.db,tid,SID,"反馈意见",score,T,1)
    def test_11_task_close(self):
        tid=self.task(True);teaching.close_task(self.db,tid)
        with self.assertRaises(ValueError):teaching.submit_task(self.db,tid,SID,"关闭后提交",T)
    def test_12_task_isolation(self):
        tid=self.task();teaching.submit_task(self.db,tid,SID,"私人回答",T)
        self.assertIsNone(teaching.submissions(self.db,tid,OTHER)[0]["content"])
    def test_13_reconcile_leave_and_conflict(self):
        mid=campus.create_meeting(self.db,self.cid,"课",T,T+timedelta(hours=1),"A101")
        # 两位均获批请假，其中一位实际签到，另一位缺勤。
        for sid in (SID,OTHER):
            rid=campus.apply_leave(self.db,sid,mid,"请假理由",T);campus.review_leave(self.db,rid,True,"已批准")
        lid=smart.create_lesson(self.db,"课",5,15,T,meeting_id=mid)
        smart.lesson_sign(self.db,lid,SID,"林一",smart.current_pin(self.db,lid,T)[0],T)
        smart.close_lesson(self.db,lid,T+timedelta(minutes=2))
        d=teaching.reconcile(self.db,self.cid,"2026-12-20","2026-12-20",T+timedelta(hours=2))
        self.assertEqual(d["total"]["应到"],5);self.assertEqual(d["total"]["实到"],1)
        self.assertEqual(d["total"]["批准请假且缺勤"],1);self.assertEqual(d["total"]["签到与批准请假并存"],1)
        self.assertEqual(d["total"]["调整后应到"],4);self.assertEqual(d["total"]["原始出勤率"],"20.0%");self.assertEqual(d["total"]["请假调整参考率"],"25.0%")
    def test_14_reconcile_exclude_ongoing_and_date(self):
        smart.create_lesson(self.db,"未结束",5,15,T,course_id=self.cid)
        self.assertEqual(teaching.reconcile(self.db,self.cid,"2026-12-20","2026-12-20",T)["sessions"],0)
        self.assertEqual(teaching.reconcile(self.db,self.cid,"2026-12-21","2026-12-21",T+timedelta(days=1))["sessions"],0)
    def test_15_reconcile_zero_denominator(self):
        campus.set_enrollment(self.db,self.cid,[SID])
        mid=campus.create_meeting(self.db,self.cid,"课",T,T+timedelta(hours=1),"A101")
        rid=campus.apply_leave(self.db,SID,mid,"请假理由",T);campus.review_leave(self.db,rid,True,"批准")
        lid=smart.create_lesson(self.db,"课",5,15,T,meeting_id=mid);smart.close_lesson(self.db,lid,T+timedelta(minutes=2))
        self.assertEqual(teaching.reconcile(self.db,self.cid,"2026-12-20","2026-12-20",T+timedelta(hours=1))["total"]["请假调整参考率"],"—")
    def test_16_calendar_access_and_cancelled(self):
        campus.set_enrollment(self.db,self.cid,[SID])
        mid=campus.create_meeting(self.db,self.cid,"主题",T+timedelta(days=1),T+timedelta(days=1,hours=1),"教室")
        a=teaching.calendar(self.db,SID,T).decode();self.assertIn("SUMMARY:课程 · 主题",a);self.assertNotIn("SUMMARY",teaching.calendar(self.db,OTHER,T).decode())
        self.assertIn("DTSTART:20261221T080000",a);campus.cancel_meeting(self.db,mid)
        self.assertNotIn("SUMMARY",teaching.calendar(self.db,SID,T).decode())
    def test_17_ical_escaping_and_folding(self):
        self.assertEqual(teaching.ical_escape("a,b;c\n"),"a\\,b\\;c\\n")
        folded=teaching.fold_line("SUMMARY:"+"中文"*70)
        self.assertTrue(all(len(line.encode("utf-8"))<=75 for line in folded.split("\r\n")))
class TeachingHttpTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);self.ctx=Context(Path(tmp.name)/"db",BASE/"tests/mobile_demo.csv","teacher",True)
        self.db=self.ctx.db;self.server=create_server(self.ctx);threading.Thread(target=self.server.serve_forever,daemon=True).start()
        self.addCleanup(self.server.server_close);self.addCleanup(self.server.shutdown)
        self.base="http://127.0.0.1:"+str(self.server.server_address[1]);self.t=self.client();self.s=self.client()
        self.cid=campus.create_course(self.db,"MIS","演示课","秋","A101")
    def client(self):return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    def get(self,c,path):
        with c.open(self.base+path) as r:return r.read().decode("utf-8-sig")
    def post(self,c,path,html,**data):
        csrf=re.search(r'name="csrf" value="([^"]+)"',html).group(1)
        with c.open(self.base+path,urllib.parse.urlencode({"csrf":csrf,**data}).encode()) as r:return r.read().decode("utf-8-sig")
    def login(self):return self.post(self.t,"/login",self.get(self.t,"/teacher"),password="teacher")
    def stu(self):
        code=campus.issue_account(self.db,SID)
        return self.post(self.s,"/student-login",self.get(self.s,"/me"),sid=SID,code=code)
    def test_18_batch_download_teacher_only(self):
        self.login();csv=self.post(self.t,"/account-batch",self.get(self.t,"/accounts"),cid=self.cid)
        self.assertIn("访问码",csv);self.assertIn("CC-",csv);self.assertEqual(len(csv.splitlines()),6)
        self.assertIn("没有从未开通",self.post(self.t,"/account-batch",self.get(self.t,"/accounts"),cid=self.cid))
        self.assertIn("教师口令",self.post(self.s,"/account-batch",self.get(self.s,"/teacher"),cid=self.cid))
    def test_19_full_task_http(self):
        self.login();due=(datetime.now()+timedelta(days=1)).isoformat(timespec="minutes")
        html=self.post(self.t,"/task-create",self.get(self.t,"/tasks"),cid=self.cid,title="课程作业",instructions="请作答并说明理由",due=due)
        self.assertIn("教学任务已发布",html);tid=teaching.tasks(self.db)[0]["id"]
        self.stu();html=self.get(self.s,"/my-tasks")
        self.assertIn("任务提交成功",self.post(self.s,"/task-submit",html,tid=tid,content="这是完整作业内容"))
        html=self.get(self.t,f"/tasks?id={tid}")
        self.assertIn("这是完整作业内容",html)
        self.assertIn("任务批阅完成",self.post(self.t,"/task-review",html,tid=tid,sid=SID,revision=1,feedback="完成良好",score=90))
        self.assertIn("完成良好",self.get(self.s,"/my-tasks"))
        self.assertIn("90.0",self.get(self.t,f"/tasks-export?id={tid}"))
    def test_20_private_task_and_report_routes(self):
        for target in ("/tasks","/reconcile","/reconcile-export","/tasks-export?id=1"):self.assertIn("教师口令",self.get(self.s,target))
        self.assertIn("学生访问码",self.get(self.s,"/my-calendar"))
    def test_21_calendar_http(self):
        campus.create_meeting(self.db,self.cid,"下次课",datetime.now()+timedelta(days=1),datetime.now()+timedelta(days=1,hours=1),"A101")
        self.stu();ics=self.get(self.s,"/my-calendar");self.assertIn("BEGIN:VCALENDAR",ics);self.assertIn("下次课",ics)
    def test_22_course_reconciliation_export(self):
        lid=smart.create_lesson(self.db,"课",5,15,course_id=self.cid);smart.close_lesson(self.db,lid)
        self.login();html=self.get(self.t,f"/reconcile?cid={self.cid}");self.assertIn("请假调整参考率",html)
        day=datetime.now().date().isoformat()
        data=self.get(self.t,f"/reconcile-export?cid={self.cid}&start={day}&end={day}");self.assertIn("请假调整参考率",data);self.assertIn(SID,data)
    def test_23_long_chinese_task_form(self):
        self.login();due=(datetime.now()+timedelta(days=2)).isoformat(timespec="minutes")
        self.post(self.t,"/task-create",self.get(self.t,"/tasks"),cid=self.cid,title="长文本任务",instructions="说明"*1100,due=due)
        self.stu();tid=teaching.tasks(self.db)[0]["id"]
        self.assertIn("任务提交成功",self.post(self.s,"/task-submit",self.get(self.s,"/my-tasks"),tid=tid,content="回答"*1900))

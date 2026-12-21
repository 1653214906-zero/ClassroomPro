"""只读教学行动中心：从现有业务状态投影任务，不创建新状态、不重写考勤。
时间阈值可解释，独立分组，不对学生打风险分。
"""
from datetime import datetime,timedelta
from core import connect
import campus

def teacher_queue(db,now=None):
    now=now or datetime.now(); ts=campus.stamp(now); horizon=campus.stamp(now+timedelta(hours=24))
    with connect(db) as c:
        c.execute("BEGIN")
        # Group by actionable workspace (not by individual).
        active=[dict(r) for r in c.execute("SELECT id,title,ends_at FROM lessons WHERE closed_at IS NULL AND opened_at<=? AND ends_at>? ORDER BY ends_at,id",(ts,ts))]
        meetings=[dict(r) for r in c.execute("""SELECT m.id,m.topic,m.start_at,m.end_at,m.room,c.name AS course FROM meetings m JOIN courses c ON c.id=m.course_id
            WHERE c.archived=0 AND m.cancelled=0 AND m.lesson_id IS NULL AND m.end_at>? AND m.start_at<=? ORDER BY m.start_at,m.id""",(ts,horizon))]
        leaves=[dict(r) for r in c.execute("""SELECT m.id,m.topic,m.start_at,COUNT(*) AS n FROM leave_requests r JOIN meetings m ON m.id=r.meeting_id
            WHERE r.state='待审核' GROUP BY m.id ORDER BY m.start_at,m.id""")]
        makeup=[dict(r) for r in c.execute("""SELECT l.id,l.title,COUNT(*) AS n FROM makeup x JOIN lessons l ON l.id=x.lesson_id WHERE x.state='待审核' GROUP BY l.id ORDER BY l.id DESC""")]
        ev=[dict(r) for r in c.execute("""SELECT l.id,l.title,COUNT(*) AS n FROM checkin_evidence x JOIN lessons l ON l.id=x.lesson_id WHERE x.review_state IN ('待核验','需复核') GROUP BY l.id ORDER BY l.id DESC""")]
        tasks=[dict(r) for r in c.execute("""SELECT t.id,t.title,COUNT(*) AS n FROM tasks t JOIN task_submissions x ON t.id=x.task_id WHERE x.reviewed_at IS NULL GROUP BY t.id ORDER BY t.id DESC""")]
    return dict(active=active,meetings=meetings,leaves=leaves,makeup=makeup,evidence=ev,tasks=tasks)

def student_plan(db,sid,now=None):
    now=now or datetime.now(); ts=campus.stamp(now); horizon=campus.stamp(now+timedelta(days=7))
    with connect(db) as c:
        c.execute("BEGIN")
        # Formal course roster only; compatible anonymous exercise is deliberately not personalized.
        active=[dict(r) for r in c.execute("""SELECT l.id,l.title,l.ends_at FROM lesson_roster r JOIN lessons l ON l.id=r.lesson_id
             JOIN course_lessons cl ON l.id=cl.lesson_id LEFT JOIN lesson_checkins x ON x.lesson_id=l.id AND x.student_id=r.student_id
             WHERE r.student_id=? AND l.closed_at IS NULL AND l.opened_at<=? AND l.ends_at>? AND x.student_id IS NULL ORDER BY l.ends_at,l.id""",(sid,ts,ts))]
        exits=[dict(r) for r in c.execute("""SELECT l.id,l.title,e.ends_at FROM exit_windows e JOIN lessons l ON l.id=e.lesson_id
             JOIN course_lessons cl ON l.id=cl.lesson_id JOIN lesson_checkins x ON x.lesson_id=l.id
             LEFT JOIN signouts s ON s.lesson_id=l.id AND s.student_id=x.student_id
             WHERE x.student_id=? AND e.opened_at<=? AND e.ends_at>? AND s.student_id IS NULL ORDER BY e.ends_at,l.id""",(sid,ts,ts))]
        tasks=[dict(r) for r in c.execute("""SELECT t.id,t.title,t.due_at,t.allow_late,c.name AS course FROM task_roster r JOIN tasks t ON t.id=r.task_id JOIN courses c ON t.course_id=c.id
             LEFT JOIN task_submissions x ON x.task_id=t.id AND x.student_id=r.student_id
             WHERE r.student_id=? AND t.closed=0 AND x.student_id IS NULL AND (t.due_at>=? OR t.allow_late=1)
             ORDER BY t.due_at,t.id""",(sid,ts))]
        meetings=[dict(r) for r in c.execute("""SELECT m.id,m.topic,m.start_at,m.end_at,m.room,c.name AS course FROM meetings m JOIN courses c ON c.id=m.course_id
             JOIN course_students s ON s.course_id=m.course_id WHERE s.student_id=? AND c.archived=0 AND m.cancelled=0 AND m.end_at>? AND m.start_at<=?
             ORDER BY m.start_at,m.id""",(sid,ts,horizon))]
        pending_leave=c.execute("SELECT COUNT(*) FROM leave_requests WHERE student_id=? AND state='待审核'",(sid,)).fetchone()[0]
        pending_makeup=c.execute("SELECT COUNT(*) FROM makeup WHERE student_id=? AND state='待审核'",(sid,)).fetchone()[0]
    # Time buckets make priority explicit; no opaque score.
    return dict(active=active,exits=exits,tasks=[{**r,"timing":"可迟交" if r["due_at"]<ts else ("24小时内截止" if r["due_at"]<=campus.stamp(now+timedelta(hours=24)) else "待提交")} for r in tasks],meetings=meetings,pending_leave=pending_leave,pending_makeup=pending_makeup)

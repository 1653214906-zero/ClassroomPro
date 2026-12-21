"""只读的可解释策略沙盘与课堂复盘。
不保存原始定位，不重放签到请求，不更改原场次策略或考勤。
"""
from __future__ import annotations
import math
from datetime import datetime
from core import connect
import smart,evidence

def validate(radius,accuracy,target):
    try:r,a,t=map(float,(radius,accuracy,target))
    except (ValueError,TypeError):raise ValueError("请填写有效的假设参数。") from None
    if not all(map(math.isfinite,(r,a,t))) or not 20<=r<=1000 or not 5<=a<=min(500,r) or not 50<=t<=100:
        raise ValueError("假设半径20–1000米，精度5–500米且不大于半径，目标留存50–100%。")
    return r,a,t

def samples(db,lid):
    # 仅查询已通过签到留下的历史距离与精度，避免读取照片或身份。
    with connect(db) as c:
        return [(float(r[0]),float(r[1])) for r in c.execute("""SELECT distance_m,accuracy_m FROM checkin_evidence
            WHERE lesson_id=? AND distance_m IS NOT NULL AND accuracy_m IS NOT NULL""",(lid,))]

def compare(data,radius,accuracy):
    """历史记录仅保存至 0.1 米，考虑舍入误差，不精确回推边界点。"""
    yes=no=uncertain=0
    for d,a in data:
        if a+.05000001<=accuracy and d+a+.10000001<=radius:yes+=1
        elif a-.05000001>accuracy or d+a-.10000001>radius:no+=1
        else:uncertain+=1
    return {"n":len(data),"yes":yes,"no":no,"uncertain":uncertain}

def recommend(data,accuracy,target):
    """给定精度限制，从已通过样本计算达到目标留存的最小整数半径。
    不是实际课堂放行预测，更不能当作自动放宽围栏的指令。
    """
    if not data:return None
    needed=math.ceil(len(data)*target/100)
    eligible=sorted(d+a+.10000001 for d,a in data if a+.05000001<=accuracy)
    if len(eligible)<needed:return None
    r=math.ceil(max(20,accuracy,eligible[needed-1]))
    return r if r<=1000 else None

def sandbox(db,lid,radius,accuracy,target):
    r,a,t=validate(radius,accuracy,target)
    data=samples(db,lid);p=evidence.policy(db,lid)
    candidates=sorted({v for v in (20,50,75,100,150,200,300,500,1000,r,p["radius"]) if v is not None and v>=a})
    return {"n":len(data),"current":compare(data,r,a),"recommend":recommend(data,a,t),
            "candidates":[{"radius":v,**compare(data,v,a)} for v in candidates],"policy":p,"target":t}

def review(db,lid,now=None):
    now=now or datetime.now();r=smart.lesson_report(db,lid,now)
    ex=evidence.exit_info(db,lid,now);pulse=evidence.pulse_info(db,lid,now)
    with connect(db) as c:
        counts={row[0]:row[1] for row in c.execute("SELECT review_state,COUNT(*) FROM checkin_evidence WHERE lesson_id=? GROUP BY review_state",(lid,))}
        makeup=c.execute("SELECT COUNT(*) FROM makeup WHERE lesson_id=? AND state='待审核'",(lid,)).fetchone()[0]
        leave=c.execute("""SELECT COUNT(*) FROM leave_requests r JOIN meetings m ON m.id=r.meeting_id
                    WHERE m.lesson_id=? AND r.state='已通过'""",(lid,)).fetchone()[0]
    # 签退和反馈是独立子流程，不能假设反馈者都已签退。
    result={"report":r,"exit":ex,"pulse":pulse,"evidence":counts,"makeup":makeup,"approved_leave":leave,"actions":[]}
    if makeup:result["actions"].append(("补签待审核",makeup,"teacher"))
    pending=sum(counts.get(k,0) for k in ("待核验","需复核"))
    if pending:result["actions"].append(("证据待核验或复核",pending,"evidence"))
    if r["phase"]=="已结束" and not ex:result["actions"].append(("未开放签退",None,"teacher"))
    elif ex and not ex["active"] and ex["total"]>ex["count"]:result["actions"].append(("未完成签退记录待查看",ex["total"]-ex["count"],"teacher"))
    if pulse and not pulse["active"] and r["present"]>pulse["n"]:result["actions"].append(("反馈未覆盖全部实到学生",r["present"]-pulse["n"],"teacher"))
    return result

def matrix(db,course_id=None,limit=6,now=None):
    now=now or datetime.now()
    lessons=[x for x in smart.lessons(db,now) if x["phase"]=="已结束"]
    if course_id:
        with connect(db) as c:ids={x[0] for x in c.execute("SELECT lesson_id FROM course_lessons WHERE course_id=?",(course_id,))}
        lessons=[l for l in lessons if l["id"] in ids]
    lessons=list(reversed(lessons[:limit]))
    students={}
    for l in lessons:
        for record in smart.lesson_report(db,l["id"],now)["records"]:
            row=students.setdefault(record["学号"],{"name":record["姓名"],"sid":record["学号"],"states":{}})
            row["states"][l["id"]]=record["状态"]
    # 非该次课名单不是缺勤；排序按学号，不按所谓风险等级。
    return lessons,sorted(students.values(),key=lambda s:s["sid"])

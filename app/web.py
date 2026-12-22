"""离线 B/S 网页：Python 3.11+ 标准库，无 pip、GPU 或公网依赖。"""
from __future__ import annotations
import argparse, hmac, os, secrets, socket, threading, time, webbrowser, tempfile, ssl, json
from email.parser import BytesParser
from email.policy import default as email_policy
from datetime import date, datetime, timedelta
from html import escape
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit, urlencode, quote
from core import initialize, search_name, sign_in, attendance, attendance_csv
import smart
import evidence
import campus
from portal_ui import PortalMixin, PAGE_ROUTES, POST_ROUTES

BASE=Path(__file__).resolve().parent

def e(x): return escape(str(x),quote=True)
def url(path,**kwargs): return path+"?"+urlencode(kwargs)
def field(label,name,placeholder="",kind="text",value="",extra=""):
    return f'<label>{e(label)}<input type="{kind}" name="{name}" value="{e(value)}" placeholder="{e(placeholder)}" {extra}></label>'
def btn(label,cls="primary"): return f'<button class="{cls}" type="submit">{e(label)}</button>'
def hidden(k,v): return f'<input type="hidden" name="{e(k)}" value="{e(v)}">'
def link(label,href,cls="secondary"): return f'<a class="button {cls}" href="{e(href)}">{e(label)}</a>'
def table(rows,columns):
    if not rows: return '<div class="empty">暂无相关记录</div>'
    return '<div class="table-wrap"><table><thead><tr>'+''.join(f'<th>{e(k)}</th>' for k in columns)+'</tr></thead><tbody>'+''.join('<tr>'+''.join(f'<td>{badge(row.get(k,"")) if k in ("状态","签到状态","补签申请") else e(row.get(k,""))}</td>' for k in columns)+'</tr>' for row in rows)+'</tbody></table></div>'
def badge(s):
    cls={"准时":"green","迟到":"amber","补签":"blue","缺勤":"red","未签到":"gray","签到中":"green","迟到通道":"amber","已结束":"gray","已签到":"green","待审核":"amber","已通过":"green","已驳回":"red"}.get(s,"gray")
    return f'<span class="badge {cls}">{e(s)}</span>' if s else ""
def metric(label,value,sub=""):
    return f'<div class="metric"><small>{e(label)}</small><strong>{e(value)}</strong><span>{e(sub)}</span></div>'
def card(content,cls=""): return f'<section class="card {cls}">{content}</section>'
def message(msg):
    if not msg:return ""
    positive=any(msg.startswith(x) for x in ("签到成功","签退成功","反馈已提交","补签申请已","已签到","场次已","审核完成","已退出","已提交","教师验证成功","证据处理完成"))
    return f'<div role="status" class="notice {"ok" if positive else "warn"}">{e(msg)}</div>'
def header(title,desc,tag=""):
    return f'<div class="pagehead"><div><div class="eyebrow">CLASSROOM / {e(tag or "WORKSPACE")}</div><h1>{e(title)}</h1><p>{e(desc)}</p></div><div class="date">{datetime.now():%Y.%m.%d}<br><small>服务器日期</small></div></div>'
CSS="""
:root{--ink:#183047;--muted:#657986;--line:#dce6e4;--bg:#eef3f1;--accent:#087e73;--nav:#123a3c;--white:#fff;--orange:#a45c0d}
*{box-sizing:border-box}body{margin:0;font:15px/1.55 "Segoe UI","Microsoft YaHei","Noto Sans CJK SC",Arial,sans-serif;color:var(--ink);background:var(--bg)}a{color:var(--accent);text-decoration:none}button,input,select,textarea{font:inherit}button,a.button{cursor:pointer}aside{position:fixed;top:0;bottom:0;width:235px;padding:26px 18px;background:var(--nav);color:#d3e6e3;display:flex;flex-direction:column;gap:9px}aside .brand{display:flex;align-items:center;gap:12px;margin:0 0 30px}.logo{width:44px;height:44px;background:#f3c772;color:#183f40;border-radius:14px;display:grid;place-items:center;font-size:24px;font-weight:900}aside strong{color:white;font-size:19px}aside small{font-size:11px;color:#a5cfca;letter-spacing:1px}nav a{display:block;padding:12px 14px;color:#c6ddda;border-radius:10px;margin:5px 0;font-size:14px}nav a.active,nav a:hover{background:#245556;color:white;font-weight:700}nav .group{padding:11px 14px 0;color:#82b0ab;font-size:11px;letter-spacing:1px}.asidefoot{margin-top:auto;font-size:12px;color:#9bbab7;padding:12px}.asidefoot b{color:#e2f2ef}main{margin-left:235px;padding:34px 5vw 45px;max-width:1450px}.pagehead{display:flex;justify-content:space-between;align-items:flex-start;gap:18px;margin-bottom:25px}.eyebrow{font-size:11px;color:var(--accent);font-weight:800;letter-spacing:1.4px}h1{font-size:32px;margin:7px 0 3px;line-height:1.25;letter-spacing:-1px}h2{font-size:20px;line-height:1.35;margin:0 0 12px}h3{font-size:16px;margin:18px 0 10px}p{color:var(--muted);margin:7px 0 12px}.date{font-size:16px;font-weight:700;text-align:right;border-left:2px solid #b8d8d3;padding-left:14px;white-space:nowrap}.date small{color:var(--muted);font-weight:400;font-size:11px}.card{padding:22px;background:white;border:1px solid var(--line);border-radius:17px;box-shadow:0 3px 12px rgba(18,58,60,.035);margin-bottom:18px;min-width:0}.layout{display:grid;grid-template-columns:1.18fr .82fr;gap:18px;align-items:start}.metrics{display:grid;grid-template-columns:repeat(4,1fr);gap:13px;margin-bottom:18px}.metric{background:white;border:1px solid var(--line);border-radius:15px;padding:17px;min-width:0}.metric small{font-size:12px;color:var(--muted)}.metric strong{font-size:30px;display:block;line-height:1.4;letter-spacing:-1px;font-variant-numeric:tabular-nums}.metric span{font-size:11px;color:var(--muted)}.spotlight{background:linear-gradient(115deg,#104847,#12776d);color:white;border:0;overflow:hidden}.spotlight h2{font-size:24px}.spotlight p{color:#c4e3de}.spotlight small{color:#c4e3de}.spotlight .steps{display:flex;gap:12px;flex-wrap:wrap;margin-top:15px}.steps span{background:#ffffff19;color:white;border:1px solid #ffffff31;border-radius:20px;padding:6px 11px;font-size:12px}.banner{padding:9px 14px;background:#fff2cf;border-radius:10px;margin:0 0 18px;color:#66480e;font-size:13px}label{font-size:12px;font-weight:700;color:#536970;display:block;margin:10px 0}input,select,textarea{width:100%;background:#fbfdfc;color:var(--ink);border:1px solid #cbdad7;padding:11px 12px;border-radius:9px;display:block;margin-top:6px;min-height:43px}textarea{resize:vertical}input:focus,select:focus,textarea:focus{outline:2px solid #68b4aa;outline-offset:1px}.primary,.secondary,.danger{border-radius:9px;padding:10px 15px;display:inline-block;color:white;background:var(--accent);border:1px solid transparent;font-weight:700;margin:4px 5px 4px 0}.secondary{background:#f0f7f5;color:#176c66;border-color:#cfe3df}.danger{background:#fff0e9;color:#9c3c28;border-color:#eed0c7}.row{display:flex;gap:12px;align-items:center;flex-wrap:wrap}.row>label{flex:1;min-width:125px}.wide{width:100%}.badge{display:inline-block;border-radius:99px;padding:4px 10px;font-size:11px;font-weight:800;white-space:nowrap}.green{background:#dff5e9;color:#186a48}.amber{background:#fff0cb;color:#98600e}.blue{background:#e7efff;color:#3861a7}.red{background:#fce6e3;color:#a33f35}.gray{background:#eef1f0;color:#61716f}.notice{padding:12px 15px;border-radius:10px;margin-bottom:16px;overflow-wrap:anywhere}.notice.ok{background:#def4e8;color:#166b42;border:1px solid #c3e9d3}.notice.warn{background:#fff2d2;color:#76540e;border:1px solid #f1e0a9}.muted{font-size:12px;color:var(--muted)}.table-wrap{overflow:auto;border:1px solid var(--line);border-radius:10px}table{border-collapse:collapse;width:100%;white-space:nowrap;text-align:left;font-size:13px}th{font-size:12px;color:#677f80;background:#f3f7f5}td,th{padding:10px 12px;border-bottom:1px solid #e6eeec}tr:last-child td{border-bottom:0}tr:nth-child(even){background:#f9fbfa}.empty{padding:24px;text-align:center;background:#f3f7f5;color:#687c7a;border:1px dashed #c9ddda;border-radius:10px}.progress{height:14px;border-radius:99px;background:#e4eeec;overflow:hidden;display:flex;margin:12px 0}.progress div{height:100%}.legend{display:flex;gap:12px;flex-wrap:wrap;color:var(--muted);font-size:12px}.dot{display:inline-block;width:9px;height:9px;border-radius:50%;margin-right:4px}.pin{font-size:44px;letter-spacing:8px;font-weight:800;line-height:1.2;font-variant-numeric:tabular-nums;color:#104847;margin:10px 0}.pinpanel{background:#e9f6f2;border:1px solid #cce7e0;border-radius:12px;padding:17px}.progressrow{display:grid;grid-template-columns:minmax(100px,1fr) 2fr 60px;gap:10px;align-items:center;padding:8px 0;border-bottom:1px solid var(--line);font-size:13px}.progressrow .bar{height:11px;border-radius:8px;background:#e4eeec}.bar div{height:100%;background:var(--accent);border-radius:8px}.lessonitem{display:flex;justify-content:space-between;align-items:center;gap:10px;padding:12px 0;border-bottom:1px solid var(--line)}.lessonitem:last-child{border-bottom:0}.lessonitem a{font-weight:bold}.footer{margin-top:25px;color:#6b8582;font-size:11px;text-align:center}.namecard{padding:15px;background:#f1f7f5;border-radius:12px;margin:8px 0}.namecard strong{font-size:18px}.split{display:grid;grid-template-columns:repeat(2,1fr);gap:12px}
@media(max-width:850px){aside{position:static;width:auto;display:block;padding:13px 16px}aside .brand{margin:0 0 9px}aside nav{display:flex;overflow:auto;gap:5px;white-space:nowrap}aside nav a{padding:8px 11px;margin:0}nav .group,.asidefoot{display:none}main{margin:0;padding:22px 16px}h1{font-size:27px}.layout{grid-template-columns:1fr}.metrics{grid-template-columns:repeat(2,1fr)}.date{font-size:13px}.card{padding:17px}.pin{font-size:36px}}
@media(prefers-reduced-motion:no-preference){a.button,button,nav a{transition:background .15s,color .15s}}
"""
PORTAL_CSS="""
:root{--ink:#172d3a;--muted:#586b77;--accent:#11786c;--nav:#112c37;--line:#dce5e7;--bg:#f4f7f8}
aside{overflow:auto;scrollbar-width:thin;gap:4px;width:245px;padding:23px 15px}aside .brand{margin-bottom:12px}aside nav{min-height:0}nav .group{padding-top:14px;color:#8eafbb}nav a{padding:8px 12px;margin:2px 0;font-size:14px}nav a.active,nav a:hover{background:#1c4d4d}aside .asidefoot{margin-top:15px}.logo{border-radius:13px;background:#c6eee0;color:#185b51}main{margin-left:245px;padding:30px 4vw 40px;max-width:1600px}h1{font-size:30px}.portal-hero{min-height:205px;border-radius:20px;background:linear-gradient(110deg,#153c48,#12685d);color:#fff;padding:30px 34px;margin-bottom:19px;display:flex;align-items:center;justify-content:space-between;gap:16px;overflow:hidden}.portal-hero h2{font-size:clamp(25px,3vw,37px);margin:9px 0}.portal-hero p{color:#d6e9e8;max-width:520px}.portal-hero .primary{background:#d9f4df;color:#17483e}.portal-hero .secondary{background:transparent;color:#e5f6ef;border-color:#6caca2}.tagline{font-size:13px;color:#b6e3d7}.hero-mark{display:grid;grid-template-columns:repeat(2,72px);gap:10px;transform:rotate(-9deg);flex:none}.hero-mark span{display:grid;place-items:center;width:72px;height:72px;border:1px solid #85b6aa88;background:#ffffff15;border-radius:20px;font-size:35px;font-weight:800;color:#c7e6dc}.hero-mark span:last-child{grid-column:2}.portal-grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px;margin:10px 0 23px}.portal-tile{display:flex;align-items:center;gap:13px;border:1px solid var(--line);border-radius:15px;background:white;padding:17px 14px;min-width:0;color:var(--ink)}.portal-tile:hover{border-color:#7ab6aa;box-shadow:0 4px 18px #153b4510}.portal-tile b{font-size:15px}.portal-tile p{font-size:12px;margin:4px 0;line-height:1.35}.tile-icon{display:grid;place-items:center;width:42px;height:42px;flex:none;border-radius:12px;background:#e3f3ef;color:#11786c;font-weight:800;font-size:19px}.tile-arrow{color:#68908b;margin-left:auto;font-size:22px}.notice-list{border-bottom:1px solid var(--line);padding:9px 0}.notice-list:last-child{border:none}.notice-list small{color:var(--muted)}.preserve{white-space:pre-wrap;overflow-wrap:anywhere}.meeting-item{display:grid;grid-template-columns:52px minmax(0,1fr) auto;align-items:center;gap:12px;border-bottom:1px solid var(--line);padding:12px 0}.meeting-date{display:grid;place-items:center;background:#e8f4f1;border-radius:12px;padding:5px;color:#176b60}.meeting-date strong{font-size:23px}.meeting-date small{font-size:10px}.meeting-item p{font-size:12px;margin:4px 0}.meeting-item form,.lessonitem form{display:inline-block}.access-code{font-size:20px;background:#e1f3ec;padding:12px;display:block;overflow-wrap:anywhere;border-radius:8px}.secret-card{border:2px solid #14957d}.work-content{padding:14px;border:1px solid var(--line);background:#f5f8f8;border-radius:10px;margin:12px 0;max-height:350px;overflow:auto}.scenario-row{display:grid;grid-template-columns:65px 1fr 100px;gap:10px;align-items:center;margin:12px 0;font-size:13px}.stackbar{display:flex;height:15px;background:#e5edeb;border-radius:9px;overflow:hidden}.stackbar i{display:block;height:100%}.matrix-cell{display:inline-grid;place-items:center;width:30px;height:30px;font-weight:800;border-radius:7px}.card .metrics{grid-template-columns:repeat(4,minmax(0,1fr))}a:focus-visible,button:focus-visible{outline:3px solid #5aac9a;outline-offset:3px}
@media(max-width:1100px){.portal-grid{grid-template-columns:repeat(2,minmax(0,1fr))}.meeting-item{grid-template-columns:50px 1fr}.meeting-item>div:last-child{grid-column:2}.layout{grid-template-columns:1fr}}@media(max-width:850px){aside{width:auto;padding:12px 15px}.asidefoot{display:none}aside nav{align-items:center;white-space:nowrap}aside nav form{display:inline-block}nav .group{display:none}main{margin:0;padding:20px 14px}.portal-hero{padding:24px 20px;min-height:170px}.hero-mark{grid-template-columns:repeat(2,46px);gap:8px}.hero-mark span{width:46px;height:46px;font-size:24px}.card .metrics{grid-template-columns:repeat(2,1fr)}}
@media(max-width:480px){.portal-grid{grid-template-columns:1fr;gap:9px}.hero-mark{display:none}.portal-hero h2{font-size:26px}.metric strong{font-size:25px}.pagehead .date{display:none}.row>label{min-width:100px}}
@media(min-width:851px){aside nav{flex:1 1 auto;overflow-y:auto;min-height:0;padding-right:3px}aside .asidefoot{flex:0 0 auto;margin-top:8px;padding:8px 10px}aside .brand{flex:0 0 auto}}
.lessonitem>a.button,.lessonitem a.button{flex-shrink:0;white-space:nowrap}.lessonitem>div:first-child{min-width:0;overflow-wrap:anywhere}
"""
class Context:
    def __init__(self,db,csv,password,demo=False,lan=False,cloud=False,desktop=False,instance_id=""):
        self.db=db; self.csv=csv; self.password=password; self.demo=demo; self.lan=lan; self.cloud=cloud; self.desktop=desktop; self.restricted=cloud or (desktop and not demo)
        self.instance_id=instance_id or secrets.token_hex(4).upper()
        self.lock=threading.Lock(); self.sessions={}; self.failures={}
        self.count=initialize(db,csv); smart.init_smart(db); evidence.cleanup(db); self.last_cleanup=time.monotonic()
    def cleanup_if_due(self):
        with self.lock:
            if time.monotonic()-self.last_cleanup<3600:return
            self.last_cleanup=time.monotonic()
        evidence.cleanup(self.db)
    def session(self,token):
        with self.lock:
            now=time.monotonic()
            for k in list(self.sessions):
                if self.sessions[k]["expires"]<=now: del self.sessions[k]
            if token not in self.sessions:
                token=secrets.token_urlsafe(32)
                self.sessions[token]={"csrf":secrets.token_urlsafe(24),"teacher":False,"expires":now+43200}
            s=self.sessions[token]; s["expires"]=now+43200
            return token,s
    def activate(self,token,teacher,student=None):
        with self.lock:
            self.sessions.pop(token,None)
            token=secrets.token_urlsafe(32); s={"csrf":secrets.token_urlsafe(24),"teacher":teacher,"student":student,"expires":time.monotonic()+43200}
            self.sessions[token]=s
            return token,s
    def permitted(self,key,maximum=12):
        with self.lock:
            now=time.monotonic(); prev=[v for v in self.failures.get(key,[]) if v>now-60]
            if len(prev)>=maximum:return False
            self.failures[key]=prev+[now]; return True

class Handler(PortalMixin,BaseHTTPRequestHandler):
    server_version="ClassroomPro/5.3"
    def log_message(self,*args): pass # 请求 URL、身份和口令不写日志
    @property
    def secure_cookie(self):
        return isinstance(self.connection,ssl.SSLSocket) or self.ctx.cloud
    @property
    def client_ip(self):
        # Trust only the single IP written by the local reverse proxy in cloud mode.
        if self.ctx.cloud and self.client_address[0] in ("127.0.0.1","::1"):
            from ipaddress import ip_address
            try:return str(ip_address(self.headers.get("X-Real-IP","")))
            except ValueError:pass
        return self.client_address[0]
    def initialize_request(self):
        self.ctx=self.server.context; self.ctx.cleanup_if_due(); parsed=urlsplit(self.path)
        self.route=parsed.path; self.query={k:v[-1] for k,v in parse_qs(parsed.query,keep_blank_values=True).items()}
        c=cookies.SimpleCookie()
        try:c.load(self.headers.get("Cookie",""))
        except cookies.CookieError:pass
        self.token,self.session=self.ctx.session(c["cc_session"].value if "cc_session" in c else "")
        if self.session.get("student") and not campus.validate_session(self.ctx.db,self.session["student"]):
            self.token,self.session=self.ctx.activate(self.token,False)
    def send_data(self,data,status=200,ctype="text/html; charset=utf-8",attachment=None):
        self.send_response(status); self.send_header("Content-Type",ctype);self.send_header("Content-Length",str(len(data)))
        self.send_header("Cache-Control","no-store");self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("X-Frame-Options","DENY");self.send_header("Referrer-Policy","no-referrer")
        self.send_header("Content-Security-Policy","default-src 'none'; style-src 'unsafe-inline'; script-src 'self'; img-src 'self' blob:; media-src 'self' blob:; form-action 'self'; base-uri 'none'; frame-ancestors 'none'")
        self.send_header("Permissions-Policy","geolocation=(self), camera=(self), microphone=()")
        self.send_header("Set-Cookie",f"cc_session={self.token}; Path=/; HttpOnly; SameSite=Strict"+("; Secure" if self.secure_cookie else ""))
        if attachment:self.send_header("Content-Disposition","attachment; filename*=UTF-8''"+quote(attachment))
        self.end_headers();self.wfile.write(data)
    def form(self,action,body,multipart=False): return f'<form action="{action}" method="post" {"enctype=multipart/form-data" if multipart else ""}>{hidden("csrf",self.session["csrf"])}{body}</form>'
    def redirect_teacher(self,msg,lid=None):
        self.session["flash"]=msg
        target=url("/teacher",id=lid) if lid is not None else "/teacher"
        self.send_response(303)
        self.send_header("Location",target);self.send_header("Content-Length","0")
        self.send_header("Cache-Control","no-store")
        self.send_header("Permissions-Policy","geolocation=(self), camera=(self), microphone=()")
        self.send_header("Set-Cookie",f"cc_session={self.token}; Path=/; HttpOnly; SameSite=Strict"+("; Secure" if self.secure_cookie else ""))
        self.end_headers()
    def layout(self,title,body):
        groups=[("工作空间",[("统一门户","/home"),("课堂签到","/"),("学生个人中心","/me"),("我的行动计划","/my-plan"),("我的教学任务","/my-tasks"),("日常签到","/daily"),("班级名单","/class-roster")])]
        if self.session["teacher"]:
            groups.extend([("教学管理",[("教学行动中心","/action-center"),("教师工作台","/teacher"),("课程管理","/courses"),("教学课表","/schedule"),("学生账户","/accounts"),("请假审批","/leave"),("教学公告","/notices"),("教学任务","/tasks")]),("统计与运维",[("策略沙盘与复盘","/lab"),("学期考勤对账","/reconcile"),("考勤洞察","/insights"),("证据核验","/evidence"),("数据中心","/data"),("审计记录","/audit"),("系统维护","/system")])])
            if hasattr(self.server,"roster_root"):groups.append(("班级管理",[("名单管理","/roster-admin")]))
        else:groups.append(("服务",[("教师工作台","/teacher"),("学生登录","/student-account")]))
        groups.append(("帮助",[("使用指南","/guide")]))
        nav_html="".join('<div class="group">'+e(label)+'</div>'+"".join(f'<a class="{"active" if self.route==path else ""}" href="{path}">{e(name)}</a>' for name,path in items) for label,items in groups)
        if self.session["teacher"] or self.student_identity:nav_html+=self.form("/logout",btn("退出当前账户","secondary"))
        demo='<div class="banner">教学演示模式 · 使用虚构名单与独立演示数据库，不计入真实出勤</div>' if self.ctx.demo else ""
        site_label="联机共享班级" if self.ctx.cloud else "本机独立数据库"
        privacy_label=("服务器编号："+self.ctx.instance_id+" · HTTPS") if self.ctx.cloud else "离线数据不跨设备同步"
        if self.ctx.restricted and not self.session["teacher"] and not self.student_identity: groups_count="班级专属 · 登录后查看"
        else:groups_count=f"{self.ctx.count} 名登记学生"
        html=f'<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{e(title)} · 课堂通</title><style>{CSS} {PORTAL_CSS} .evidence-panel{{background:#f3f8f7;border:1px solid #d5e7e2;padding:13px;border-radius:12px;margin:10px 0}} .evidence-panel video,.evidence-panel img{{max-width:100%;max-height:230px;border-radius:10px}} label.consent{{display:flex;align-items:flex-start;gap:8px;line-height:1.5}} label.consent input{{width:20px;min-height:20px;margin:0;flex:none}} .photo-thumb{{width:min(100%,380px);max-height:260px;object-fit:contain;border-radius:10px;border:1px solid #dce6e4}} [hidden]{{display:none!important}} </style><script defer src="/attendance.js"></script></head><body><aside><div class="brand"><div class="logo">✓</div><div><strong>课堂通 Pro</strong><br><small>SMART CAMPUS</small></div></div><nav>{nav_html}</nav><div class="asidefoot"><b>● {site_label}</b><br>SQLite · {groups_count}<br>{e(privacy_label)}</div></aside><main>{demo}{body}<div class="footer">课堂通 Pro · 智慧课堂 · 口令、定位与照片为辅助证据，非绝对在场证明</div></main></body></html>'
        self.send_data(html.encode())
    def guarded(self):
        if self.session["teacher"]:return True
        self.layout("教师验证",header("教师工作台","验证教师口令后才能查看名单、动态口令和考勤记录。","TEACHER ACCESS")+card(self.form("/login",field("教师口令","password","服务器管理员提供的口令" if self.ctx.cloud else "启动窗口中显示的口令","password",extra="required maxlength=128")+btn("进入工作台"))))
        return False
    def public_transport_allowed(self):
        if not self.server.context.cloud:return True
        return self.client_address[0] in ("127.0.0.1","::1") and self.headers.get("X-Forwarded-Proto","").lower()=="https"
    def reject_transport(self):
        self.send_error(403,"HTTPS reverse proxy required")
    def do_GET(self):
        if not self.public_transport_allowed():self.reject_transport();return
        if self.server.context.cloud and urlsplit(self.path).path=="/healthz":
            # Non-sensitive deployment check. Do not allocate a session or expose roster details.
            context=self.server.context
            data=json.dumps({"status":"ok","product":"classroom-pro","mode":"online","instance":context.instance_id,"demo":context.demo}).encode()
            self.send_response(200);self.send_header("Content-Type","application/json")
            self.send_header("Content-Length",str(len(data)));self.send_header("Cache-Control","no-store")
            self.send_header("X-Content-Type-Options","nosniff");self.end_headers();self.wfile.write(data);return
        self.initialize_request()
        try:
            if self.route=="/class-roster":
                self.class_roster()
            elif self.ctx.restricted and self.route in ("/","/daily") and not self.student_identity:
                self.student_account("正式班级需先使用本人学生账户登录，教师请进入教师工作台。")
            elif self.route=="/attendance.js": self.send_data((BASE/"attendance.js").read_bytes(),ctype="application/javascript; charset=utf-8")
            elif self.route in PAGE_ROUTES:self.portal_get()
            elif self.route=="/": self.student()
            elif self.route=="/daily": self.daily()
            elif self.route in ("/teacher","/insights","/audit","/export","/lesson-export","/project","/evidence","/photo","/data","/all-export","/exit-export","/backup"):
                if not self.guarded():return
                if self.route=="/teacher":self.teacher(self.session.pop("flash",""))
                elif self.route=="/insights":self.insights()
                elif self.route=="/audit":self.audit()
                elif self.route=="/export":self.export_daily()
                elif self.route=="/project":self.project()
                elif self.route=="/evidence":self.evidence_page()
                elif self.route=="/photo":self.photo_response()
                elif self.route=="/data":self.data_center()
                elif self.route=="/all-export":self.export_all()
                elif self.route=="/exit-export":self.export_exit()
                elif self.route=="/backup":self.backup()
                else:self.export_lesson()
            else:self.send_data(b"Not found",404,"text/plain")
        except (ValueError,KeyError) as x:self.layout("输入提示",header("请检查输入",str(x))+link("返回首页","/"))
    def do_POST(self):
        if not self.public_transport_allowed():self.reject_transport();return
        self.initialize_request()
        try:
            n=int(self.headers.get("Content-Length","0"))
            ct=self.headers.get("Content-Type","")
            multi=ct.lower().startswith("multipart/form-data")
            if n<1 or n>(evidence.MAX_PHOTO+32768 if multi else 65536):raise ValueError("提交内容过大或无效；照片须小于3 MB。")
            raw=self.rfile.read(n); photo=None
            if multi:
                if self.route!="/sign":raise ValueError("此页面不接受文件。")
                msg=BytesParser(policy=email_policy).parsebytes(("Content-Type: "+ct+"\r\nMIME-Version: 1.0\r\n\r\n").encode()+raw)
                if not msg.is_multipart():raise ValueError("照片表单格式无效。")
                f={}; seen=set()
                for part in msg.iter_parts():
                    k=part.get_param("name",header="content-disposition")
                    if not k or k in seen or len(seen)>=24:raise ValueError("表单字段异常。")
                    seen.add(k);value=part.get_payload(decode=True) or b""
                    if k=="photo":
                        photo=value or None
                    else:
                        if len(value)>4096:raise ValueError("字段过长。")
                        f[k]=value.decode("utf-8")
            else:f={k:v[-1] for k,v in parse_qs(raw.decode("utf-8"),keep_blank_values=True,max_num_fields=24).items()}
            if not hmac.compare_digest(f.get("csrf","").encode(),self.session["csrf"].encode()): self.send_data(b"Invalid CSRF token",403,"text/plain");return
            r=self.route
            if self.ctx.restricted and r in ("/sign","/makeup","/status","/signout","/pulse","/lookup","/daily-sign") and not self.student_identity:
                self.send_data("正式班级须先登录本人学生账户。".encode(),403,"text/plain; charset=utf-8");return
            if r=="/login":
                if self.ctx.permitted(("login",self.client_ip),8) and hmac.compare_digest(f.get("password","").encode(),self.ctx.password.encode()):
                    self.token,self.session=self.ctx.activate(self.token,True);self.redirect_teacher("教师验证成功。")
                else:self.layout("教师验证",header("教师口令验证","口令不正确或操作过于频繁，请稍后重试。")+card(self.form("/login",field("教师口令","password",kind="password",extra="required")+btn("进入工作台"))))
            elif r=="/logout":
                self.token,self.session=self.ctx.activate(self.token,False);self.portal_redirect("/home","已退出当前账户。")
            elif r in POST_ROUTES:self.portal_post(r,f)
            elif r in ("/create","/close","/review","/exit-open","/pulse-open","/evidence-review","/photo-delete"):
                if not self.guarded():return
                if r=="/create":
                    lid=smart.create_lesson(self.ctx.db,f["title"],int(f["late"]),int(f["duration"]),mode=f.get("mode","pin"),latitude=f.get("latitude"),longitude=f.get("longitude"),radius=f.get("radius",100),max_accuracy=f.get("max_accuracy",60),retention_days=f.get("retention",7),course_id=int(f["course_id"]) if f.get("course_id") else None,meeting_id=int(f["meeting_id"]) if f.get("meeting_id") else None);self.redirect_teacher("场次已创建。",lid)
                elif r=="/close":
                    lid=int(f["id"]);self.redirect_teacher("场次已结束。" if smart.close_lesson(self.ctx.db,lid) else "场次已经结束。",lid)
                elif r=="/exit-open":
                    lid=int(f["id"]);self.redirect_teacher("签退窗口已开启。" if evidence.open_exit(self.ctx.db,lid,int(f["minutes"])) else "该场次已开启过签退。",lid)
                elif r=="/pulse-open":
                    lid=int(f["id"]);self.redirect_teacher("课堂反馈已发布。" if evidence.open_pulse(self.ctx.db,lid,f["question"],int(f["minutes"])) else "该场次已经发布反馈。",lid)
                elif r in ("/evidence-review","/photo-delete"):
                    lid=int(f["id"])
                    changed=evidence.review_evidence(self.ctx.db,lid,f["sid"],f["review_state"],f["note"]) if r=="/evidence-review" else evidence.delete_photo(self.ctx.db,lid,f["sid"])
                    self.query["id"]=str(lid);self.evidence_page("证据处理完成。" if changed else "证据不存在或已删除。")
                else:
                    self.redirect_teacher("审核完成。" if smart.review(self.ctx.db,int(f["rid"]),f.get("decision")=="approve",f["note"]) else "该申请已处理。",int(f["lid"]))
            elif r in ("/sign","/makeup","/status","/signout","/pulse"):
                lid=int(f["id"]);self.query["id"]=str(lid)
                if campus.linked_course(self.ctx.db,lid) and (not self.student_identity or self.student_identity["student_id"]!=f.get("sid") or self.student_identity["name"]!=f.get("name")):
                    msg="正式课程场次必须用本人学生账户登录并提交本人信息。"
                elif self.student_identity and (self.student_identity["student_id"]!=f.get("sid") or self.student_identity["name"]!=f.get("name")):
                    msg="当前账户与提交身份不匹配。"
                elif not self.ctx.permitted(("student-ip",self.client_ip),120) or not self.ctx.permitted(("student",self.token,self.client_ip),15): msg="提交过于频繁，请稍后再试。"
                elif r=="/sign":msg=smart.lesson_sign(self.ctx.db,lid,f["sid"],f["name"],f["pin"],location={k:f.get(k,"") for k in ("lat","lon","accuracy")},photo=photo,consent=f.get("consent")=="yes")
                elif r=="/signout":msg=evidence.signout(self.ctx.db,lid,f["sid"],f["name"],f["pin"])
                elif r=="/pulse":msg=evidence.pulse_vote(self.ctx.db,lid,f["sid"],f["name"],int(f["score"]))
                elif r=="/makeup":msg=smart.request_makeup(self.ctx.db,lid,f["sid"],f["name"],f["reason"])
                else:msg=smart.personal_status(self.ctx.db,lid,f["sid"],f["name"])
                self.route="/";self.student(msg)
            elif r=="/lookup":
                self.route="/daily"
                matches=search_name(self.ctx.db,f["name"])
                if self.ctx.restricted:matches=[x for x in matches if x["student_id"]==self.student_identity["student_id"]]
                self.daily(matches=matches,lookup=True)
            elif r=="/daily-sign":
                self.route="/daily";matches=search_name(self.ctx.db,f["name"])
                sid=f["sid"]
                if self.ctx.restricted:matches=[x for x in matches if x["student_id"]==self.student_identity["student_id"]]
                if self.student_identity and sid!=self.student_identity["student_id"]:msg="当前学生账户不能签到其他学号。"
                elif not any(x["student_id"]==sid for x in matches):msg="姓名与学号不匹配。"
                else:msg=sign_in(self.ctx.db,sid)["message"]
                self.daily(msg,matches=matches,lookup=True)
            else:self.send_data(b"Not found",404,"text/plain")
        except (ValueError,KeyError,UnicodeError) as x:self.layout("提交提示",header("未完成操作",str(x))+link("返回首页","/"))
    def class_roster(self):
        self.route="/class-roster"
        if not self.session["teacher"] and not self.student_identity:
            self.student_account("仅班级已登录成员可查看名单。");return
        teacher=self.session["teacher"]
        rows=[{"姓名":r["name"],"学号":r["student_id"] if teacher or (self.student_identity and r["student_id"]==self.student_identity["student_id"]) else "••••••"+r["student_id"][-4:]} for r in campus.roster(self.ctx.db)]
        self.layout("班级名单",header("班级名单",f"共 {len(rows)} 名登记学生。"+("教师可核查完整名单。" if teacher else "其他同学学号仅展示末四位，保护个人信息。"),"CLASS ROSTER")+card(table(rows,["姓名","学号"])))
    def student(self,msg=""):
        ls=smart.lessons(self.ctx.db)
        active=[l for l in ls if l["phase"]!="已结束"]; ended=[l for l in ls if l["phase"]=="已结束"]
        sel=self.query.get("id",str(active[0]["id"] if active else (ended[0]["id"] if ended else "")))
        l=next((v for v in ls if str(v["id"])==sel),None)
        listing="".join(f'<div class="lessonitem"><div><a href="{e(url("/",id=x["id"]))}">{e(x["title"])}</a><br><span class="muted">{e(x["opened_at"])} · #{x["id"]}</span></div>{badge(x["phase"])}</div>' for x in ls[:12])
        intro=card('<small>随堂考勤 · 本场独立记录</small><h2>到课，从这里开始。</h2><p>选择老师发布的课堂场次，输入本人姓名、学号及当前课堂口令。错过签到后，可以提交补签申请。</p><div class="steps"><span>选择场次</span><span>核对身份</span><span>确认结果</span></div>',"spotlight")
        if l:
            identity=field("姓名","name","填写名单中的完整姓名",extra="required maxlength=80")+field("学号","sid","请输入完整学号",extra='required maxlength=30 inputmode="numeric"')+hidden("id",l["id"])
            if self.student_identity:
                identity='<div class="namecard"><b>'+e(self.student_identity["name"])+'</b><br><small>'+e(self.student_identity["student_id"])+'</small></div>'+hidden("name",self.student_identity["name"])+hidden("sid",self.student_identity["student_id"])+hidden("id",l["id"])
            pol=evidence.policy(self.ctx.db,l["id"]);mode=pol["mode"]
            if l["phase"]=="已结束":
                operate='<h2>补签申请</h2>'+self.form("/makeup",identity+'<label>补签原因<textarea name="reason" required minlength="3" maxlength="200" rows="3" placeholder="说明错过签到的原因"></textarea></label>'+btn("提交补签申请"))
            else:
                proof=""
                if mode in ("geo","both"):
                    proof+='<div class="evidence-panel"><b>位置签到</b><p>围栏半径 '+e(pol["radius"])+' 米；定位精度须不差于 '+e(pol["max_accuracy"])+' 米。仅保存计算距离和精度，不保存学生原始经纬度。</p>'+hidden("lat","")+hidden("lon","")+hidden("accuracy","")+'<button type="button" class="secondary" data-geo="student">获取我的位置</button><p data-geo-status role="status">等待你主动授权定位。拒绝权限可找教师人工核验。</p></div>'
                if mode in ("photo","both"):
                    proof+='<div class="evidence-panel" data-photo><b>拍照签到</b><p>拍摄课堂环境，避免无关人员和敏感资料。照片仅教师可见，最多保留 '+e(pol["retention_days"])+' 天，到期下次运行或访问证据中心时删除。不做脸部识别。</p><video autoplay playsinline muted hidden></video><img alt="本地照片预览" hidden><div class="row"><button type="button" data-camera-start class="secondary">打开相机</button><button type="button" data-camera-shot class="primary" disabled>拍照</button><button type="button" data-camera-stop class="secondary" disabled>关闭相机</button></div><label>拍照或选择 JPEG/PNG<input type="file" name="photo" accept="image/jpeg,image/png" capture="environment" required></label><p data-photo-status role="status">提交前仅本机预览，确认后上传班级服务器，单张上限3 MB。</p></div>'
                if mode!="pin": proof+='<label class="consent"><input type="checkbox" name="consent" value="yes" required>我已了解本场证据用途、保留方式及人工核验替代路径，同意提交本场指定证据。</label>'
                operate='<h2>确认场次签到</h2><p>'+e(evidence.MODES[mode])+'</p>'+self.form("/sign",identity+field("课堂口令","pin","教师端显示的 6 位口令",extra='required inputmode="numeric" pattern="[0-9]{6}" maxlength="6"')+proof+btn("确认签到"),multipart=mode in ("photo","both"))
            exit_info=evidence.exit_info(self.ctx.db,l["id"])
            pulse=evidence.pulse_info(self.ctx.db,l["id"])
            if exit_info and exit_info["active"]:
                operate+='<hr><h2>下课签退</h2><p>须已签到；签退截止 '+e(exit_info["ends"][11:16])+'。</p>'+self.form("/signout",identity+field("签退口令","pin","教师发布的新口令",extra='required inputmode="numeric" pattern="[0-9]{6}" maxlength="6"')+btn("确认签退"))
            if pulse and pulse["active"]:
                choices="".join(f'<option value="{i}">{i} 分</option>' for i in range(1,6))
                operate+='<hr><h2>课堂反馈</h2><p>'+e(pulse["question"])+'（1=低，5=高）。已签到学生可提交一次，仅教师汇总展示，不计成绩。</p>'+self.form("/pulse",identity+f'<label>选择评分<select name="score">{choices}</select></label>'+btn("提交反馈"))
            operate='<div class="row"><b>'+e(l["title"])+'</b>'+badge(l["phase"])+'</div><p>准时截止 '+e(l["late_at"][11:16])+' · 签到截止 '+e(l["ends_at"][11:16])+'</p>'+operate+'<details><summary>查询我的签到/补签状态</summary>'+self.form("/status",identity+btn("查询状态","secondary"))+'</details>'
            if campus.linked_course(self.ctx.db,l["id"]) and not self.student_identity:
                operate='<h2>正式课程需登录</h2><p>请使用教师单独发放的学生访问码登录后，从个人课表进入签到。</p>'+link("登录学生账户","/student-account","primary")
        else:operate='<h2>暂无课堂场次</h2><p>请等待教师创建场次，或使用原实验的每日签到功能。</p>'+link("进入日常签到","/daily")
        self.layout("学生签到",header("学生签到","独立场次、动态课堂口令与签到回执。","STUDENT")+message(msg)+intro+'<div class="layout">'+card(operate)+card('<h2>课堂场次</h2><p>点击场次切换，优先显示最新记录。</p>'+(listing or '<div class="empty">暂无场次</div>')+'<hr>'+link("每日签到（原实验）","/daily"))+'</div>')
    def daily(self,msg="",matches=None,lookup=False):
        body=header("日常签到","保留原作业要求：姓名检索、同名消歧、服务器时间及每日防重。","DAILY CHECK-IN")+message(msg)
        content='<h2>查询学生信息</h2>'+self.form("/lookup",field("姓名","name","请输入名单中的姓名",extra="required maxlength=80")+btn("查询姓名"))
        if lookup:
            if not matches:content+='<div class="notice warn">没有找到对应姓名，请核对名单。</div>'
            else:
                content+=f'<h3>找到 {len(matches)} 条记录，请核对本人信息</h3>'
                for p in matches:
                    content+=f'<div class="namecard"><strong>{e(p["name"])}</strong><br><span>{e(p["student_id"])}</span>'+self.form("/daily-sign",hidden("name",p["name"])+hidden("sid",p["student_id"])+btn("确认本人并签到"))+'</div>'
        self.layout("日常签到",body+card(content))
    def teacher(self,msg=""):
        self.route="/teacher";ls=smart.lessons(self.ctx.db);selected=self.query.get("id",str(ls[0]["id"]) if ls else "")
        lesson=next((l for l in ls if str(l["id"])==selected),None)
        modes="".join(f'<option value="{k}">{v}</option>' for k,v in evidence.MODES.items())
        config=f'<label>签到验证方式<select name="mode">{modes}</select></label><div class="evidence-panel" data-policy-geo><p>教室中心点：教师可填写已知坐标，或在教室点击定位。必须在安全浏览器环境中使用。</p><div class="row">{field("教室纬度","latitude","-90 至 90",kind="number",extra="step=any min=-90 max=90")}{field("教室经度","longitude","-180 至 180",kind="number",extra="step=any min=-180 max=180")}</div><button type="button" class="secondary" data-geo="teacher">使用此设备位置为教室中心</button><p data-geo-status></p><div class="row">{field("围栏半径（米）","radius",kind="number",value=100,extra="min=20 max=1000")}{field("精度上限（米）","max_accuracy",kind="number",value=60,extra="min=5 max=500")}</div></div>{field("照片保留天数（仅照片模式）","retention",kind="number",value=7,extra="required min=1 max=30")}'
        course_list=campus.courses(self.ctx.db,True)
        meeting=next((m for m in campus.meetings(self.ctx.db) if str(m["id"])==self.query.get("mid") and not m["cancelled"] and not m["lesson_id"] and not m["archived"]),None)
        if meeting:
            course_config=hidden("meeting_id",meeting["id"])+hidden("course_id",meeting["course_id"])+'<div class="notice ok">从课表发布：'+e(meeting["course_name"])+' · '+e(meeting["topic"])+'。使用该课程选课名单并要求学生账户验证。</div>'
            title_value=meeting["topic"]
        else:
            course_opts='<option value="">未关联课程（兼容原实验）</option>'+"".join(f'<option value="{c["id"]}">{e(c["name"])} · {c["size"]} 人</option>' for c in course_list)
            course_config='<label>关联课程<select name="course_id">'+course_opts+'</select></label><p class="muted">关联课程使用选课名单，要求学生账户登录；不关联则保留原实验流程。</p>'
            title_value=""
        form=self.form("/create",course_config+field("课程/课堂名称","title","例如：管理信息系统 · 第三次课",value=title_value,extra="required maxlength=80")+'<div class="row">'+field("准时窗口（分钟）","late",kind="number",value=5,extra="required min=1 max=179")+field("开放时长（分钟）","duration",kind="number",value=15,extra="required min=2 max=180")+'</div>'+config+btn("发布场次"))
        lst="".join('<div class="lessonitem"><div><a href="'+e(url("/teacher",id=x["id"]))+'">'+e(x["title"])+'</a><br><small>'+e(x["opened_at"])+'</small></div>'+badge(x["phase"])+'</div>' for x in ls[:20])
        out=header("教师工作台","课堂发布、签到监控、补签审核与原始每日考勤。","TEACHER")+message(msg)+'<div class="row">'+link("返回统一门户","/home")+link("从课表发布","/schedule")+link("策略沙盘与复盘","/lab")+'</div>'
        out+='<div class="layout">'+card('<h2>发布签到场次</h2><p>每个场次独立防重，自动区分准时和迟到。</p>'+form)+card('<h2>最近场次</h2>'+ (lst or '<div class="empty">尚未发布课堂</div>'))+'</div>'
        if lesson:
            lid=lesson["id"];r=smart.lesson_report(self.ctx.db,lid); c=r["counts"];pin,left=smart.current_pin(self.ctx.db,lid)
            out+=f'<h2>{e(r["title"])}　{badge(r["phase"])}</h2><div class="metrics">'+metric("登记学生",r["total"],"创建时名单快照")+metric("已签到",r["present"],"含补签通过")+metric("迟到",c["迟到"],"超过准时窗口")+metric("出勤率",f'{r["rate"]:.1f}%',"实到 / 应到")+'</div>'
            colors={"准时":"#168e76","迟到":"#e3a64d","补签":"#6688ce","缺勤":"#bd6253","未签到":"#c9d6d4"}
            progress='<div class="progress">'+''.join(f'<div style="width:{v/max(1,r["total"])*100:.3f}%;background:{colors[k]}"></div>' for k,v in c.items())+'</div><div class="legend">'+''.join(f'<span><i class="dot" style="background:{colors[k]}"></i>{k} {v}</span>' for k,v in c.items())+'</div>'
            if pin:
                code=f'<div class="pinpanel"><small>课堂动态口令 · 每 60 秒更新</small><div class="pin">{pin}</div><p>本次刷新时剩余 {left} 秒。过期后点击刷新获取最新口令。</p>{link("刷新口令和考勤",url("/teacher",id=lid))+link("投影大屏",url("/project",id=lid))}</div>'+self.form("/close",hidden("id",lid)+btn("结束本场签到","danger"))
            else:code='<div class="empty">签到已结束 · 可审核补签</div>'
            out+='<div class="layout">'+card('<h2>出勤构成</h2>'+progress+f'<p>准时截止 {e(r["late_at"])}<br>签到截止 {e(r["ends_at"])}</p>')+card('<h2>发布口令</h2>'+code)+'</div>'
            pol=evidence.policy(self.ctx.db,lid)
            proofs=evidence.records(self.ctx.db,lid)
            out+=card('<h2>签到验证策略</h2><p>'+e(evidence.MODES[pol["mode"]])+((' · 围栏半径 '+e(pol["radius"])+' 米 · 精度上限 '+e(pol["max_accuracy"])+' 米') if pol["radius"] else '')+' · 证据记录 '+str(len(proofs))+' 条</p>'+link("查看与核验证据",url("/evidence",id=lid)))
            ex=evidence.exit_info(self.ctx.db,lid,teacher=True)
            if ex:
                exit_body='<p>已签退 '+str(ex["count"])+' / '+str(ex["total"])+' 人 · 截止 '+e(ex["ends"])+'</p>'
                if ex["active"]:exit_body+='<div class="pinpanel"><small>签退动态口令（与签到独立）</small><div class="pin">'+e(ex["pin"])+'</div>'+link("刷新签退口令",url("/teacher",id=lid))+link("签退投影大屏",url("/project",id=lid))+'</div>'
                exit_body+=table(evidence.exit_rows(self.ctx.db,lid),["学号","姓名","签到时间","签退时间","签到至签退分钟"])+link("导出签退报表",url("/exit-export",id=lid))
            elif r["phase"]=="已结束":exit_body=self.form("/exit-open",hidden("id",lid)+field("签退窗口（分钟）","minutes",kind="number",value=10,extra="required min=1 max=30")+btn("开启下课签退"))
            else:exit_body='<p>签到截止后可以开启签退窗口；签到与签退的间隔不是连续在场证明。</p>'
            feedback=evidence.pulse_info(self.ctx.db,lid)
            if feedback:
                pulse_body='<p>'+e(feedback["question"])+' · '+str(feedback["n"])+' 人反馈 · 截止 '+e(feedback["ends"])+'</p>'
                pulse_body+='<div class="metrics">'+metric("平均评分",feedback["avg"] if feedback["avg"] is not None else "—","1–5分")+metric("有效反馈",feedback["n"])+'</div>'
                pulse_body+="".join(f'<div class="progressrow"><span>{k} 分</span><div class="bar"><div style="width:{v/max(1,feedback["n"])*100:.1f}%"></div></div><b>{v} 人</b></div>' for k,v in feedback["counts"].items())
            else:pulse_body=self.form("/pulse-open",hidden("id",lid)+field("反馈题（1=低，5=高）","question",value="本节课的知识掌握程度如何？",extra="required minlength=3 maxlength=100")+field("开放分钟","minutes",kind="number",value=20,extra="required min=1 max=60")+btn("发布课堂反馈"))
            out+=card('<h2>下课签退</h2>'+exit_body)+card('<h2>课堂互动反馈</h2><p>每场已签到学生限答一次。教师仅查看评分汇总，不直接展示个体答案。</p>'+pulse_body)
            state=self.query.get("state","全部"); key=self.query.get("q","").strip()
            records=[x for x in r["records"] if (state=="全部" or x["状态"]==state) and (not key or key in x["姓名"] or key in x["学号"])]
            opts="".join(f'<option {"selected" if x==state else ""}>{x}</option>' for x in ["全部","准时","迟到","补签","缺勤","未签到"])
            filterhtml=f'<form method="get" action="/teacher">{hidden("id",lid)}<div class="row"><label>状态<select name="state">{opts}</select></label>{field("搜索学生","q","姓名或学号",value=key)}{btn("筛选","secondary")}</div></form>'
            out+=card(f'<h2>场次名单与记录 · {len(records)} 人</h2>'+filterhtml+table(records,["学号","姓名","状态","时间","补签申请"])+link("导出完整场次 CSV",url("/lesson-export",id=lid))+link("导出筛选结果",url("/lesson-export",id=lid,state=state,q=key)))
            req=smart.requests(self.ctx.db,lid)
            reviews=""
            for x in req:
                reviews+=f'<div class="namecard"><b>{e(x["name"])} · {e(x["student_id"])}</b>　{badge(x["state"])}<p>{e(x["reason"])} · {e(x["requested_at"])}</p>'
                if x["state"]=="待审核":
                    reviews+=self.form("/review",hidden("rid",x["id"])+hidden("lid",lid)+field("审核意见","note","例如：核实确实到课",extra="required minlength=2 maxlength=200")+'<button class="primary" name="decision" value="approve">批准补签</button><button class="danger" name="decision" value="reject">驳回申请</button>')
                else:reviews+=f'<p>审核意见：{e(x["note"])}</p>'
                reviews+='</div>'
            out+=card('<h2>补签审核</h2>'+(reviews or '<div class="empty">暂无补签申请</div>'))
        day=self.query.get("day",date.today().isoformat());date.fromisoformat(day)
        state=self.query.get("daily_state","全部");key=self.query.get("daily_q","")
        r=attendance(self.ctx.db,day);records=[x for x in r["明细"] if (state=="全部" or x["签到状态"]==state) and (not key or key in x["姓名"] or key in x["学号"])]
        opts="".join(f'<option {"selected" if x==state else ""}>{x}</option>' for x in ["全部","已签到","未签到"])
        out+=card('<h2>原实验：按日考勤</h2><p>每日签到记录与课堂场次记录独立统计，不重复合并。</p><div class="metrics">'+metric("名单",r["总人数"])+metric("已签到",r["已签到"])+metric("未签到",r["未签到"])+metric("签到率",f'{r["签到率"]:.1f}%')+'</div><form method="get" action="/teacher">'+hidden("id",selected)+'<div class="row">'+field("考勤日期","day",kind="date",value=day)+f'<label>状态<select name="daily_state">{opts}</select></label>'+field("姓名或学号","daily_q",value=key)+btn("查询","secondary")+'</div></form>'+table(records,["学号","姓名","签到状态","签到时间"])+link("完整日报 CSV",url("/export",day=day))+link("筛选日报 CSV",url("/export",day=day,state=state,q=key)))
        self.layout("教师工作台",out)
    def project(self):
        lid=int(self.query["id"]);r=smart.lesson_report(self.ctx.db,lid);pin,left=smart.current_pin(self.ctx.db,lid)
        ex=evidence.exit_info(self.ctx.db,lid,teacher=True)
        exiting=not pin and ex and ex["active"]
        count=f'{ex["count"]} / {ex["total"]}' if exiting else f'{r["present"]} / {r["total"]}'
        phase_name="签退" if exiting else "签到"
        percent=round(100*ex["count"]/max(1,ex["total"]),1) if exiting else r["rate"]
        if exiting:pin=ex["pin"];left=60-int(datetime.now().timestamp())%60
        value=pin or "已截止"
        refresh='<meta http-equiv="refresh" content="5">' if pin else ""
        html=f'<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">{refresh}<title>课堂签到投影</title><style>{CSS} body{{background:#123a3c;color:white}} .screen{{max-width:1000px;margin:auto;padding:8vh 5vw;text-align:center}} .projpin{{font-size:clamp(50px,13vw,155px);font-weight:900;letter-spacing:.12em;color:#f3c772;line-height:1.25}} .screen p{{color:#d4e8e3;font-size:20px}} .screen h1{{font-size:clamp(24px,4vw,48px)}} .bigcount{{font-size:clamp(24px,5vw,55px);font-weight:800}}</style></head><body><div class="screen"><div class="eyebrow" style="color:#9dd8cb">课堂通 · 投影模式</div><h1>{e(r["title"])}</h1><p>课堂{phase_name}动态口令 · 每 60 秒换码 · 页面每 5 秒更新</p><div class="projpin">{e(value)}</div><p>{e(str(left)+" 秒（刷新时）" if pin else "可向教师申请补签")}</p><div class="bigcount">{e(count)} 人已{phase_name}</div><div class="progress"><div style="width:{percent}%;background:#f3c772"></div></div><p>仅显示汇总，不展示姓名和学号</p>{link("返回教师工作台",url("/teacher",id=lid))}</div></body></html>'
        self.send_data(html.encode())
    def evidence_page(self,msg=""):
        self.route="/evidence";ls=smart.lessons(self.ctx.db)
        if not ls:self.layout("证据核验",header("证据核验","尚无场次。"));return
        lid=int(self.query.get("id",ls[0]["id"]));p=evidence.policy(self.ctx.db,lid);rec=evidence.records(self.ctx.db,lid)
        opts="".join(f'<option value="{x["id"]}" {"selected" if x["id"]==lid else ""}>{e(x["title"])}</option>' for x in ls)
        out=header("证据核验","仅教师访问；照片和位置为辅助证据，核验结论不会自动处分学生。","EVIDENCE")+message(msg)+card(f'<form action="/evidence" method="get"><label>选择场次<select name="id">{opts}</select></label>{btn("查看证据","secondary")}</form><p>验证方式：{e(evidence.MODES[p["mode"]])} · {len(rec)} 条证据</p>')
        for r in rec:
            sid=r["student_id"];detail=f'<h2>{e(r["name"])} · {e(sid)}</h2><p>距离：{e(r["distance_m"] if r["distance_m"] is not None else "—")} 米 · 精度：{e(r["accuracy_m"] if r["accuracy_m"] is not None else "—")} 米 · {e(r["review_state"])}</p>'
            if r["has_photo"]:detail+=f'<img class="photo-thumb" src="{e(url("/photo",id=lid,sid=sid))}" alt="签到照片证据"><p class="muted">到期时间：{e(r["expires_at"])} · 不作为活体或人脸识别。</p>'+self.form("/photo-delete",hidden("id",lid)+hidden("sid",sid)+btn("立即删除照片","danger"))
            elif r["photo_deleted_at"]:detail+='<p>照片已删除，保留核验记录与摘要。</p>'
            detail+=self.form("/evidence-review",hidden("id",lid)+hidden("sid",sid)+'<label>人工结论<select name="review_state"><option>已核验</option><option>需复核</option></select></label>'+field("核验意见","note",value=r["review_note"] or "",extra="required minlength=2 maxlength=200")+btn("保存核验"))
            out+=card(detail)
        if not rec:out+=card('<div class="empty">该场次暂无位置或照片证据</div>')
        self.layout("证据核验",out)
    def photo_response(self):
        b=evidence.photo_bytes(self.ctx.db,int(self.query["id"]),self.query["sid"])
        if not b:self.send_data(b"Photo unavailable",404,"text/plain");return
        self.send_data(b[0],ctype=b[1])
    def data_center(self):
        ls=smart.lessons(self.ctx.db)
        self.layout("数据中心",header("数据中心","导出场次总表、签到签退记录，或进行数据库一致性备份。","DATA")+card('<h2>跨场次考勤总表</h2><p>适合期末综合考勤统计。包含场次编号、课程名称、学生身份、签到状态、签到时间与签退时间，不含照片及原始定位坐标。</p>'+link("下载全场次考勤 CSV","/all-export"))+card('<h2>数据库备份</h2><p>备份包含全体名单、签到证据和原始照片等私密数据。仅授权教师在本地保存，不可公开上传。恢复前关闭服务并保留当前数据库副本。导出的备份不会随原库照片过期自动删除，应依法妥善保管并定期销毁。</p>'+link("下载 SQLite 一致性备份","/backup","danger")))
    def export_all(self):
        rows=[]
        for l in smart.lessons(self.ctx.db):
            ex={v["学号"]:v["签退时间"] for v in evidence.exit_rows(self.ctx.db,l["id"])}
            for r in smart.lesson_report(self.ctx.db,l["id"])["records"]:
                rows.append({**r,"场次编号":l["id"],"场次":l["title"],"签到日期":l["opened_at"][:10],"签退时间":ex.get(r["学号"],"")})
        self.send_data(smart.csv_rows(rows,["场次编号","场次","签到日期","学号","姓名","状态","时间","签退时间","补签申请"]),ctype="text/csv; charset=utf-8",attachment="全场次考勤总表.csv")
    def export_exit(self):
        lid=int(self.query["id"]);self.send_data(smart.csv_rows(evidence.exit_rows(self.ctx.db,lid),["学号","姓名","签到时间","签退时间","签到至签退分钟"]),ctype="text/csv; charset=utf-8",attachment=f"场次_{lid}_签退.csv")
    def backup(self):
        import sqlite3
        evidence.cleanup(self.ctx.db)
        with tempfile.TemporaryDirectory(prefix="ccbackup-") as tmp:
            dest=Path(tmp)/"backup.db"
            source=sqlite3.connect(str(self.ctx.db));target=sqlite3.connect(str(dest))
            try:source.backup(target)
            finally:source.close();target.close()
            self.send_data(dest.read_bytes(),ctype="application/octet-stream",attachment="课堂通_私密数据库备份.db")
    def insights(self):
        d=smart.insights(self.ctx.db)
        bars="".join(f'<div class="progressrow"><span>{e(x["场次"])}</span><div class="bar"><div style="width:{x["出勤率"]}%"></div></div><b>{x["出勤率"]:.1f}%</b></div>' for x in d["trend"])
        self.layout("考勤洞察",header("考勤洞察","仅统计已结束场次；用于发现需要人工核实与关怀的记录。","INSIGHTS")+'<div class="metrics">'+metric("已结课场次",d["sessions"])+metric("综合出勤率",f'{d["rate"]:.1f}%' if d["rate"] is not None else "—","按实际应到人次加权")+metric("关注提醒",len(d["attention"]),"非自动处分")+'</div>'+card('<h2>逐场出勤率</h2>'+(bars or '<div class="empty">结束首个课堂场次后将自动生成趋势</div>')+table(d["trend"],["场次","应到","实到","迟到","出勤率"]))+card('<h2>教师关注清单</h2><p>规则：最近连续缺勤 ≥ 2 场，或累计迟到 ≥ 2 场。仅基于记录，不推断原因，不等同学业表现。</p>'+table(d["attention"],["学号","姓名","应到","缺勤","迟到","补签","连续缺勤","提醒原因"])))
    def audit(self):
        self.layout("审计记录",header("操作审计","最近 500 条场次、签到及补签审核操作，保留实际服务器时间。","AUDIT")+card(table(smart.audit_rows(self.ctx.db),["事件","场次","学号","时间","详情"])))
    def export_daily(self):
        day=self.query.get("day",date.today().isoformat());date.fromisoformat(day);r=attendance(self.ctx.db,day);state=self.query.get("state","全部");key=self.query.get("q","")
        r["明细"]=[x for x in r["明细"] if (state=="全部" or x["签到状态"]==state) and (not key or key in x["姓名"] or key in x["学号"])]
        self.send_data(attendance_csv(r),ctype="text/csv; charset=utf-8",attachment=f"每日签到_{day}.csv")
    def export_lesson(self):
        r=smart.lesson_report(self.ctx.db,int(self.query["id"]));state=self.query.get("state","全部");key=self.query.get("q","")
        rows=[{**x,"场次":r["title"],"场次编号":r["id"]} for x in r["records"] if (state=="全部" or x["状态"]==state) and (not key or key in x["姓名"] or key in x["学号"])]
        self.send_data(smart.csv_rows(rows,["场次编号","场次","学号","姓名","状态","时间","补签申请"]),ctype="text/csv; charset=utf-8",attachment=f"场次考勤_{r['id']}.csv")

def seed_demo(db):
    """纯虚构的历史演示记录；仅由演示模式调用，绝不写正式数据库。"""
    from core import connect
    with connect(db) as c: roster=[dict(r) for r in c.execute("SELECT * FROM students ORDER BY student_id")]
    for num in range(3):
        t=datetime.now()-timedelta(days=3-num)
        lid=smart.create_lesson(db,f"演示课程 · 第{num+1}次课",5,20,t)
        for k,student in enumerate(roster):
            if k==0 or (k==1 and num>=1):continue
            at=t+timedelta(minutes=7 if k==2 and num>=1 else 2)
            pin,_=smart.current_pin(db,lid,at)
            smart.lesson_sign(db,lid,student["student_id"],student["name"],pin,at)
        smart.close_lesson(db,lid,t+timedelta(minutes=15))
    # 额外模拟一条需人工审核的待办，教师现场批准或驳回。
    l=smart.lessons(db)[0]; s=roster[0]
    smart.request_makeup(db,l["id"],s["student_id"],s["name"],"演示：到课后手机临时无法联网。")

def create_server(ctx,host="127.0.0.1",port=0):
    server=ThreadingHTTPServer((host,port),Handler);server.context=ctx;return server

def main():
    parser=argparse.ArgumentParser();parser.add_argument("--demo",action="store_true");parser.add_argument("--lan",action="store_true");parser.add_argument("--no-browser",action="store_true");parser.add_argument("--cert");parser.add_argument("--key");parser.add_argument("--desktop-control",type=Path,help="Private desktop session directory");parser.add_argument("--strict-local",action="store_true",help="Require student authentication in formal local mode");args=parser.parse_args()
    lan=args.lan or os.getenv("CHECKIN_LAN_MODE")=="1"
    if (args.desktop_control or args.strict_local) and lan:parser.error("Desktop control is loopback only.")
    demo=args.demo or lan or bool(os.getenv("CHECKIN_DEMO"))
    password=os.getenv("CHECKIN_TEACHER_PASSWORD") or secrets.token_urlsafe(9)
    demo_dir=tempfile.TemporaryDirectory(prefix="classroom-demo-") if demo else None
    if demo:
        roster=Path(os.getenv("CHECKIN_CSV_PATH",str(BASE/"tests"/"mobile_demo.csv")))
        # LAN 强制虚构名单；防止意外泄露正式名单。
        if lan:roster=BASE/"tests"/"mobile_demo.csv"
        elif args.demo:roster=BASE/"tests"/"mobile_demo.csv"
        db=Path(demo_dir.name)/"demo.db"
    else:
        roster=Path(os.getenv("CHECKIN_CSV_PATH",str(BASE/"student.csv")));db=Path(os.getenv("CHECKIN_DB_PATH",str(BASE/"checkin.db")))
    ctx=Context(db,roster,password,demo,lan,desktop=bool(args.desktop_control or args.strict_local))
    if demo:
        seed_demo(db)
        # 沙盘示例：完全虚构的坐标与距离，仅用于演示算法，不代表实际到课。
        t=datetime.now()-timedelta(days=1,hours=2)
        geo_demo=smart.create_lesson(db,"定位策略实验 · 合成坐标样本",5,20,t,mode="geo",latitude=0,longitude=0,radius=150,max_accuracy=50)
        from core import connect
        with connect(db) as cx:fake=[dict(v) for v in cx.execute("SELECT student_id,name FROM students ORDER BY student_id")]
        for student,(distance,acc) in zip(fake,[(6,8),(28,14),(55,20),(78,30),(105,40)]):
            at=t+timedelta(minutes=2);pin=smart.current_pin(db,geo_demo,at)[0]
            smart.lesson_sign(db,geo_demo,student["student_id"],student["name"],pin,at,location={"lat":0,"lon":distance/111195.08,"accuracy":acc},consent=True)
        smart.close_lesson(db,geo_demo,t+timedelta(minutes=15))
        cid=campus.create_course(db,"DEMO-MIS","演示课程 · 管理信息系统","演示学期","虚构教学楼 A101")
        # 历史关联课程用于演示请假与考勤对账，全部为虚构数据。
        oldstart=(datetime.now()-timedelta(days=4)).replace(second=0,microsecond=0)
        oldmid=campus.create_meeting(db,cid,"历史课堂 · 对账示例",oldstart,oldstart+timedelta(hours=1),"虚构教学楼 A101")
        rid=campus.apply_leave(db,"900000000002",oldmid,"演示：参加经批准的教学活动。",oldstart-timedelta(hours=1))
        campus.review_leave(db,rid,True,"演示：已核实。")
        campus.apply_leave(db,"900000000004",oldmid,"演示：等待老师核验。",oldstart-timedelta(hours=1))
        oldlid=smart.create_lesson(db,"历史课堂 · 对账示例",5,20,oldstart,course_id=cid,meeting_id=oldmid)
        for stu,mins in [(fake[0],2),(fake[2],7),(fake[4],2)]:
            at=oldstart+timedelta(minutes=mins)
            smart.lesson_sign(db,oldlid,stu["student_id"],stu["name"],smart.current_pin(db,oldlid,at)[0],at)
        smart.close_lesson(db,oldlid,oldstart+timedelta(minutes=15))
        start=datetime.now().replace(second=0,microsecond=0)+timedelta(minutes=5)
        mid=campus.create_meeting(db,cid,"正式课程流程演示",start,start+timedelta(hours=1),"虚构教学楼 A101")
        student_code=campus.issue_account(db,"900000000001")
        import teaching
        teaching.publish_task(db,cid,"课堂实践任务 · 信息系统需求分析","用不少于两句话说明一个现实教学管理痛点及可行的信息系统解决方案。此为虚构演示任务。",datetime.now()+timedelta(days=2),allow_late=True)
        campus.publish_notice(db,"欢迎体验课堂通 Pro","当前为虚构演示。可用终端显示的学生访问码登录个人中心；教师可从课表发布正式关联课程，并尝试请假审批。")
        smart.create_lesson(db,"照片签到练习 · 虚构名单",5,30,mode="photo",retention_days=1)
        smart.create_lesson(db,"今日课堂 · 实时签到演示",5,30)
    for port in range(8501,8521):
        try:server=create_server(ctx,"0.0.0.0" if lan else "127.0.0.1",port);break
        except OSError:continue
    else:server=create_server(ctx,"0.0.0.0" if lan else "127.0.0.1",0)
    if bool(args.cert)!=bool(args.key):raise SystemExit("Both --cert and --key are required for HTTPS.")
    if args.cert:
        tls=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);tls.minimum_version=ssl.TLSVersion.TLSv1_2
        tls.load_cert_chain(args.cert,args.key);server.socket=tls.wrap_socket(server.socket,server_side=True)
    port=server.server_address[1];address=f'{"https" if args.cert else "http"}://127.0.0.1:{port}' 
    if args.desktop_control:
        control=args.desktop_control.resolve()
        control.mkdir(parents=True,exist_ok=True)
        ready={"url":address+"/home","teacher_password":password,"roster_count":ctx.count,"demo":demo,"student_id":"900000000001" if demo else "", "student_code":student_code if demo else ""}
        # The file is private, transient, atomically published and removed by the launcher.
        pending=control/"ready.tmp"
        with pending.open("w",encoding="utf-8") as out:
            json.dump(ready,out,ensure_ascii=False)
        os.replace(pending,control/"ready.json")
        def watch_controller():
            while True:
                time.sleep(.5)
                beat=control/"heartbeat"
                try:stale=time.time()-beat.stat().st_mtime>90
                except OSError:stale=True
                if (control/"stop.request").exists() or stale:
                    server.shutdown()
                    return
        threading.Thread(target=watch_controller,daemon=True).start()
        print(f"Desktop mode ready (roster={ctx.count}, demo={demo}, loopback port={port}).",flush=True)
    else:
        print(f"Classroom Lab / Unified Portal\nURL: {address}/home\nTeacher password: {password}\nRoster: {ctx.count} students\nDemo mode: {demo}\nPress Ctrl+C to stop.",flush=True)
        if demo:print(f"Demo student: 900000000001 | access code: {student_code}",flush=True)
    if lan:print(f"Mobile: use your PC Wi-Fi IPv4 address with port {port}/home; trusted Wi-Fi only. GPS/camera live preview require trusted HTTPS on mobile.",flush=True)
    if not args.no_browser and not args.desktop_control:threading.Timer(.5,lambda:webbrowser.open(address+"/home")).start()
    try:server.serve_forever()
    except KeyboardInterrupt:pass
    finally:
        server.server_close()
        if demo_dir:demo_dir.cleanup()
if __name__=="__main__":main()

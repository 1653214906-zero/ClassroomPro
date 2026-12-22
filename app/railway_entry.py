"""Railway single-service, persistent-volume deployment; teacher-authorized roster.

The platform edge terminates TLS. No TCP Proxy or other service in the project.
No free-plan local filesystem fallback: refuse startup without the /data volume.
"""
from __future__ import annotations
import os, re, secrets, signal, threading, sys, time
from roster_admin import RosterAdminMixin, get_active, db_roster, context_for
from pathlib import Path
from ipaddress import ip_address
from urllib.parse import urlsplit
from cloud_entry import BoundedServer
from web import Context, Handler, table
from core import connect, load_roster

BASE = Path(__file__).resolve().parent
ROSTER = BASE / "demo_roster.csv"
PUBLIC_RE = re.compile(r"[a-z0-9][a-z0-9-]*\.up\.railway\.app")

class RailwayHandler(RosterAdminMixin, Handler):
    def do_GET(self):
        if urlsplit(self.path).path in ("/roster-admin","/roster-archive"):
            if not self.public_transport_allowed():self.reject_transport();return
            self.roster_get()
        else:super().do_GET()
    def do_POST(self):
        if urlsplit(self.path).path in ("/roster-preview","/roster-confirm"):
            if not self.public_transport_allowed():self.reject_transport();return
            self.roster_post()
        else:super().do_POST()
    def class_roster(self):
        if not self.ctx.demo and not self.session["teacher"]:
            if not self.student_identity:return self.student_account("仅教师或本人登录后查看。")
            self.layout("个人名单", "<h1>本人登记信息</h1><p>其他学生名单仅教师可见。</p>"+table([{"学号":self.student_identity["student_id"],"姓名":self.student_identity["name"]}],["学号","姓名"]));return
        super().class_roster()

    def public_transport_allowed(self):
        # Non-sensitive readiness probe. No cookies or database data.
        if self.command == "GET" and urlsplit(self.path).path == "/healthz":
            return True
        if self.headers.get("X-Forwarded-Proto","").lower() != "https":
            return False
        # The managed ingress provides these headers. Don't configure a raw TCP proxy.
        edge = self.headers.get("X-Railway-Edge","")
        if not edge or len(edge)>128:
            return False
        host = self.headers.get("X-Forwarded-Host","").lower().rstrip(".")
        if not PUBLIC_RE.fullmatch(host):
            return False
        configured = getattr(self.server, "public_domain", "")
        if configured and host != configured:
            return False
        try:
            ip_address(self.headers.get("X-Real-IP",""))
        except ValueError:
            return False
        return True

    @property
    def client_ip(self):
        if self.public_transport_allowed():
            try:
                return str(ip_address(self.headers.get("X-Real-IP","")))
            except ValueError:
                pass
        return self.client_address[0]

def make_server(mount, password, port=8080, host="0.0.0.0", domain="", allow_roster=False):
    if not 16 <= len(password) <= 128:
        raise ValueError("Set CHECKIN_TEACHER_PASSWORD to a private 16-128 character password.")
    root = Path(mount)
    if not root.is_dir():
        raise ValueError("Attach a Railway volume at /data before deploying.")
    roster = load_roster(ROSTER)
    if len(roster) != 57 or any(
        sid != f"99000000{i:04d}" or name != f"演示学生{i:02d}"
        for i,(sid,name) in enumerate(roster,1)
    ):
        raise ValueError("This public demo must use its 57 synthetic students.")
    db = get_active(root)
    demo = db.name == "classroom_demo.db"
    if not demo and not allow_roster:raise ValueError("Real roster active: school authorization variable required.")
    if demo and db.exists():
        with connect(db) as c:
            old = {(r["student_id"],r["name"]) for r in c.execute("SELECT student_id,name FROM students")}
        if old != set(roster):
            raise ValueError("Do not attach a real roster or an unrelated database to the demo.")
    identity = root / "instance_id.txt"
    try:
        with identity.open("x", encoding="ascii") as f:
            f.write(secrets.token_hex(4).upper())
    except FileExistsError:
        pass
    instance = identity.read_text(encoding="ascii").strip()
    if not re.fullmatch(r"[A-F0-9]{8}",instance):
        raise ValueError("Invalid demo server ID.")
    server = BoundedServer((host, port), RailwayHandler)
    try:
        server.context = Context(db, ROSTER, password, demo=True, cloud=True, instance_id=instance) if demo else context_for(db,db_roster(db),password,instance)
        server.roster_root=root;server.roster_lock=threading.Lock();server.allow_roster=allow_roster
        domain=domain.lower().strip().rstrip(".")
        if domain and not PUBLIC_RE.fullmatch(domain):
            raise ValueError("Use Railway's generated HTTPS domain for this demo.")
        server.public_domain = domain
    except BaseException:
        server.server_close()
        raise
    return server

def main():
    if sys.version_info < (3,11):
        raise SystemExit("Python 3.11 or later required.")
    # Fixed UTC+08 China standard time even in minimal Linux images.
    os.environ["TZ"] = "CST-8"
    if hasattr(time,"tzset"):
        time.tzset()
    os.umask(0o077)
    mount=os.environ.get("RAILWAY_VOLUME_MOUNT_PATH","")
    if mount != "/data":
        raise SystemExit("Attach one persistent Railway volume mounted at /data. No ephemeral database.")
    mountinfo=Path("/proc/self/mountinfo")
    actual_mount = Path(mount).is_mount() or (mountinfo.is_file() and any(
        len(line.split()) > 4 and line.split()[4] == mount
        for line in mountinfo.read_text().splitlines()))
    if not actual_mount:
        raise SystemExit("/data is not a mounted volume. Refusing to start.")
    server=make_server(mount,os.environ.get("CHECKIN_TEACHER_PASSWORD",""),
                       int(os.environ.get("PORT","8080")),domain=os.environ.get("RAILWAY_PUBLIC_DOMAIN",""),allow_roster=os.environ.get("CHECKIN_ALLOW_REAL_ROSTER","")=="1")
    def stop(*_):
        threading.Thread(target=server.shutdown,daemon=True).start()
    signal.signal(signal.SIGTERM,stop)
    signal.signal(signal.SIGINT,stop)
    print(f"Classroom Pro 5.3 ready; port={server.server_address[1]}; persistent database",flush=True)
    try:
        server.serve_forever()
    finally:
        server.server_close()

if __name__ == "__main__":
    main()

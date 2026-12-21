"""独立 HTTPS 云端入口：仅监听回环地址，依赖本机的 Caddy/Nginx HTTPS 反代。
不使用 ChatGPT、外部 API、VPN、CDN 或浏览器插件。班级数据留在指定 SQLite 文件。
"""
from __future__ import annotations
import os,sys,threading,signal,re,secrets
from pathlib import Path
from http.server import ThreadingHTTPServer
from web import Context,Handler
from core import load_roster

class BoundedServer(ThreadingHTTPServer):
    daemon_threads=True
    request_queue_size=64
    def __init__(self,address,handler):
        super().__init__(address,handler)
        self._slots=threading.BoundedSemaphore(40)
    def get_request(self):
        sock,addr=super().get_request()
        sock.settimeout(30)
        return sock,addr
    def process_request(self,request,address):
        if not self._slots.acquire(blocking=False):
            try:request.sendall(b"HTTP/1.0 503 Service Unavailable\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
            except OSError:pass
            finally:self.shutdown_request(request)
            return
        try:super().process_request(request,address)
        except BaseException:
            self._slots.release();raise
    def process_request_thread(self,request,address):
        try:super().process_request_thread(request,address)
        finally:self._slots.release()

def main():
    if sys.version_info < (3,11):raise SystemExit("Python 3.11+ required")
    password=os.getenv("CHECKIN_TEACHER_PASSWORD","")
    if len(password)<16:raise SystemExit("Set a strong CHECKIN_TEACHER_PASSWORD (16+ characters) in the service environment")
    db=Path(os.environ["CHECKIN_DB_PATH"]).resolve()
    roster=Path(os.environ["CHECKIN_CSV_PATH"]).resolve()
    if not roster.is_file():raise SystemExit("Private roster file not found")
    if not load_roster(roster):raise SystemExit("Private roster is empty")
    db.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    os.umask(0o077)
    # An instance identifier is non-secret and stable across server restarts.
    instance=os.getenv("CHECKIN_INSTANCE_ID","").strip().upper()
    if not instance:
        ident=db.parent/"instance-id.txt"
        try:
            with ident.open("x",encoding="ascii") as f:f.write(secrets.token_hex(4).upper())
        except FileExistsError:pass
        instance=ident.read_text(encoding="ascii").strip()
    if not re.fullmatch(r"[A-Z0-9]{8,16}",instance):raise SystemExit("Invalid CHECKIN_INSTANCE_ID")
    demo=os.getenv("CHECKIN_CLOUD_DEMO","0")=="1"
    server=BoundedServer(("127.0.0.1",int(os.getenv("CHECKIN_PORT","8501"))),Handler)
    server.context=Context(db,roster,password,demo=demo,cloud=True,instance_id=instance)
    def stop(*_):threading.Thread(target=server.shutdown,daemon=True).start()
    signal.signal(signal.SIGTERM,stop);signal.signal(signal.SIGINT,stop)
    print(f"Classroom Pro: HTTPS proxy mode; loopback port={server.server_address[1]}; roster={server.context.count}",flush=True)
    try:server.serve_forever()
    finally:server.server_close()
if __name__=="__main__":main()

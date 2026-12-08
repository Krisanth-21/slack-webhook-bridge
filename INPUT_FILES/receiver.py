import json, os, sqlite3
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
DB=Path(__file__).with_name('receiver_log.sqlite')
def connect():
    db=sqlite3.connect(DB); db.execute('CREATE TABLE IF NOT EXISTS deliveries (event_id TEXT PRIMARY KEY, payload TEXT, received_at TEXT DEFAULT CURRENT_TIMESTAMP)'); return db
class Handler(BaseHTTPRequestHandler):
    def reply(self, status, data):
        b=json.dumps(data).encode(); self.send_response(status); self.send_header('Content-Type','application/json'); self.end_headers(); self.wfile.write(b)
    def do_GET(self):
        if self.path!='/deliveries': return self.reply(404,{})
        with connect() as db: rows=db.execute('SELECT event_id,payload,received_at FROM deliveries ORDER BY received_at').fetchall()
        self.reply(200,[dict(event_id=e,payload=json.loads(p),received_at=t) for e,p,t in rows])
    def do_POST(self):
        if self.path!='/hooks/notify': return self.reply(404,{})
        if os.environ.get('RECEIVER_FAIL')=='1': return self.reply(503,{'error':'temporarily unavailable'})
        try:
            data=json.loads(self.rfile.read(int(self.headers.get('Content-Length','0')))); event=self.headers.get('X-Event-ID'); assert event and isinstance(data,dict) and set(data)=={'text'} and isinstance(data['text'],str)
        except (ValueError,AssertionError,TypeError): return self.reply(400,{'error':'invalid notification'})
        with connect() as db: db.execute('INSERT OR IGNORE INTO deliveries(event_id,payload) VALUES (?,?)',(event,json.dumps(data)))
        self.reply(200,{'ok':True})
if __name__=='__main__': ThreadingHTTPServer(('127.0.0.1',8766),Handler).serve_forever()

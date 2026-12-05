"""Persistent message queue and terminal event history; never stores microphone audio."""
import sqlite3
import threading
import time
import uuid

MAX_BYTES=120
MODES={'normal':0,'fast':1,'fastest':2}

def validate_message(text,mode):
    if not isinstance(text,str) or not text.strip():
        raise ValueError('Message must contain text')
    if len(text.encode('utf-8'))>MAX_BYTES:
        raise ValueError('Message must be at most 120 UTF-8 bytes')
    if mode not in MODES:
        raise ValueError('Mode must be normal, fast or fastest')
    return text,mode

class Store:
    def __init__(self,path):
        self.lock=threading.RLock()
        self.db=sqlite3.connect(path,check_same_thread=False)
        self.db.row_factory=sqlite3.Row
        self.db.executescript('''
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS messages(
          id TEXT PRIMARY KEY, direction TEXT, text TEXT, payload_hex TEXT,
          mode TEXT, status TEXT, created_at REAL, updated_at REAL, error TEXT DEFAULT '');
        CREATE TABLE IF NOT EXISTS events(
          seq INTEGER PRIMARY KEY AUTOINCREMENT, message_id TEXT, direction TEXT,
          text TEXT, payload_hex TEXT, mode TEXT, status TEXT, time REAL, error TEXT);
        CREATE TABLE IF NOT EXISTS totals(name TEXT PRIMARY KEY,value INTEGER);
        ''')
        self.db.commit()
        with self.lock:
            rows=self.db.execute("SELECT id FROM messages WHERE direction='TX' AND status='transmitting'").fetchall()
            for row in rows:self.finish(row['id'],'failed','Service restarted during transmission; not automatically replayed')

    def enqueue(self,text,mode='fast'):
        text,mode=validate_message(text,mode)
        with self.lock,self.db:
            count=self.db.execute("SELECT count(*) FROM messages WHERE status IN ('queued','transmitting')").fetchone()[0]
            if count>=20:raise ValueError('Transmit queue is full')
            return self._insert('TX',text,text.encode().hex(),mode,'queued')

    def _insert(self,direction,text,payload_hex,mode,status):
        identity=uuid.uuid4().hex;now=time.time()
        self.db.execute('INSERT INTO messages VALUES(?,?,?,?,?,?,?,?,?)',(identity,direction,text,payload_hex,mode,status,now,now,''))
        return identity

    def receive(self,payload,received_at=None):
        with self.lock,self.db:
            identity=self._insert('RX',payload.decode('utf-8',errors='replace'),payload.hex(),'auto','received')
            if received_at is not None:
                self.db.execute('UPDATE messages SET created_at=?,updated_at=? WHERE id=?',(received_at,received_at,identity))
            self._event(identity)
            return identity

    def take(self):
        with self.lock,self.db:
            row=self.db.execute("SELECT * FROM messages WHERE status='queued' ORDER BY created_at LIMIT 1").fetchone()
            if not row:return None
            self.db.execute("UPDATE messages SET status='transmitting',updated_at=? WHERE id=?",(time.time(),row['id']))
            return dict(row)

    def finish(self,identity,status,error=''):
        if status not in ('sent','failed'):raise ValueError('Invalid terminal state')
        with self.lock,self.db:
            row=self.db.execute('SELECT status FROM messages WHERE id=?',(identity,)).fetchone()
            if not row or row['status'] in ('sent','failed'):return
            self.db.execute('UPDATE messages SET status=?,updated_at=?,error=? WHERE id=?',(status,time.time(),error[:300],identity))
            self._event(identity)

    def _event(self,identity):
        row=self.db.execute('SELECT * FROM messages WHERE id=?',(identity,)).fetchone()
        self.db.execute('INSERT INTO events(message_id,direction,text,payload_hex,mode,status,time,error) VALUES(?,?,?,?,?,?,?,?)',
          (identity,row['direction'],row['text'],row['payload_hex'],row['mode'],row['status'],row['updated_at'],row['error']))
        key='received' if row['direction']=='RX' else row['status']
        self.db.execute('INSERT INTO totals VALUES(?,1) ON CONFLICT(name) DO UPDATE SET value=value+1',(key,))
        self.db.execute('DELETE FROM events WHERE seq < (SELECT coalesce(max(seq),0)-9999 FROM events)')
        self.db.execute("DELETE FROM messages WHERE status IN ('sent','failed','received') AND id NOT IN (SELECT message_id FROM events)")

    def snapshot(self,after=0):
        with self.lock:
            totals=dict(self.db.execute('SELECT name,value FROM totals').fetchall())
            events=[dict(r) for r in self.db.execute('SELECT * FROM events WHERE seq>? ORDER BY seq LIMIT 200',(after,))]
            recent=[dict(r) for r in self.db.execute('SELECT * FROM messages ORDER BY updated_at DESC LIMIT 20')]
            pending=self.db.execute("SELECT count(*) FROM messages WHERE status IN ('queued','transmitting')").fetchone()[0]
            oldest=self.db.execute('SELECT min(seq) FROM events').fetchone()[0]
            last_rx=self.db.execute("SELECT max(updated_at) FROM messages WHERE direction='RX'").fetchone()[0]
            last_tx=self.db.execute("SELECT max(updated_at) FROM messages WHERE direction='TX' AND status='sent'").fetchone()[0]
            return {'last_rx_at':last_rx,'last_tx_at':last_tx,'totals':totals,'events':events,'recent_messages':recent,'queue_depth':pending,'oldest_seq':oldest,
                    'history_gap':bool(after and oldest and after<oldest-1)}

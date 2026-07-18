import sqlite3
import os
import sys

DB = os.path.join(os.path.dirname(__file__), 'attention.db')
if not os.path.exists(DB):
    # fallback to instance folder (some deployments use an instance path)
    DB = os.path.join(os.path.dirname(__file__), 'instance', 'attention.db')
    if not os.path.exists(DB):
        print('DB_NOT_FOUND', DB)
        sys.exit(0)

con = sqlite3.connect(DB)
cur = con.cursor()
rows = list(cur.execute("SELECT id,teacher_id,video_name,status,uploaded_at FROM session ORDER BY id DESC LIMIT 10"))
print('SESSIONS_FOUND', len(rows))
for r in rows:
    print(r)

if rows:
    sid = rows[0][0]
    print('LATEST_SESSION_ID', sid)
    fc = cur.execute('SELECT COUNT(*) FROM frame_data WHERE session_id=?', (sid,)).fetchone()[0]
    rc = cur.execute('SELECT COUNT(*) FROM result WHERE session_id=?', (sid,)).fetchone()[0]
    print('FRAME_COUNT', fc)
    print('RESULT_COUNT', rc)

con.close()

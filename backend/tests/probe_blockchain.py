import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pilot.integrity.anchor import get_anchor
from pilot.db import init_db
from pilot.db import records, read_only
from pilot.integrity.registry import verify_record,stats
from sqlalchemy import select
import json
init_db()
print(json.dumps(get_anchor().status()))
with read_only() as conn:
    print(json.dumps({'integrity':stats(conn)},default=str))
    for row in conn.execute(select(records.c.id,records.c.record_type).where(records.c.verification_status=='TAMPERED')).all():
        result=verify_record(conn,row.id,get_anchor())
        print(json.dumps({'id':row.id,'type':row.record_type,'status':result.get('status'),'checks':result.get('checks'),'reason':result.get('reason')}))

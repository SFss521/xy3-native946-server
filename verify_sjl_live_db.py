# -*- coding: utf-8 -*-
"""在真实账号库副本上验证三界令七档 DB 迁移与落库（不碰线上库）。"""
import ast
import shutil
import sqlite3
import tempfile
from pathlib import Path

ROOT = Path(__file__).parent
src_db = ROOT / 'client-946-accounts.sqlite3'
tmp = Path(tempfile.mkdtemp()) / 'test.sqlite3'
shutil.copy(src_db, tmp)
db = sqlite3.connect(tmp)
db.row_factory = sqlite3.Row

src = (ROOT / 'native946_npc_quests.py').read_text('utf8')
tree = ast.parse(src)
fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'schema')
ns = {'TASK_LIMIT': 10}
exec(compile(ast.Module(body=[fn], type_ignores=[]), 'schema', 'exec'), ns)
ns['schema'](db)

sql = db.execute("SELECT sql FROM sqlite_master WHERE name='native_sanjie_branch_progress'").fetchone()[0]
migrated = 'BETWEEN 0 AND 6' in sql and 'BETWEEN 0 AND 4' not in sql
print('迁移后约束 0-6:', migrated)

cid = db.execute('SELECT id FROM characters LIMIT 1').fetchone()
print('测试角色:', cid[0] if cid else 'none')
assert cid, '账号库无角色'
cid = cid[0]
for branch in range(7):
    db.execute('INSERT OR REPLACE INTO native_sanjie_branch_progress'
               '(character_id,branch,day,accepted,completed,next_ring) VALUES(?,?,?,?,?,?)',
               (cid, branch, '2026-11-28', 1, 0, 1))
rows = [r[0] for r in db.execute('SELECT branch FROM native_sanjie_branch_progress '
                                 'WHERE character_id=? ORDER BY branch', (cid,)).fetchall()]
print('七档落库:', rows)
print('结果:', 'PASS' if migrated and rows == list(range(7)) else 'FAIL')
db.close()
shutil.rmtree(tmp.parent, ignore_errors=True)

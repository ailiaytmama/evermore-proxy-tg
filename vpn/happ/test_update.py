"""Offline recovery tests. Pass a clean checkout of 891615e/vpn as the only argument."""
import tempfile, sqlite3, sys
from pathlib import Path
from unittest.mock import patch
import audit_update as a

src=Path(__file__).resolve().parents[1]
def simulate(case):
    with tempfile.TemporaryDirectory() as temp:
        t=Path(temp)
        a.B=t/'etc'
        a.F=t/'fleet'
        a.BACKUP=t/'copy'
        a.F.mkdir()
        a.B.mkdir()
        (a.F/'role').write_text('main')
        for f in ('devices.enabled','happ.enabled'): (a.B/f).touch()
        (a.B/'ip').write_text('192.0.2.1')
        with sqlite3.connect(a.B/'bot.db') as db:
            db.execute('create table users (id INTEGER)')
            db.execute('insert into users values (1)')
        paths=[t/'bot.py',t/'server.py',a.F/'server.py',t/'evermore-nodes']
        a.FILES=dict(zip(paths,['bot/bot.py','happ/server.py','happ/server.py','happ/fleet.py']))
        for p,n in a.FILES.items(): p.write_bytes((base/n).read_bytes())
        def run(*cmd,**kwargs):
            if cmd[0]=='curl':
                if cmd[-1].endswith('health'): return 'ok'
                return (src/cmd[-1].split('/vpn/')[1]).read_text().strip()
            if cmd[0]=='docker': return 'true'
            assert cmd[0]=='systemctl'
            if cmd[1]=='restart' and a.digest(paths[0].read_bytes())==a.NEW['bot/bot.py']:
                if case=='failure': raise RuntimeError('simulated restart failure')
                with sqlite3.connect(a.B/'bot.db') as db:
                    db.execute('create table receipt_queue(pid,due,retries)')
                    db.execute('insert into users values (2)')
        with patch.object(a,'run',run),patch.object(a.time,'sleep',lambda n:None):
            if case=='mismatch': paths[1].write_text('# custom')
            try: a.apply('f'*40)
            except RuntimeError as err:
                if case=='mismatch':
                    assert 'Другая версия' in str(err) and not a.BACKUP.exists()
                    assert paths[1].read_text()=='# custom'
                    return
                assert case=='failure' and 'simulated' in str(err)
            else:
                assert case=='success'
                assert all(a.digest(p.read_bytes())==a.NEW[n] for p,n in a.FILES.items())
                a.apply('f'*40)
                a.apply('rollback')
                with sqlite3.connect(a.B/'bot.db') as db:
                    assert db.execute('select count(*) from users').fetchone()==(2,)
            with sqlite3.connect(a.BACKUP/'bot.db') as db:
                assert db.execute('select count(*) from users').fetchone()==(1,)
            assert all(a.digest(p.read_bytes())==a.OLD[n] for p,n in a.FILES.items())
if __name__=='__main__':
    base=Path(sys.argv[1])
    for case in ['success','failure','mismatch']:
        simulate(case)
        print('PASS',case)

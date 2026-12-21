#!/usr/bin/python3 -I
"""Evermore main only. Run as root under systemd-run. No configuration edits."""
import fcntl, hashlib, os, re, shutil, sqlite3, subprocess, sys, tempfile, time
from pathlib import Path

F=Path('/var/lib/evermore-fleet')
B=Path('/etc/evermore')
BACKUP=Path('/root/evermore-audit-r1')
LOCK=Path('/run/evermore-happ-install.lock')
FILES={
    Path('/opt/evermore-bot/bot.py'):'bot/bot.py',
    Path('/opt/evermore-happ/server.py'):'happ/server.py',
    F/'server.py':'happ/server.py',
    Path('/usr/local/sbin/evermore-nodes'):'happ/fleet.py',
}
OLD={
    'bot/bot.py':'5c5866810572bb0ec635da36f3cf5f9ad5762ce4f829b870e303e57f3f5171a7',
    'happ/server.py':'b879be05501c45f9084774644cd07bdf0a33b17b4673a5c20159ef95fade8585',
    'happ/fleet.py':'c453148881482d1b61b7ac30bca902f6b7607a98b69dd065415af7c090aed2fc',
}
NEW={
    'bot/bot.py':'a213bf942bee98e4c1ecb619e6f10790e88da1f59cf2f1eb16acf64b86a50d0d',
    'happ/server.py':'ffab23049166c73a84fda947929d1db97a36e23f0caaac433081b1e104e94397',
    'happ/fleet.py':'98e4b83038b92d74b2bc5117f98ebd786a859c967c0cec718ce4010b9cb7428e',
}
SERVICES=['evermore-bot','evermore-happ','evermore-happ-plain']
def require(ok,reason):
    if not ok: raise RuntimeError(reason)

def run(*cmd,timeout=45):
    return subprocess.run(cmd,check=True,timeout=timeout,stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,text=True).stdout.strip()

def digest(data):
    return hashlib.sha256(data).hexdigest()

def verified(data,name,expected):
    require(digest(data)==expected[name], 'Другая версия '+name+' '+digest(data)[:16])
    compile(data,name,'exec')
    return data

def download(rev):
    require(re.fullmatch('[a-f0-9]{40}',rev),'Нужен SHA ревизии')
    files={}
    for name in NEW:
        url='https://raw.githubusercontent.com/ailiaytmama/evermore-proxy-tg/'+rev+'/vpn/'+name
        content=run('curl','-q','-fsSL','--proto','=https','--retry','2','--max-time','20',url,timeout=70)
        files[name]=verified((content+'\n').encode(),name,NEW)
    return files

def atomic(path,data):
    st=path.stat()
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as out:
        tmp=Path(out.name)
        try:
            out.write(data)
            out.flush()
            os.fchown(out.fileno(),st.st_uid,st.st_gid)
            os.fchmod(out.fileno(),st.st_mode & 0o777)
            os.fsync(out.fileno())
            os.replace(tmp,path)
        finally:
            tmp.unlink(missing_ok=True)

def backup(old):
    with tempfile.TemporaryDirectory(dir=BACKUP.parent) as tmp:
        d=Path(tmp)
        for name,data in old.items():
            dest=d/name
            dest.parent.mkdir(exist_ok=True)
            dest.write_bytes(data)
        shutil.copyfile(__file__,d/'rollback.py')
        with sqlite3.connect((B/'bot.db').as_uri()+'?mode=ro',uri=True,timeout=3) as db, sqlite3.connect(d/'bot.db') as copy:
            db.backup(copy)
            require(copy.execute('PRAGMA quick_check').fetchone()==('ok',),'Повреждена копия БД')
        copy.close()
        db.close()
        require(not BACKUP.exists(),'Уже есть резервная копия')
        d.rename(BACKUP)
    print('Копия кода и базы:',BACKUP,flush=True)

def write(files):
    with (F/'lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        for p,n in FILES.items():
            if p.read_bytes()!=files[n]: atomic(p,files[n])

def health():
    ip=(B/'ip').read_text().strip()
    require(re.fullmatch(r'[0-9]{1,3}(?:\.[0-9]{1,3}){3}',ip),'Ожидался IPv4')
    for args in [('http://127.0.0.1:8880/health',),
                 ('--connect-to',ip+':9443:127.0.0.1:9443','https://'+ip+':9443/health')]:
        require(run('curl','-q','--noproxy','*','-fsS','--max-time','4','--retry','5',
                    '--retry-delay','1','--retry-connrefused',*args)=='ok','Проверка HAPP не прошла')
    for service in SERVICES+['evermore-fleet.timer','evermore-happ-export.timer']:
        run('systemctl','is-active','--quiet',service)
    require(run('docker','inspect','--format','{{.State.Running}}','evermore-xray')=='true','Xray не запущен')

def restart():
    run('systemctl','restart',*SERVICES,timeout=120)
    run('systemctl','start','evermore-happ-export.service')
    time.sleep(4)
    health()
    db=sqlite3.connect((B/'bot.db').as_uri()+'?mode=ro',uri=True)
    try:
        if digest(next(iter(FILES)).read_bytes())==NEW['bot/bot.py']:
            db.execute('SELECT pid,due,retries FROM receipt_queue LIMIT 1')
    finally:
        db.close()

def apply(rev):
    rollback=rev=='rollback'
    require((F/'role').read_text().strip()=='main' and (B/'devices.enabled').exists()
            and (B/'happ.enabled').exists() and (B/'bot.db').is_file(), 'Нужен основной сервер')
    require(all(p.is_file() and not p.is_symlink() for p in FILES),'Проверьте файлы служб')
    current={p:p.read_bytes() for p in FILES}
    expected=OLD if rollback else NEW
    if all(digest(current[p])==expected[n] for p,n in FILES.items()):
        health()
        print('Уже установлена запрошенная версия')
        return
    if rollback:
        require(BACKUP.is_dir() and not BACKUP.is_symlink(),'Нет копии')
        for p,n in FILES.items():
            require(digest(current[p]) in (NEW[n],OLD[n]),'Более новая версия, отмена')
        old={n:verified((BACKUP/n).read_bytes(),n,OLD) for n in OLD}
        write(old)
        restart()
        print('ROLLBACK OK')
        return
    old={n:verified(current[p],n,OLD) for p,n in FILES.items()}
    require(not BACKUP.exists(),'Копия уже существует, установка остановлена')
    health()
    new=download(rev)
    require(shutil.disk_usage(BACKUP.parent).free > (B/'bot.db').stat().st_size*2+32*1024**2,'Недостаточно места')
    backup(old)
    require(all(p.read_bytes()==current[p] for p in FILES),'Файлы изменились во время проверки')
    try:
        write(new)
        restart()
    except BaseException:
        print('Не прошла проверка, возвращаю прежний код',flush=True)
        write(old)
        restart()
        print('ROLLBACK OK',flush=True)
        raise
    print('EVERMORE UPDATE OK',flush=True)

if __name__=='__main__':
    os.umask(0o077)
    try:
        require(os.geteuid()==0 and len(sys.argv)==2,'Нужен root и версия')
        with LOCK.open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            apply(sys.argv[1])
    except subprocess.SubprocessError as e:
        print('STOP',type(e).__name__,getattr(e,'cmd',['?'])[:3])
        sys.exit(1)
    except Exception as e:
        print('STOP',type(e).__name__,str(e)[:160])
        sys.exit(1)

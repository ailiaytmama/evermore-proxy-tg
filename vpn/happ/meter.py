"""Non-resetting Xray counters per VMess identity. Called by the root exporter."""
import contextlib
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys

DB = Path('/var/lib/evermore-happ/usage.sqlite')
NAME = 'evermore-xray'
API = '127.0.0.1:10085'


def label(key):
    return hashlib.sha256(key.encode()).hexdigest()


def configure(config):
    if config.get('api', {}).get('listen', API) != API:
        raise ValueError('Existing Xray API uses another address')
    found = False
    for inbound in config['inbounds']:
        if inbound['protocol'] != 'vmess':
            continue
        found = True
        for client in inbound['settings']['clients']:
            client['email'] = label(client['id'])+'@evermore.invalid'
    if not found:
        raise ValueError('VMess missing')
    config['stats'] = {}
    config['api'] = {'tag':'evermore-stats','listen':API,'services':['StatsService']}
    level = config.setdefault('policy',{}).setdefault('levels',{}).setdefault('0',{})
    level.update(statsUserUplink=True, statsUserDownlink=True)
    return config


def docker(*args):
    return subprocess.check_output(['docker',*args],timeout=5,stderr=subprocess.DEVNULL,text=True).strip()


def sample():
    info = docker('inspect','--format','{{.State.StartedAt}} {{.Path}}',NAME)
    epoch, binary = info.split()
    data = json.loads(docker('exec', NAME, binary, 'api','statsquery','--server='+API))
    if docker('inspect','--format','{{.State.StartedAt}}',NAME) != epoch:
        raise RuntimeError('Xray restarted during query')
    return epoch, data


def update(db, epoch, data):
    for item in data.get('stat') or []:
        m = re.fullmatch(r'user>>>([0-9a-f]{64})@evermore\.invalid>>>traffic>>>(uplink|downlink)',item['name'])
        if not m:
            continue
        current = int(item.get('value',0))
        if current < 0:
            continue
        db.execute("""INSERT INTO usage VALUES(?,?,?,?,?)
          ON CONFLICT(identity,direction) DO UPDATE SET
          total=usage.total+excluded.counter-CASE WHEN usage.epoch=excluded.epoch
             AND usage.counter<=excluded.counter THEN usage.counter ELSE 0 END,
          epoch=excluded.epoch, counter=excluded.counter""",
          (*m.groups(),epoch,current,current))


def collect(path=DB, source=sample, strict=False):
    totals = {}
    with contextlib.closing(sqlite3.connect(path,timeout=10)) as db, db:
        db.execute('CREATE TABLE IF NOT EXISTS usage(identity TEXT,direction TEXT,epoch TEXT,counter INTEGER,total INTEGER,PRIMARY KEY(identity,direction))')
        db.execute('BEGIN IMMEDIATE')
        try:
            update(db,*source())
        except (ValueError, KeyError, RuntimeError, subprocess.SubprocessError, OSError):
            if strict:
                raise
            print('HAPP: Xray statistics unavailable, using last totals',file=sys.stderr)
        for key,direction,total in db.execute('SELECT identity,direction,total FROM usage'):
            totals.setdefault(key,[0,0])[int(direction=='downlink')] = total
    return totals


if __name__ == '__main__':
    os.umask(0o077)
    if sys.argv[1] == 'configure':
        path=Path(sys.argv[2])
        result=configure(json.loads(path.read_text()))
        path.write_text(json.dumps(result))
    elif sys.argv[1] == 'check':
        collect(strict=True)
    elif sys.argv[1] == 'collect':
        collect()

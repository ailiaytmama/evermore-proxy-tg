"""Loopback only. No account access, firewall, Docker or CA calls."""
import base64,contextlib,hashlib,http.client,io,json,os,ssl,subprocess,tempfile,threading,time
from pathlib import Path
from unittest.mock import patch
import server, de_pilot as de

with tempfile.TemporaryDirectory() as tmp:
    d=Path(tmp)
    cert,key=d/'cert',d/'key'
    subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1',
        '-subj','/CN=localhost','-addext','subjectAltName=IP:127.0.0.1','-out',cert,'-keyout',key],
        check=True,stderr=subprocess.DEVNULL)
    ctx=ssl.create_default_context(cafile=str(cert))
    server.DATA=d/'profiles.json'
    server.CHECK=d/'check'
    server.CHECK.touch()
    token='c'*64
    hw='test-android-012345'
    fp=hashlib.sha256((token+':'+hw).encode()).hexdigest()
    feed=base64.b64encode(b'\n'.join(b'vmess://'+base64.b64encode(json.dumps({'ps':site}).encode())
                                  for site in ('SE','DE','NL')))
    expiry=4102444800
    server.DATA.write_text(json.dumps({token:[expiry,{fp:[expiry,feed.decode()]},11,42]}))
    addr=('127.0.0.1',0)
    origin=server.serve(cert,key,addr)
    relay=de.Relay(addr,origin.server_address,cert,key,ctx)
    for service in (origin,relay): threading.Thread(target=service.serve_forever,daemon=True).start()
    def fetch(path,method='GET',device=True):
        headers={'User-Agent':'Happ Android','X-Device-OS':'Android','X-Device-Model':'Test'}
        if device: headers['X-HWID']=hw
        with contextlib.closing(http.client.HTTPSConnection(*relay.server_address,context=ctx,timeout=5)) as c:
            c.request(method,path,headers=headers)
            r=c.getresponse()
            return r.status,r.read(),r.headers
    url='/sub/'+token
    output=io.StringIO()
    try:
        with contextlib.redirect_stdout(output),contextlib.redirect_stderr(output):
            assert fetch('/health')[:2]==(200,b'ok')
            for path in (url,url+'/',url+'?test=1'):
                code,data,h=fetch(path)
                assert code==200 and data==feed
                assert h['Profile-Title']=='Evermore VPN' and h['Profile-Update-Interval']=='1'
                assert h['Subscription-Userinfo']=='upload=11; download=42; total=0; expire=4102444800'
                assert h['Cache-Control']=='private, no-store'
                code,data,h=fetch(path,'HEAD')
                assert (code,data,h['Content-Length'])==(200,b'',str(len(feed)))
            assert fetch(url,device=False)[0]==403
            assert fetch('/sub/'+'0'*64)[0]==404
            assert fetch('/private')[0]==404 and fetch(url,'POST')[0]==501
            os.utime(server.DATA,(1,1))
            assert fetch('/health')[0]==503
            relay.trust=ssl.create_default_context()
            assert fetch('/health')[0]==502
    finally:
        for service in (relay,origin): service.shutdown(); service.server_close()
    assert token not in output.getvalue() and hw not in output.getvalue()
    print('PASS HTTPS relay, GET/HEAD, all three profiles, title, usage, 2100, HWID, 403/404/503, untrusted TLS, privacy')
    de.D=d
    (d/'ip').write_text('192.0.2.1')
    # No real commands: model an ACME failure after rules are installed.
    installed=set()
    def fake(*args,**kw):
        if args[0]=='iptables':
            t=args[4]
            if args[5]=='-I': installed.add(t)
            if args[5]=='-D': installed.remove(t)
        if args[0]=='curl': return 'check'
        if 'certonly' in args: raise RuntimeError('mock issuance failure')
        if args[:3]==('docker','image','ls'): return 'local'
        return ''
    def exists(cmd,**kw):
        return subprocess.CompletedProcess(cmd,0 if cmd[4] in installed else 1)
    with patch.object(de,'ip',lambda s:s),patch.object(de,'run',fake),patch.object(de.subprocess,'run',exists),patch.object(de.socket,'socket'):
        try: de.issue('192.0.2.1')
        except RuntimeError as err: assert str(err)=='mock issuance failure'
        else: raise AssertionError
    assert not installed
    print('PASS simulated ACME failure removes both temporary rules')

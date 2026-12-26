"""Loopback-only checks for the route sampler in speed.sh. No Docker or network access required."""
import contextlib
import io
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).with_name('speed.sh').read_text()

class RouteSampler(unittest.TestCase):
    def setUp(self):
        self.api = {}
        code = SCRIPT.split("<<'PY'\n", 1)[1].split('try:sys.exit(watch())', 1)[0]
        exec(compile(code, "speed.sh", "exec"), self.api)

    def test_partial_download_is_not_a_speed(self):
        for status,expected in [('404 60000000 8000000','нет полного ответа'),
                                ('200 400 99000000','нет полного ответа'),
                                ('200 60000000 50000000','400.0 Мбит/с')]:
            code=SCRIPT.rsplit('\nmain "$@"',1)[0]+'\ncurl() { echo "'+status+'"; }\nchannel'
            self.assertEqual(subprocess.check_output(['bash','-c',code],text=True).strip(),expected)

    def test_separate_by_port_and_hide_peers(self):
        def row(port,key,rx,tx,ret):
            return f"0 0 [::ffff:192.0.2.1]:{port} 192.0.2.2:4567 ino:125 sk:{key} bbr rtt:88.6/45 bytes_sent:{tx} bytes_received:{rx} bytes_retrans:{ret}"
        responses = iter([row(8080,"a1",50,200,100),row(8080,"a1",100,500200,100)+"\n"+row(18443,"a2",40,250000,5000)])
        self.api.update(run=lambda *a:next(responses),pid=lambda name:os.getpid())
        out=io.StringIO()
        with patch.object(time,'monotonic',side_effect=[0,0.2,1.1]), patch.object(time,'sleep'), patch.object(sys,'argv',['test','1']),contextlib.redirect_stdout(out):
            self.assertEqual(self.api['watch'](),0)
        self.assertIn("50/500000",out.getvalue())
        self.assertIn("40/250000",out.getvalue())
        self.assertIn("2.00%",out.getvalue())
        self.assertIn("0.00%",out.getvalue())
        self.assertNotIn("192.0.2.",out.getvalue())

    @unittest.skipUnless(os.environ.get("CHECK_LINUX_SS")=="1","needs Linux TCP_INFO via netlink")
    def test_linux_socket(self):
        self.api['run']=lambda *args:subprocess.check_output(args[4:],text=True)
        for port in (8080,18443):
            with socket.socket() as listener:
                listener.bind(('127.0.0.1',port));listener.listen()
                with socket.create_connection(listener.getsockname(),timeout=3) as client:
                    with listener.accept()[0] as remote:
                        client.sendall(b'x'*69);remote.recv(69,socket.MSG_WAITALL)
                        remote.sendall(b'y'*82);client.recv(82,socket.MSG_WAITALL)
                        rows=self.api['sockets'](os.getpid())
                        self.assertTrue(any(k[0]==port and v[0][:2]==(69,82) for k,v in rows.items()))

if __name__=="__main__":unittest.main()

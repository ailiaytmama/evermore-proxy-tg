"""Plain HTTP copy of the HAPP feed on port 8880.

Some Russian networks drop TLS handshakes to the server IP (no SNI), while plain
HTTP to the same IP passes. The handler, devices and limits are the same as on
:9443: this file only loads server.py and serves it without TLS. server.py is
not modified, so the regional tooling keeps working.
"""
import importlib.util
import sys
from http.server import ThreadingHTTPServer
from pathlib import Path
from threading import BoundedSemaphore

PORT = 8880


def load(path):
    spec = importlib.util.spec_from_file_location('evermore_happ', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Plain(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 128
    slots = BoundedSemaphore(32)

    def process_request(self, request, address):
        if not self.slots.acquire(False):
            request.close()
            return
        request.settimeout(8)
        super().process_request(request, address)

    def process_request_thread(self, request, address):
        try:
            self.finish_request(request, address)
        except OSError:
            pass
        finally:
            self.shutdown_request(request)
            self.slots.release()


def serve(app, addr=('0.0.0.0', PORT)):
    return Plain(addr, app.Handler)


if __name__ == '__main__':
    app = load(sys.argv[1] if len(sys.argv) > 1 else '/opt/evermore-happ/server.py')
    serve(app).serve_forever()

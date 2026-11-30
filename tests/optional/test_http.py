"""Optional local socket transport check, separate from offline numerical/API tests."""
import json
from pathlib import Path
import sys
import unittest
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
class HTTPTests(unittest.TestCase):
    def test_stdlib_http_frontend_and_api(self):
        from http.server import ThreadingHTTPServer
        from threading import Thread
        from urllib.request import urlopen
        from viewer.backend.main import Handler
        from viewer.backend.data_access import CATALOG, directory
        if not CATALOG:self.skipTest("Place authorized example data before running transport checks")
        dataset=next(iter(CATALOG))
        import h5py
        with h5py.File(directory(dataset)/"timeseries.h5","r") as h:
            g=next(iter(h.values()));pid=str(g["point_id"].asstr()[0]);ndates=len(g["dates"])
        server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        thread=Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            base='http://127.0.0.1:'+str(server.server_port)
            with urlopen(base+'/') as r:self.assertIn(b'4.32',r.read())
            with urlopen(base+'/api/datasets') as r:self.assertEqual(len(json.load(r)),len(CATALOG))
            with urlopen(base+'/api/datasets/'+dataset+'/points/'+pid+'/timeseries') as r:self.assertEqual(len(json.load(r)['observations']['thermal_corrected']['dates']),ndates)
        finally:server.shutdown();server.server_close();thread.join()


if __name__=="__main__":unittest.main()

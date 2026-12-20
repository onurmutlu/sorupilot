import base64
import http.client
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.parse import urlencode
import re

from agent.__main__ import connect
from agent.dashboard import make_server


class DashboardTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.path=Path(self.temp.name)/"db.sqlite"
        db=connect(self.path)
        with db:
            db.execute("""INSERT INTO stores(name,store_url,score,total_questions,unanswered_count,last_scanned_at)
                          VALUES('<script>x</script>','https://www.trendyol.com/magaza/demo',40,10,6,'2025-01-01')""")
        db.close()
        self.password="example-password-1234"
        self.server=make_server(self.path,self.password,0)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True)
        self.thread.start()
        self.auth="Basic "+base64.b64encode(("operator:"+self.password).encode()).decode()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.temp.cleanup()

    def request(self,method,path,auth=True,fields=None,host=None,origin=None):
        con=http.client.HTTPConnection("127.0.0.1",self.server.server_port,timeout=3)
        headers={}
        if auth:headers["Authorization"]=self.auth
        if host:headers["Host"]=host
        if origin:headers["Origin"]=origin
        body=None
        if fields is not None:
            body=urlencode(fields)
            headers["Content-Type"]="application/x-www-form-urlencoded"
        con.request(method,path,body,headers)
        res=con.getresponse()
        result=(res.status,res.read().decode())
        con.close()
        return result

    def test_access_controls_and_escape(self):
        self.assertEqual(self.request("GET","/",auth=False)[0],401)
        self.assertEqual(self.request("GET","/",host="evil.example")[0],403)
        status,html=self.request("GET","/")
        self.assertEqual(status,200)
        self.assertIn("&lt;script&gt;",html)
        self.assertNotIn("<script>x",html)

    def test_csrf_and_workflow(self):
        _,html=self.request("GET","/")
        csrf=re.search(r'name="csrf" value="([^"]+)"',html).group(1)
        self.assertEqual(self.request("POST","/action",fields={"action":"draft","id":1,"csrf":"bad"})[0],400)
        fields={"action":"draft","id":1,"csrf":csrf}
        self.assertEqual(self.request("POST","/action",fields=fields,origin="https://evil.example")[0],400)
        self.assertEqual(self.request("POST","/action",fields=fields)[0],303)
        _,html=self.request("GET","/")
        rev=re.search(r'name="revision" value="([^"]+)"',html).group(1)
        self.assertEqual(self.request("POST","/action",fields={"action":"approve","id":1,"revision":rev,"csrf":csrf})[0],303)
        self.assertIn('"status": "approved"',self.request("GET","/handoff")[1])

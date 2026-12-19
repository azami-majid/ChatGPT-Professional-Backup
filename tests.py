import base64, json, os, shutil, tempfile, unittest, zipfile
from pathlib import Path
from core import Archive,clean,encode,import_export,render,export_zip
from browser import capture,export_pdf,browser_options
PNG=base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVQIHWP4z8DwHwAFgAI/ScLbtAAAAABJRU5ErkJggg==")
def fixture(n=350):
    m={"root":{"parent":None,"children":["m0"],"message":None}}
    for i in range(n):
        node="m"+str(i)
        text=f"Marker{i:04d} سلام متن فارسی و English\n\n"
        if i==1:text+="```bash\nsystemctl status zabbix-server\n```\n\n| A | B |\n|---|---|\n| 1 | 2 |"
        parts=[text]
        if i==2:parts.append({"asset_pointer":"file-service://file-img","name":"pic.png"})
        msg={"id":node,"author":{"role":"user" if i%2==0 else "assistant"},"content":{"parts":parts}}
        if i==3:msg["metadata"]={"attachments":[{"id":"file-doc","name":"doc.txt"}]}
        m[node]={"parent":"root" if i==0 else "m"+str(i-1),"children":["m"+str(i+1)] if i+1<n else [],"message":msg}
    m["alt"]={"parent":"root","children":[],"message":{"id":"alt","author":{"role":"assistant"},"content":{"parts":["ALT BRANCH"]}}}
    m["root"]["children"].append("alt")
    return {"id":"test-id","title":"گفتگوی تست","mapping":m,"current_node":"m"+str(n-1)}
class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);self.a=Archive(self.root/"archive")
    def tearDown(self):self.tmp.cleanup()
    def load(self,n=350):
        f=self.root/"export.zip"
        with zipfile.ZipFile(f,"w") as z:
            z.writestr("conversations.json",encode([fixture(n)]));z.writestr("file-img-pic.png",PNG);z.writestr("file-doc-doc.txt",b"attachment-test")
        c,e=import_export(f,self.a);self.assertEqual(c["failed"],0,e)
        return next(self.a.records()),f
    def test_browser_selection_no_brand_fallback(self):
        from unittest.mock import patch
        from browser import browser_options,start_context
        with patch("browser.os.name","nt"),patch("browser.os.environ",{}):
            self.assertEqual(browser_options("Google Chrome"),[{"channel":"chrome"}])
            self.assertEqual(browser_options("Microsoft Edge"),[{"channel":"msedge"}])
            self.assertEqual([x["channel"] for x in browser_options()],["chrome","msedge"])
            class Broken:
                def launch_persistent_context(self,*a,**kw):
                    self.called=kw["channel"];raise RuntimeError("not installed")
            class Mock:chromium=Broken()
            m=Mock()
            with self.assertRaises(RuntimeError):start_context(m,self.root/"profile","Google Chrome")
            self.assertEqual(m.chromium.called,"chrome")
    def test_import_incremental_and_branches(self):
        r,f=self.load();self.assertEqual(len(r["messages"]),350);self.assertEqual(r["expected_count"],350)
        self.assertIn("alt",r["raw"]["mapping"]);self.assertEqual(self.a.validate(r),[])
        self.assertEqual(import_export(f,self.a)[0]["unchanged"],1)
        self.assertEqual(len(list((self.a.root/"assets").glob("*"))),2)
        r["title"]="changed";self.a.save(r);self.assertEqual(len(list((self.a.root/"versions").rglob("*.json"))),1)
    def test_html_zip_and_integrity(self):
        r,_=self.load();p=render(r,self.a,self.root/"view.html");s=p.read_text(encoding="utf-8")
        self.assertEqual(s.count('<section class="message '),350)
        self.assertIn("Marker0349",s);self.assertIn("سلام متن فارسی",s);self.assertIn("<pre><code",s);self.assertIn("<table>",s);self.assertIn("data:image/png;base64,",s)
        z=export_zip(r,self.a,self.root/"backup.zip")
        with zipfile.ZipFile(z) as f:
            self.assertIsNone(f.testzip());self.assertEqual(len(json.loads(f.read("conversation.json"))["messages"]),350)
            self.assertTrue(any(x.endswith("doc.txt") for x in f.namelist()))
        p=self.a.root/"assets"/r["messages"][2]["assets"][0]["sha256"];p.write_bytes(b"tamper");self.assertTrue(self.a.validate(r))
    def test_html_sanitization(self):
        s=clean('<script>alert(1)</script><img src="https://evil.test" onerror="x"><a href="javascript:alert(2)">click</a><p onclick="x">OK</p>')
        self.assertNotIn("alert",s);self.assertNotIn("onclick",s);self.assertNotIn("https://evil",s);self.assertIn("<p>OK</p>",s)
    def test_broken_branch(self):
        c=fixture(4);c["mapping"]["m0"]["parent"]="missing"
        from core import convert_export
        r=convert_export(c,self.a,[],lambda n:b"");self.assertEqual(r["status"],"unverified");self.assertTrue(r["warnings"])
    def test_pdf_long(self):
        r,_=self.load()
        try:p=export_pdf(r,self.a,self.root/"long.pdf")
        except RuntimeError as e:
            if "No compatible browser" in str(e) and os.getenv("REQUIRE_BROWSER_TESTS")!="1":self.skipTest("Browser executable unavailable in test host")
            raise
        self.assertTrue(p.read_bytes().startswith(b"%PDF"))
        if shutil.which("pdftotext"):
            import subprocess
            txt=subprocess.check_output(["pdftotext","-enc","UTF-8",str(p),"-"]).decode()
            self.assertIn("Marker0000",txt);self.assertIn("Marker0349",txt)
            # All the distinct text markers must survive pagination.
            self.assertTrue(all(f"Marker{i:04d}" in txt for i in range(350)))
            print("PDF includes all 350 unique message markers.")
        else:
            try:from pypdf import PdfReader
            except ImportError:return
            txt="\n".join(page.extract_text() or "" for page in PdfReader(p).pages)
            self.assertTrue(all(f"Marker{i:04d}" in txt for i in range(350)))
            print("PDF includes all 350 unique message markers.")
    def test_live_dom_fixture(self):
        from playwright.sync_api import sync_playwright
        from browser import start_headless
        with sync_playwright() as p:
            try:b=start_headless(p)
            except RuntimeError:
                if os.getenv("REQUIRE_BROWSER_TESTS")!="1":self.skipTest("Browser executable unavailable in test host")
                raise
            try:
                page=b.new_page(viewport={"width":900,"height":600})
                # Simulated virtualized conversation: only 20 rows at a time exist in DOM.
                page.set_content("""<title>DOM fixture</title><div id="scroll" style="height:500px;overflow:auto"><div id="pad" style="height:24000px;position:relative"></div></div><script>
                const scroll=document.getElementById('scroll'), pad=document.getElementById('pad');
                function show(){let first=Math.max(0,Math.floor(scroll.scrollTop/120)-3);pad.innerHTML='';for(let i=first;i<Math.min(200,first+20);i++){let el=document.createElement('article');el.style='position:absolute;top:'+(i*120)+'px;height:120px';el.innerHTML='<div data-message-author-role="'+(i%2?'assistant':'user')+'" data-message-id="msg'+i+'"><p>Virtual '+i+'</p></div>';pad.append(el)}}scroll.onscroll=show;show();</script>""")
                r=capture(page,self.a,max_steps=150,delay=50)
                self.assertEqual(len(r["messages"]),200);self.assertEqual(r["messages"][0]["id"],"msg0");self.assertEqual(r["messages"][-1]["id"],"msg199");self.assertEqual(r["status"],"unverified-browser")
                print("Virtualized DOM: 200/200 messages recovered.")
            finally:b.close()
if __name__=="__main__":unittest.main()

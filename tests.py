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
            self.assertEqual([x["channel"] for x in browser_options()],["msedge","chrome"])
            class Broken:
                def launch_persistent_context(self,*a,**kw):
                    self.called=kw["channel"];self.kw=kw;raise RuntimeError("not installed")
            class Mock:chromium=Broken()
            m=Mock()
            with self.assertRaises(RuntimeError):start_context(m,self.root/"profile","Google Chrome")
            self.assertEqual(m.chromium.called,"chrome")
            self.assertTrue(m.chromium.kw["chromium_sandbox"])
            self.assertNotIn("--no-sandbox",m.chromium.kw.get("args",[]))
    def test_primary_browser_uses_windows_shell(self):
        from unittest.mock import patch
        from app import open_system_browser
        with patch("app.os.name","nt"),patch("app.os.startfile",create=True) as shell,patch("app.webbrowser.open") as browser:
            open_system_browser("https://chatgpt.com/")
            shell.assert_called_once_with("https://chatgpt.com/")
            browser.assert_not_called()
        print("Primary browser: Windows shell only, no profile or automation flags.")
    def test_manual_import_integrity(self):
        from core import digest
        hash_value=digest(PNG)
        a={"hash":hash_value,"mime":"image/png","size":len(PNG),"data":base64.b64encode(PNG).decode()}
        data={"format":"cgpb-browser-capture-v1","id":"manual-fixture","title":"گفتگوی آزمایشی","observed_count":1,"passes_agree":True,"scroll_complete":True,"warnings":[],"assets":{hash_value:a},"messages":[{"id":"m1","role":"assistant","text":"سلام","html":'<p>سلام</p><img src="image-0" alt="fixture"><script>alert(1)</script>',"assets":[{"hash":hash_value,"mime":"image/png","size":len(PNG),"name":"fixture.png","source":"image-0"}]}]}
        f=self.root/"manual.json";f.write_bytes(encode(data))
        result,_=import_export(f,self.a);self.assertEqual(result["saved"],1)
        record=next(self.a.records());self.assertEqual(record["status"],"unverified-browser")
        self.assertEqual(self.a.asset_bytes(record["messages"][0]["assets"][0]),PNG)
        content=render(record,self.a,self.root/"view.html").read_text(encoding="utf-8")
        self.assertIn("data:image/png;base64,",content);self.assertNotIn("alert(1)",content)
        data["observed_count"]=2;f.write_bytes(encode(data))
        with self.assertRaises(ValueError):import_export(f,self.a)
        data["observed_count"]=1;a["data"]=base64.b64encode(b"tamper").decode();f.write_bytes(encode(data))
        with self.assertRaises(ValueError):import_export(f,self.a)
    def test_default_profile_bookmark_download(self):
        from playwright.sync_api import sync_playwright
        from manual import bookmarklet,write_bookmark_guide
        from browser import start_headless
        with sync_playwright() as p:
            try:b=start_headless(p,"Google Chrome" if os.name=="nt" else "Auto")
            except RuntimeError:
                if os.getenv("REQUIRE_BROWSER_TESTS")!="1":self.skipTest("Browser executable unavailable in test host")
                raise
            try:
                page=b.new_page(viewport={"width":900,"height":600},accept_downloads=True)
                payload=base64.b64encode(PNG).decode()
                # Reconstruct the reported transcript hierarchy: each virtual
                # turn contains multiple separate prompt/assistant search units.
                html="""<title>Manual fixture</title><main><div data-app-action-timeline-scroll data-thread-reading id="scroll" style="height:500px;overflow:auto"><div data-virtualized-turns-below><div id="pad" style="height:24000px;position:relative"></div></div></div></main><script>
                const scroll=document.getElementById('scroll'), pad=document.getElementById('pad');
                function show(){
                  let first=Math.max(0,Math.floor(scroll.scrollTop/1200)-1);pad.innerHTML='';
                  for(let g=first;g<Math.min(20,first+3);g++){
                    let el=document.createElement('div');el.setAttribute('data-virtualized-turn','');el.style='position:absolute;top:'+(g*1200)+'px;height:1200px;width:100%';
                    const parent=document.createElement('div');parent.setAttribute('data-turn-key','turn'+g);el.append(parent);
                    const transcript=document.createElement('div');transcript.setAttribute('data-turn-transcript','');parent.append(transcript);
                    for(let i=g*10;i<g*10+10;i++){
                      const entry=document.createElement('div');entry.setAttribute('data-open','true');entry.style='height:120px';
                      const assets=i===0?'<button><img alt="fixture.png" src="data:image/png;base64,PNG_DATA"></button><a download="fixture.txt" href="/files/fixture.txt">Attachment</a>':'';
                      const text=i===2||i===4?'Repeated question':'Manual '+i;
                      entry.innerHTML=i%2===0?
                       '<div data-transcript-key="tr'+i+'"><div><h4>Question heading</h4><div data-accepted-prompt-id="p'+i+'" data-chatgpt-search-unit-key="msg'+i+'"><div data-content-search-unit-key="msg'+i+'"><div><div data-user-message-bubble data-user-message-has-prompt><div data-search-result-target><div dir="auto">'+text+'</div></div></div>'+assets+'</div></div><div><button>Ignore controls</button></div></div></div></div>':
                       '<div data-transcript-key="tr'+i+'" data-local-conversation-final-assistant data-turn-response><div data-chatgpt-assistant-response data-final-response data-chatgpt-search-unit-key="msg'+i+'"><h4>Assistant heading</h4><div data-response-body><div data-markdown-copy><div data-dil-response data-dil-message-id="msg'+i+'" dir="auto"><p data-d-component="p">'+text+'</p><pre><code>print('+i+')</code></pre><h4>Real heading</h4></div></div></div></div></div>';
                      transcript.append(entry)
                    }
                    pad.append(el)
                  }
                }scroll.onscroll=show;show();</script>""".replace("PNG_DATA",payload)
                def respond(route):
                    url=route.request.url
                    if url=="https://chatgpt.com/c/manual-fixture":route.fulfill(status=200,content_type="text/html; charset=utf-8",body=html)
                    elif url=="https://chatgpt.com/files/fixture.txt":route.fulfill(status=200,content_type="text/plain",body="fixture attachment")
                    else:route.abort()
                page.route("**/*",respond)
                page.goto("https://chatgpt.com/c/manual-fixture")
                guide=write_bookmark_guide(self.root/"install.html");self.assertIn("javascript:",guide.read_text(encoding="utf-8"))
                # Execute the real javascript URL by a user-like click. The fixture
                # is intercepted locally; no real ChatGPT account is accessed.
                page.evaluate("(url)=>{let a=document.createElement('a');a.id='launch-bookmark';a.textContent='Run bookmark';a.href=url;document.body.prepend(a)}",bookmarklet())
                page.locator("#launch-bookmark").click()
                page.locator("#cgpb-download").wait_for(timeout=150000)
                with page.expect_download(timeout=30000) as dl:page.locator("#cgpb-download").click()
                f=self.root/"browser-capture.json";dl.value.save_as(str(f))
                page.locator("#cgpb-local-capture").wait_for(state="detached",timeout=6000)
                data=json.loads(f.read_bytes());self.assertEqual(data["observed_count"],200)
                self.assertEqual([json.loads(m["id"]) for m in data["messages"]],[["transcript","assistant" if i%2 else "user","turn"+str(i//10),"msg"+str(i)] for i in range(200)])
                self.assertEqual(len([m for m in data["messages"] if m["text"]=="Repeated question"]),2)
                self.assertIn("Real heading",data["messages"][1]["text"])
                self.assertIn("print(1)",data["messages"][1]["text"])
                self.assertNotIn("Assistant heading",data["messages"][1]["text"])
                self.assertNotIn("Ignore controls",data["messages"][0]["text"])
                self.assertTrue(data["passes_agree"]);self.assertTrue(data["scroll_complete"])
                result,_=import_export(f,self.a);self.assertEqual(result["saved"],1)
                record=next(self.a.records());self.assertEqual(len(record["messages"]),200)
                self.assertEqual(len(record["messages"][0]["assets"]),2)
                self.assertEqual(self.a.validate(record),[])
                self.assertIn("data:image/png;base64,",render(record,self.a,self.root/"manual.html").read_text(encoding="utf-8"))
                print("Reported transcript fixture: 200/200 messages including repeated prompts, two verified assets, both passes agree.")
            finally:b.close()
    def test_point_diagnostic_no_content(self):
        from playwright.sync_api import sync_playwright
        from manual import point_bookmarklet
        from browser import start_headless
        with sync_playwright() as p:
            try:b=start_headless(p,"Google Chrome" if os.name=="nt" else "Auto")
            except RuntimeError:
                if os.getenv("REQUIRE_BROWSER_TESTS")!="1":self.skipTest("Browser executable unavailable in test host")
                raise
            try:
                page=b.new_page(accept_downloads=True)
                page.set_content('<style>button{display:none!important;color:transparent!important}</style><main><div data-private="PRIVATE-VALUE"><p id="question">Private question text</p></div><div><p id="answer">Private answer text</p></div></main>')
                page.evaluate("(u)=>{const a=document.createElement('a');a.id='run';a.textContent='RUN';a.href=u;document.body.append(a)}",point_bookmarklet())
                page.locator("#run").click()
                page.locator("#cgpb-close").click()
                page.locator("#cgpb-point-diagnostic").wait_for(state="detached")
                page.locator("#run").click()
                page.keyboard.press("Escape")
                page.locator("#cgpb-point-diagnostic").wait_for(state="detached")
                page.locator("#run").click()
                page.locator("#question").click()
                page.locator("#answer").click()
                with page.expect_download() as dl:page.get_by_role("button",name="دانلود گزارش ساختار",exact=True).click()
                f=self.root/"point.json";dl.value.save_as(str(f))
                page.locator("#cgpb-point-diagnostic").wait_for(state="detached",timeout=6000)
                text=f.read_text(encoding="utf-8");report=json.loads(text)
                self.assertEqual(len(report["samples"]),2)
                self.assertIn("data-private",text)
                self.assertNotIn("PRIVATE-VALUE",text)
                self.assertNotIn("Private question text",text)
                self.assertNotIn("Private answer text",text)
                print("Point diagnostic: two structural samples, no text or attribute values.")
            finally:b.close()
    def test_layout_fallback_and_private_diagnostic(self):
        from browser import SNAP,DIAGNOSTIC,start_headless
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            try:b=start_headless(p,"Google Chrome" if os.name=="nt" else "Auto")
            except RuntimeError:
                if os.getenv("REQUIRE_BROWSER_TESTS")!="1":self.skipTest("Browser executable unavailable in test host")
                raise
            try:
                page=b.new_page()
                page.set_content("""<nav><div data-role="user">IGNORE NAV</div></nav><main>
                    <article data-turn="user" data-turn-id="new-user"><div class="user-message-bubble">Secret user text</div></article>
                    <section data-turn-id="new-assistant" data-testid="conversation-turn-2"><h5 class="sr-only">ChatGPT said:</h5><div class="markdown">Secret assistant text</div></section>
                    <article data-turn="user" data-turn-id="nested-legacy"><div data-message-author-role="user" data-message-id="old-user">Secret old text</div></article>
                    <div data-testid="assistant-message" data-message-id="standalone">Secret standalone text</div></main>""")
                rows=page.evaluate(SNAP)
                self.assertEqual([(r["id"],r["role"]) for r in rows],[("new-user","user"),("new-assistant","assistant"),("old-user","user"),("standalone","assistant")])
                self.assertNotIn("IGNORE NAV",json.dumps(rows))
                diagnostic=page.evaluate(DIAGNOSTIC)
                self.assertEqual(diagnostic["detectedTurns"],4)
                dump=json.dumps(diagnostic)
                self.assertNotIn("Secret",dump);self.assertNotIn("new-user",dump)
                print("New and legacy layout: four unique turns; diagnostic contains no message text or IDs.")
            finally:b.close()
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
    def test_full_preview_font_and_safe_html(self):
        from app import details_text,load_font_settings
        from core import font_css
        r,_=self.load()
        r["messages"][0]["text"]+="X"*1000+" END_OF_LONG_MESSAGE"
        full=details_text(r)
        self.assertIn("END_OF_LONG_MESSAGE",full)
        self.assertTrue(all(f"Marker{i:04d}" in full for i in range(350)))
        path=self.root/"settings.json";path.write_bytes(encode({"font_family":"Arial","font_size":18}))
        self.assertEqual(load_font_settings(path),("Arial",18))
        self.assertNotIn("</style>",font_css("</style><script>",18))
        out=render(r,self.a,self.root/"font.html","Arial",18)
        self.assertIn("--archive-size:18pt",out.read_text(encoding="utf-8"))
        self.assertIn('class="content" dir="rtl"',out.read_text(encoding="utf-8"))
        zip_path=export_zip(r,self.a,self.root/"font.zip","Arial",18)
        with zipfile.ZipFile(zip_path) as z:self.assertIn("--archive-size:18pt",z.read("conversation.html").decode())
        print("Full preview: all 350 messages and >1000-character message; custom font in HTML/ZIP.")
    def test_rtl_pdf_html_equivalence(self):
        from playwright.sync_api import sync_playwright
        from browser import start_headless,print_html_to_pdf
        r,_=self.load(4)
        r["messages"][0]["text"]="PDFMarker سلام متن فارسی با English\n\nEnglish only\n\n```bash\necho hello\n```"
        out=render(r,self.a,self.root/"rtl.html","Arial",18)
        with sync_playwright() as p:
            try:b=start_headless(p,"Google Chrome" if os.name=="nt" else "Auto")
            except RuntimeError:
                if os.getenv("REQUIRE_BROWSER_TESTS")!="1":self.skipTest("Browser executable unavailable in test host")
                raise
            try:
                page=b.new_page()
                page.goto(out.as_uri())
                page.emulate_media(media="print")
                page.evaluate("document.fonts.ready")
                appearance=page.evaluate("""()=>{let m=document.querySelector('.message.user'),p=m.querySelectorAll('.content p'),pre=m.querySelector('pre');let css=e=>getComputedStyle(e);return {rtl:css(p[0]).direction,align:css(p[0]).textAlign,ltr:css(p[1]).direction,code:css(pre).direction,padding:parseFloat(css(m).paddingRight),border:parseFloat(css(m).borderRightWidth),size:parseFloat(css(document.body).fontSize),font:css(document.body).fontFamily}}""")
                self.assertEqual(appearance["rtl"],"rtl");self.assertIn(appearance["align"],("right","start"))
                self.assertEqual(appearance["ltr"],"ltr");self.assertEqual(appearance["code"],"ltr")
                self.assertGreaterEqual(appearance["padding"],14);self.assertGreaterEqual(appearance["border"],3)
                self.assertAlmostEqual(appearance["size"],24,delta=0.1);self.assertIn("Arial",appearance["font"])
            finally:b.close()
        direct=export_pdf(r,self.a,self.root/"direct.pdf","Arial",18)
        from_html=print_html_to_pdf(out,self.root/"from-html.pdf")
        from pypdf import PdfReader
        a,b=PdfReader(direct),PdfReader(from_html)
        self.assertEqual(len(a.pages),len(b.pages))
        self.assertEqual([x.extract_text() for x in a.pages],[x.extract_text() for x in b.pages])
        self.assertIn("PDFMarker","".join(x.extract_text() or "" for x in a.pages))
        for page in a.pages:
            self.assertAlmostEqual(float(page.mediabox.width),595.3,delta=2)
            self.assertAlmostEqual(float(page.mediabox.height),841.9,delta=2)
        print("PDF/HTML print: same extracted text and page count; selected font/size, RTL/LTR, 15px padding and A4 verified.")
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
            try:b=start_headless(p,"Google Chrome" if os.name=="nt" else "Auto")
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
                self.assertEqual([m["id"] for m in r["messages"]],["msg"+str(i) for i in range(200)]);self.assertEqual(r["status"],"unverified-browser")
                print("Virtualized DOM: 200/200 messages recovered.")
            finally:b.close()
if __name__=="__main__":unittest.main()

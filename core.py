"""Local archive, safe rendering, official export import and portable packaging."""
from __future__ import annotations
import base64, hashlib, html, json, mimetypes, os, re, shutil, tempfile, time, zipfile, unicodedata
from pathlib import Path, PurePosixPath
from html.parser import HTMLParser
from urllib.parse import urlsplit, quote
from datetime import datetime

VERSION = "1.1.6"
MAX_ASSET = 100 * 1024 * 1024
IMAGE_TYPES = {"image/png","image/jpeg","image/gif","image/webp","image/bmp","image/avif"}
def digest(b): return hashlib.sha256(b).hexdigest()
def encode(obj): return json.dumps(obj, ensure_ascii=False, indent=2).encode("utf-8")
def esc(v): return html.escape(str(v), quote=True)
def write_atomic(path, data):
    path = Path(path); path.parent.mkdir(parents=True,exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd,"wb") as f: f.write(data); f.flush(); os.fsync(f.fileno())
        os.replace(tmp,path)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)
def safe_name(s):
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", str(s)).strip(" .")[:100]
    return s or "conversation"
def http_url(s):
    try:
        u=urlsplit(s)
        return s if u.scheme in ("https","http","mailto") else ""
    except ValueError: return ""
def asset_mime(name):
    return mimetypes.guess_type(name)[0] or "application/octet-stream"

class Archive:
    def __init__(self, path):
        self.root=Path(path).resolve(); self.root.mkdir(parents=True,exist_ok=True)
    def asset(self, data, name, mime=None):
        if len(data)>MAX_ASSET: raise ValueError("Asset exceeds 100 MB")
        key=digest(data); write_atomic(self.root/"assets"/key,data) if not (self.root/"assets"/key).exists() else None
        return {"sha256":key,"name":safe_name(name),"mime":mime or asset_mime(name),"size":len(data)}
    def asset_bytes(self,a):
        key=a.get("sha256","")
        if not re.fullmatch(r"[a-f0-9]{64}",key): raise ValueError("Bad asset hash")
        b=(self.root/"assets"/key).read_bytes()
        if digest(b)!=key: raise ValueError("Asset integrity failure: "+key)
        return b
    def path(self, cid):
        return self.root/"conversations"/(digest(str(cid).encode())+".json")
    def save(self, record):
        path=self.path(record["id"]); b=encode(record)
        if path.exists():
            old=path.read_bytes()
            if old==b: return "unchanged"
            # Preserve the old snapshot, including longer captures or alternate evidence.
            write_atomic(self.root/"versions"/path.stem/(digest(old)+".json"),old)
        write_atomic(path,b)
        return "saved"
    def records(self):
        for p in (self.root/"conversations").glob("*.json"):
            try: yield json.loads(p.read_bytes())
            except (ValueError,OSError) as exc: raise ValueError(f"{p.name}: {exc}") from exc
    def validate(self, record):
        issues=[]
        ids=[m.get("id") for m in record["messages"]]
        if len(set(ids))!=len(ids): issues.append("Duplicate message IDs")
        if not ids: issues.append("No messages captured")
        if record.get("expected_count") is not None and len(ids)!=record["expected_count"]: issues.append("Message count mismatch")
        for a in iter_assets(record):
            try: self.asset_bytes(a)
            except Exception as e: issues.append(str(e))
        return issues
def iter_assets(record):
    found={}
    for m in record["messages"]:
        for a in m.get("assets",[]):
            found[a["sha256"]]=a
    return list(found.values())

def convert_export(conv, archive, members, read_member):
    mapping=conv.get("mapping")
    if not isinstance(mapping,dict): raise ValueError("Conversation has no mapping")
    warnings=[]; current=conv.get("current_node"); path=[]; seen=set()
    if not current:
        leaves=[k for k,v in mapping.items() if not v.get("children")]
        current=leaves[0] if len(leaves)==1 else None
        warnings.append("current_node missing; active branch cannot be confirmed.")
    while current:
        if current in seen or current not in mapping:
            warnings.append("Broken or cyclic parent chain"); break
        seen.add(current); node=mapping[current]; path.append((current,node))
        current=node.get("parent")
    messages=[]; expected=0
    for nid,node in reversed(path):
        msg=node.get("message") or {}; role=(msg.get("author") or {}).get("role")
        if role not in ("user","assistant") or (msg.get("metadata") or {}).get("is_visually_hidden_from_conversation"): continue
        expected+=1; content=msg.get("content") or {}; parts=content.get("parts")
        if not isinstance(parts,list): parts=[content.get("text",json.dumps(content,ensure_ascii=False))]
        texts=[]; assets=[]; refs=[]
        for part in parts:
            if isinstance(part,str): texts.append(part)
            elif isinstance(part,dict):
                ptr=part.get("asset_pointer")
                if ptr: refs.append((ptr,part.get("name","")))
                elif part.get("text"): texts.append(str(part["text"]))
                else:
                    texts.append("[Structured content: "+json.dumps(part,ensure_ascii=False)+"]")
                    warnings.append("Structured content retained as JSON, not original widget.")
            else: texts.append(str(part))
        for a in (msg.get("metadata") or {}).get("attachments",[]) or []:
            if isinstance(a,dict): refs.append((a.get("id") or a.get("asset_pointer") or "",a.get("name","")))
        for ptr,name in dict.fromkeys(refs):
            key=str(ptr).split("://")[-1]
            matches=[p for p in members if (key and (PurePosixPath(p).name==key or PurePosixPath(p).name.startswith(key+"-") or PurePosixPath(p).stem==key)) or (name and PurePosixPath(p).name==name)]
            if len(matches)==1:
                try: assets.append(archive.asset(read_member(matches[0]),name or PurePosixPath(matches[0]).name))
                except Exception as e: warnings.append(f"Asset unavailable: {name or key} ({e})")
            else: warnings.append(f"Asset not uniquely found: {name or key}")
        messages.append({"id":str(msg.get("id") or nid),"role":role,"text":"\n\n".join(texts),"assets":assets,"created":msg.get("create_time")})
    cid=str(conv.get("id") or conv.get("conversation_id") or digest(encode(conv)))
    return {"id":cid,"title":conv.get("title") or "Untitled","source":"official-export","messages":messages,
            "expected_count":expected,"warnings":list(dict.fromkeys(warnings)),"raw":conv,
            "branch_nodes":len(mapping),"status":"export-branch" if path and not any("chain" in w or "current_node" in w for w in warnings) else "unverified"}

def import_browser_capture(data,archive,progress=lambda s:None):
    """Validate a local bookmark capture, rehash assets and sanitize stored HTML."""
    if not isinstance(data,dict) or data.get("format")!="cgpb-browser-capture-v1":
        raise ValueError("Unsupported browser capture")
    cid=data.get("id")
    if not isinstance(cid,str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,160}",cid):raise ValueError("Invalid conversation ID")
    title=data.get("title")
    if not isinstance(title,str):raise ValueError("Invalid title")
    items=data.get("messages")
    if not isinstance(items,list) or not items or len(items)>100000:raise ValueError("Invalid message list")
    if data.get("observed_count")!=len(items):raise ValueError("Browser capture count mismatch")
    table=data.get("assets",{})
    if not isinstance(table,dict):raise ValueError("Invalid asset table")
    warnings=[str(x)[:500] for x in data.get("warnings",[])[:500]] if isinstance(data.get("warnings",[]),list) else []
    warnings.append("Bookmark capture: visible browser messages only; server count is not verified.")
    if data.get("passes_agree") is not True: warnings.append("The two browser passes did not agree.")
    if data.get("scroll_complete") is not True: warnings.append("The browser scan did not confirm both endpoints.")
    blobs={};total=0
    for hash_value,a in table.items():
        if not isinstance(hash_value,str) or not re.fullmatch(r"[a-f0-9]{64}",hash_value) or not isinstance(a,dict):raise ValueError("Invalid browser asset key")
        mime=a.get("mime","")
        if not isinstance(mime,str) or not re.fullmatch(r"[a-z0-9][a-z0-9.+-]*/[a-z0-9][a-z0-9.+-]*",mime):raise ValueError("Invalid browser asset MIME")
        value=a.get("data")
        if not isinstance(value,str) or len(value)>36*1024*1024:raise ValueError("Browser asset exceeds 25 MB")
        raw=base64.b64decode(value,validate=True)
        total+=len(raw)
        if len(raw)>25*1024*1024 or total>100*1024*1024:raise ValueError("Browser asset limit exceeded")
        if a.get("size")!=len(raw) or digest(raw)!=hash_value:raise ValueError("Browser asset SHA-256 or size mismatch")
        blobs[hash_value]=(raw,mime)
    messages=[]; seen=set()
    for i,m in enumerate(items):
        if not isinstance(m,dict) or not isinstance(m.get("id"),str) or not m["id"] or len(m["id"])>500 or m["id"] in seen:raise ValueError("Missing or repeated browser message ID")
        seen.add(m["id"])
        if m.get("role") not in ("user","assistant") or not isinstance(m.get("text"),str) or not isinstance(m.get("html"),str):raise ValueError("Invalid browser message")
        refs=m.get("assets",[])
        if not isinstance(refs,list):raise ValueError("Invalid message assets")
        saved=[]; keys=set()
        for a in refs:
            if not isinstance(a,dict) or not isinstance(a.get("hash"),str) or a["hash"] not in blobs:raise ValueError("Browser asset reference missing")
            raw,mime=blobs[a["hash"]]
            if a.get("size")!=len(raw) or a.get("mime")!=mime:raise ValueError("Browser asset reference mismatch")
            ref=archive.asset(raw,safe_name(a.get("name") or "attachment"),mime)
            key=a.get("source")
            if isinstance(key,str) and re.fullmatch(r"image-\d+",key) and mime in IMAGE_TYPES:ref["source"]=key;keys.add(key)
            saved.append(ref)
        messages.append({"id":m["id"],"role":m["role"],"text":m["text"],"html":clean(m["html"],placeholder_keys=keys),"assets":saved})
        if i%100==0:progress(f"Importing browser capture: {i+1}/{len(items)}")
    record={"id":cid,"title":title[:1000],"source":"default-browser-bookmark","status":"unverified-browser","expected_count":None,"observed_count":len(messages),"passes_agree":data.get("passes_agree") is True,"scroll_complete":data.get("scroll_complete") is True,"warnings":list(dict.fromkeys(warnings)),"messages":messages}
    issues=archive.validate(record)
    if issues:raise ValueError("Capture validation failed: "+"; ".join(issues))
    outcome=archive.save(record)
    return {"saved":int(outcome=="saved"),"unchanged":int(outcome=="unchanged"),"failed":0},[]

def import_export(path,archive,progress=lambda s:None):
    path=Path(path)
    if not zipfile.is_zipfile(path) and path.suffix.casefold()==".json":
        if path.stat().st_size>512*1024*1024:raise ValueError("JSON exceeds 512 MB")
        data=json.loads(path.read_bytes())
        if isinstance(data,dict) and data.get("format")=="cgpb-browser-capture-v1":
            return import_browser_capture(data,archive,progress)
    def handle(data,members,reader):
        if isinstance(data,dict): data=data.get("conversations",[data])
        if not isinstance(data,list): raise ValueError("Unsupported export JSON")
        counts={"saved":0,"unchanged":0,"failed":0}; errors=[]
        for c in data:
            try:
                r=convert_export(c,archive,members,reader)
                r["warnings"] += archive.validate(r)
                counts[archive.save(r)]+=1
            except Exception as e:
                counts["failed"]+=1; errors.append(str(e))
            progress(str(counts))
        return counts,errors
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as z:
            names=z.namelist()
            files=[n for n in names if re.fullmatch(r"conversations(?:-\d+)?\.json",PurePosixPath(n).name)]
            if not files: raise ValueError("conversations.json not found")
            def read(n):
                if z.getinfo(n).file_size>MAX_ASSET: raise ValueError("Asset exceeds 100 MB")
                return z.read(n)
            total={"saved":0,"unchanged":0,"failed":0}; errors=[]
            for n in files:
                c,e=handle(json.loads(z.read(n)),names,read)
                for k,v in c.items(): total[k]+=v
                errors+=e
            return total,errors
    members=[str(p.relative_to(path.parent)).replace(os.sep,"/") for p in path.parent.rglob("*") if p.is_file() and not p.is_symlink()]
    def read(n):
        p=path.parent/n
        if p.stat().st_size>MAX_ASSET: raise ValueError("Asset exceeds 100 MB")
        return p.read_bytes()
    return handle(json.loads(path.read_bytes()),members,read)

# Safe markdown renderer: escaped text only; optional full CommonMark via markdown-it.
def markdown(s):
    try:
        from markdown_it import MarkdownIt
        return MarkdownIt("commonmark",{"html":False,"linkify":False}).enable("table").render(s)
    except ImportError:
        def inline(t):
            t=esc(t)
            t=re.sub(r"`([^`]+)`",r"<code>\1</code>",t)
            t=re.sub(r"\*\*([^*]+)\*\*",r"<strong>\1</strong>",t)
            return t
        out=[]; lines=s.splitlines(); i=0
        while i<len(lines):
            line=lines[i]
            if line.startswith("```"):
                lang=line[3:].strip(); i+=1; code=[]
                while i<len(lines) and not lines[i].startswith("```"): code.append(lines[i]); i+=1
                out.append('<pre><code class="language-'+esc(lang)+'">'+esc("\n".join(code))+"</code></pre>")
            elif re.match(r"^#{1,6} ",line):
                n=len(line)-len(line.lstrip("#"));out.append(f"<h{n}>"+esc(line[n+1:])+f"</h{n}>")
            elif "|" in line and i+1<len(lines) and re.fullmatch(r"[| :\-]+",lines[i+1]) and "-" in lines[i+1]:
                def cells(t):return [inline(x.strip()) for x in t.strip().strip("|").split("|")]
                out.append("<table><thead><tr>"+"".join("<th>"+x+"</th>" for x in cells(line))+"</tr></thead><tbody>")
                i+=2
                while i<len(lines) and "|" in lines[i]:
                    out.append("<tr>"+"".join("<td>"+x+"</td>" for x in cells(lines[i]))+"</tr>");i+=1
                out.append("</tbody></table>");continue
            elif line: out.append("<p>"+inline(line)+"</p>")
            i+=1
        return "\n".join(out)

class Cleaner(HTMLParser):
    allowed=set("p div span section article h1 h2 h3 h4 h5 h6 pre code strong b em i u s del blockquote ul ol li table thead tbody tfoot tr th td hr br a img sup sub details summary dl dt dd kbd mark".split())
    void={"img","hr","br"}
    blocked={"script","style","iframe","object","embed","svg","math","form","button","textarea","input","video","audio","canvas","noscript"}
    def __init__(self,images=None,placeholder_keys=()):
        super().__init__(convert_charrefs=True); self.out=[]; self.skip=[]; self.open=[]; self.images=images or {};self.placeholder_keys=set(placeholder_keys)
    def handle_starttag(self,tag,attrs):
        if self.skip:
            if tag in self.blocked and tag not in {"input","embed"}: self.skip.append(tag)
            return
        if tag in self.blocked:
            if tag not in {"input","embed"}: self.skip.append(tag)
            return
        if tag not in self.allowed: return
        a=dict(attrs); safe=[]
        if tag=="a" and http_url(a.get("href","")): safe.append(("href",http_url(a["href"])));safe.append(("rel","noreferrer noopener"))
        if tag=="img":
            key=a.get("src","")
            if key in self.placeholder_keys and re.fullmatch(r"image-\d+",key):
                self.out.append('<img src="'+esc(key)+'" alt="'+esc(a.get("alt",""))+'">');return
            src=self.images.get(key,"")
            if not src or not re.match(r"^data:image/(png|jpeg|gif|webp|bmp|avif);base64,[A-Za-z0-9+/=]+$",src):
                self.out.append("[Image unavailable: "+esc(a.get("alt",""))+"]");return
            safe.extend([("src",src),("alt",a.get("alt",""))])
        if tag=="code" and re.fullmatch(r"language-[\w+-]{1,40}",a.get("class","")):safe.append(("class",a["class"]))
        if tag in ("td","th"):
            for k in ("colspan","rowspan"):
                if re.fullmatch(r"[1-9]\d{0,2}",a.get(k,"")):safe.append((k,a[k]))
        self.out.append("<"+tag+"".join(" "+k+'="'+esc(v)+'"' for k,v in safe)+">")
        if tag not in self.void:self.open.append(tag)
    def handle_endtag(self,tag):
        if self.skip:
            if tag==self.skip[-1]:self.skip.pop()
            return
        if tag in self.open:
            while self.open:
                t=self.open.pop();self.out.append("</"+t+">")
                if t==tag:break
    def handle_startendtag(self,tag,attrs):
        self.handle_starttag(tag,attrs);self.handle_endtag(tag)
    def handle_data(self,data):
        if not self.skip:self.out.append(esc(data))
    def result(self):
        return "".join(self.out+["</"+t+">" for t in reversed(self.open)])
def clean(s,images=None,placeholder_keys=()):
    p=Cleaner(images,placeholder_keys);p.feed(s);p.close();return p.result()
def normalize_font(family="Tahoma",size=12):
    """Portable setting: installed font name and point size, not executable CSS."""
    family=str(family or "Tahoma").strip()
    if not family or len(family)>128 or any(ord(c)<32 for c in family):family="Tahoma"
    try:size=int(size)
    except (TypeError,ValueError,OverflowError):size=12
    return family,max(8,min(32,size))
def font_css(family="Tahoma",size=12):
    family,size=normalize_font(family,size)
    # Hex escapes keep arbitrary local font names safe even inside HTML style.
    safe="".join("\\"+format(ord(c),"x")+" " for c in family)
    return ':root{--archive-font:"'+safe+'",Tahoma,Arial,sans-serif;--archive-size:'+str(size)+'pt}'
def text_direction(text):
    return "rtl" if any(unicodedata.bidirectional(c) in ("R","AL") for c in text) else "ltr"

CSS="""
:root{color-scheme:light;--lines:#d6dfe7;--ink:#172e3b;--muted:#526c7c}
*{box-sizing:border-box}body{margin:0;background:#edf2f5;color:var(--ink);font:var(--archive-size,12pt)/1.8 var(--archive-font,Tahoma,Arial,sans-serif)}
main{max-width:980px;margin:auto;padding:28px 20px 70px}
header{border-bottom:2px solid #197b81;padding:0 0 16px;margin-bottom:26px}
h1{font-size:25px;line-height:1.45;margin:5px 0;overflow-wrap:anywhere}
.meta{color:var(--muted);font-size:13px}.message{margin:18px 0;border:1px solid var(--lines);background:#fff;border-radius:12px;padding:20px;overflow-wrap:anywhere}
.message.user{border-right:4px solid #167d86;background:#e4f2f1}.role{font-size:0.85em;font-weight:bold;color:#18727b;margin-bottom:12px;direction:rtl;text-align:right;unicode-bidi:isolate}
.content{unicode-bidi:isolate;text-align:start}.content [dir="rtl"]{direction:rtl;text-align:right}.content [dir="ltr"]{direction:ltr;text-align:left}.content p{margin:0 0 10px}.content img,.attachment img{max-width:100%;height:auto;display:block;margin:10px auto}
pre{position:relative;background:#182e3e;color:#eff8ff;border-radius:8px;padding:17px;white-space:pre-wrap;overflow-wrap:anywhere;direction:ltr;text-align:left;unicode-bidi:embed;font:0.9em/1.55 Consolas,monospace;tab-size:4}
code{font-family:Consolas,monospace;direction:ltr;unicode-bidi:isolate} :not(pre)>code{background:#e2ebef;padding:2px 4px;border-radius:3px}
table{width:100%;border-collapse:collapse;table-layout:auto;font-size:0.9em}td,th{border:1px solid #aebfc8;padding:8px;overflow-wrap:anywhere}th{background:#edf4f6}
blockquote{border-inline-start:3px solid #83a4ad;padding-inline-start:12px;margin-inline:4px}
a{color:#076b87}.tools{display:flex;gap:8px;margin:12px 0;flex-wrap:wrap}button,input{font:inherit;border:1px solid #b2c4cd;border-radius:6px;padding:6px 12px;background:white;color:#174459}input{flex:1;min-width:120px}.copy{font:12px Arial;float:right;cursor:pointer;margin:0 0 5px 6px}
.notice{background:#fff6dc;color:#6b4c00;padding:12px;border-radius:8px;overflow-wrap:anywhere;font-size:13px}
@page{size:A4;margin:16mm 18mm}
@media print{body{background:white;color:black;font-size:var(--archive-size,12pt)}main{max-width:none;padding:0}.tools,.copy{display:none!important}.message{border:1px solid #d6dfe7;border-bottom:1px solid #ddd;padding:10px 15px;margin:9px 0;border-radius:0;background:white!important;break-inside:auto;box-decoration-break:clone;-webkit-box-decoration-break:clone}.message.user{border-right:4px solid #167d86}.role{break-after:avoid}.content img,.attachment img{max-width:100%;max-height:210mm;object-fit:contain}pre{background:#eef1f3;color:#111;white-space:pre-wrap;overflow-wrap:anywhere;break-inside:auto}tr{break-inside:avoid}thead{display:table-header-group}h1,h2,h3{break-after:avoid}}
"""
SCRIPT="""const rtlLetter=/[\\u0590-\\u08ff\\ufb1d-\\ufdff\\ufe70-\\ufefc]/u;
document.querySelectorAll('.content p,.content div,.content li,.content h1,.content h2,.content h3,.content h4,.content h5,.content h6,.content blockquote,.content td,.content th').forEach(e=>{
 if(e.closest('pre,code')||e.querySelector('p,div,li,h1,h2,h3,h4,h5,h6,blockquote,table'))return;
 const t=e.cloneNode(true);t.querySelectorAll('pre,code').forEach(n=>n.remove());
 const text=t.textContent||'';if(text.trim())e.dir=rtlLetter.test(text)?'rtl':'ltr';
});
document.querySelectorAll('pre').forEach(p=>{let b=document.createElement('button');b.className='copy';b.textContent='Copy';b.onclick=async()=>{let t=p.querySelector('code')?.textContent||p.innerText.replace(/^Copy/,'');try{await navigator.clipboard.writeText(t)}catch(e){let a=document.createElement('textarea');a.value=t;document.body.append(a);a.select();document.execCommand('copy');a.remove()}b.textContent='Copied';setTimeout(()=>b.textContent='Copy',1200)};p.prepend(b)});let q=document.getElementById('search');q.oninput=()=>{let s=q.value.toLowerCase();document.querySelectorAll('.message').forEach(m=>m.hidden=!m.textContent.toLowerCase().includes(s))};"""
def data_image(a,archive):
    if a.get("mime") in IMAGE_TYPES:return "data:"+a["mime"]+";base64,"+base64.b64encode(archive.asset_bytes(a)).decode()
    return ""
def render(record,archive,dest,font_family="Tahoma",font_size=12):
    dest=Path(dest);dest.parent.mkdir(parents=True,exist_ok=True)
    assetsdir=dest.parent/(dest.stem+"_files")
    body=[]
    for i,m in enumerate(record["messages"],1):
        pics={}; attachments=[]
        for a in m.get("assets",[]):
            try:
                b=archive.asset_bytes(a); url=data_image(a,archive)
                filename=a["sha256"][:16]+"-"+safe_name(a["name"])
                target=assetsdir/filename;write_atomic(target,b)
                rel=quote(assetsdir.name)+"/"+quote(filename)
                if a.get("source") and url:pics[a["source"]]=url
                if not a.get("source") or not url:
                    attachments.append('<div class="attachment">'+(f'<img src="{url}" alt="{esc(a["name"])}">' if url else "")+f'<a href="{rel}" download>{esc(a["name"])}</a></div>')
            except Exception as e: attachments.append('<p class="notice">'+esc(e)+'</p>')
        content=clean(m["html"],pics) if m.get("html") else clean(markdown(m.get("text","")),pics)
        role="شما / You" if m["role"]=="user" else "دستیار / Assistant"
        body.append(f'<section class="message {esc(m["role"])}" id="m{i}"><div class="role">{role} · {i}</div><div class="content" dir="{text_direction(m.get("text",""))}">{content}</div>{"".join(attachments)}</section>')
    notices=record.get("warnings",[])+archive.validate(record)
    warn=("<aside class=notice dir=auto><strong>Validation notes</strong><ul>"+"".join("<li>"+esc(w)+"</li>" for w in dict.fromkeys(notices))+"</ul></aside>") if notices else ""
    csp="default-src 'none'; img-src data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'"
    page=f"""<!doctype html><html lang="fa" dir="rtl"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta http-equiv="Content-Security-Policy" content="{csp}"><title>{esc(record["title"])}</title><style>{font_css(font_family,font_size)}{CSS}</style></head><body><main><header><div class="meta">PROFESSIONAL BACKUP / LOCAL ARCHIVE</div><h1 dir="auto">{esc(record["title"])}</h1><div class="meta">{len(record["messages"])} messages · {esc(record["source"])} · {esc(record["status"])}</div><div class=tools><input id=search placeholder="جستجو در این گفتگو / Search"><button onclick="window.print()">Print / PDF</button></div></header>{warn}{"".join(body)}</main><script>{SCRIPT}</script></body></html>"""
    write_atomic(dest,page.encode())
    return dest
def export_zip(record,archive,dest,font_family="Tahoma",font_size=12):
    dest=Path(dest)
    with tempfile.TemporaryDirectory() as d:
        root=Path(d);render(record,archive,root/"conversation.html",font_family,font_size)
        write_atomic(root/"conversation.json",encode(record))
        # Raw binary attachments are already included in conversation_files.
        with zipfile.ZipFile(dest,"w",zipfile.ZIP_DEFLATED) as z:
            for p in root.rglob("*"):
                if p.is_file():z.write(p,p.relative_to(root))
    return dest

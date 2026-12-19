"""Browser capture through rendered UI only. No private API, credential or token reads."""
from __future__ import annotations
import base64, json, os, re, shutil, tempfile
from pathlib import Path
from urllib.parse import urlsplit
from core import digest, render, IMAGE_TYPES

# Match old role attributes and newer article/section turn shells. Never inspect
# React private state, account credentials, or navigation/sidebar text.
FIND_TURNS = r"""() => {
 const roles=new Set(['user','assistant']);
 const roleSelector='[data-message-author-role="user"],[data-message-author-role="assistant"],[data-author-role="user"],[data-author-role="assistant"],[data-role="user"],[data-role="assistant"],[data-testid="user-message"],[data-testid="assistant-message"]';
 const shellSelector='[data-turn="user"],[data-turn="assistant"],article[data-turn-id],section[data-turn-id],[data-testid^="conversation-turn"],[data-testid^="chat-turn"]';
 function attrRole(e){
   if(!e)return null;
   for(const a of ['data-message-author-role','data-author-role','data-turn','data-role']){
     const v=e.getAttribute(a);if(roles.has(v))return v;
   }
   const test=e.getAttribute('data-testid')||'';
   if(/^(user|assistant)-message(?:-|$)/.test(test))return test.split('-')[0];
   return null;
 }
 function shellRole(e){
   let role=attrRole(e);if(role)return role;
   for(const child of e.querySelectorAll(roleSelector)){role=attrRole(child);if(role)return role}
   const heading=e.querySelector('h5.sr-only,h6.sr-only,h5.visually-hidden,h6.visually-hidden,[aria-label="You said:"],[aria-label="ChatGPT said:"]');
   const label=(heading?.textContent||heading?.getAttribute('aria-label')||'').trim();
   if(/^(you said|you:|شما گفتید|شما:)/i.test(label))return 'user';
   if(/^(chatgpt said|chatgpt:|assistant:|chatgpt گفت|دستیار:)/i.test(label))return 'assistant';
   if(e.querySelector('[data-testid="user-message"],.user-message-bubble,[class*="user-message-bubble"]'))return 'user';
   if(e.querySelector('[data-testid="assistant-message"],.markdown,.prose,[class*="MarkdownRoot-"]'))return 'assistant';
   return null;
 }
 const list=[];
 // New conversation transcript layout discovered from a privacy-preserving
 // structural diagnostic. One virtual turn may contain many messages.
 const transcriptSelector='[data-turn-transcript]';
 const modernSelector='[data-user-message-bubble],[data-chatgpt-assistant-response]';
 const modern=[];
 for(const anchor of document.querySelectorAll(modernSelector)){
   if(!anchor.closest(transcriptSelector)||anchor.closest('nav,aside,[role="navigation"],[hidden],[aria-hidden="true"]'))continue;
   if(anchor.parentElement?.closest(modernSelector))continue;
   const role=anchor.hasAttribute('data-user-message-bubble')?'user':'assistant';
   const shell=role==='user'?(anchor.closest('[data-accepted-prompt-id]')||anchor.closest('[data-content-search-unit-key]')||anchor):anchor;
   if(!shell.closest(transcriptSelector))continue;
   if(modern.some(x=>x.shell===shell))continue;
   const turn=shell.closest('[data-turn-key]');
   const unit=shell.getAttribute('data-chatgpt-search-unit-key')||shell.getAttribute('data-content-search-unit-key')||
       shell.getAttribute('data-accepted-prompt-id')||shell.querySelector('[data-content-search-unit-key]')?.getAttribute('data-content-search-unit-key')||
       shell.querySelector('[data-dil-message-id]')?.getAttribute('data-dil-message-id')||
       shell.closest('[data-transcript-key]')?.getAttribute('data-transcript-key');
   const tid=turn?.getAttribute('data-turn-key')||'';
   const id=unit?JSON.stringify(['transcript',role,tid,unit]):null;
   modern.push({node:shell,shell,role,id:id&&id.length<=500?id:null,modern:true});
 }
 list.push(...modern);
 const overlaps=e=>modern.some(m=>m.shell.contains(e)||e.contains(m.shell));
 const shells=[...document.querySelectorAll(shellSelector)].filter(e=>!e.closest('nav,aside,[role="navigation"]'));
 for(const shell of shells){
   if(shell.parentElement?.closest(shellSelector)||overlaps(shell))continue;
   const role=shellRole(shell);
   if(!role)continue;
   const children=[...shell.querySelectorAll(roleSelector)].filter(n=>attrRole(n)===role);
   const unique=children.filter(n=>!children.some(p=>p!==n&&p.contains(n)));
   // A turn may expose several blocks. Preserve the shell when necessary.
   const node=unique.length===1?unique[0]:shell;
   list.push({node,shell,role});
 }
 for(const node of document.querySelectorAll(roleSelector)){
   if(node.closest(shellSelector)||node.closest('nav,aside,[role="navigation"]')||overlaps(node))continue;
   if(node.parentElement?.closest(roleSelector))continue;
   const role=attrRole(node);if(role)list.push({node,shell:node.closest('article,section[data-turn-id]')||node,role});
 }
 list.sort((a,b)=>a.node===b.node?0:(a.node.compareDocumentPosition(b.node)&Node.DOCUMENT_POSITION_FOLLOWING?-1:1));
 return list;
}"""
SNAP = r"""async () => {
 const turns=FIND_TURNS_PLACEHOLDER();
 const out=[];
 for (const {node:n,shell:turn,role,id:modernId,modern} of turns) {
   const id=modernId||n.getAttribute('data-message-id')||turn?.getAttribute('data-message-id')||turn?.getAttribute('data-turn-id')||n.getAttribute('data-turn-id')||turn?.getAttribute('data-testid')||null;
   const clone=n.cloneNode(true);
   const images=[]; const links=[];
   const orig=[...n.querySelectorAll('img')]; const copy=[...clone.querySelectorAll('img')];
   for(let i=0;i<copy.length;i++){
     let img=orig[i], key='image-'+i;
     if(!img)continue;
     let src=img.currentSrc||img.src||'';
     if(!src)continue;
     copy[i].setAttribute('src',key);copy[i].removeAttribute('srcset');
     images.push({key,src,name:img.alt||'image-'+i,width:img.naturalWidth,height:img.naturalHeight});
   }
   // The new assistant envelope has an accessibility heading preceding
   // the response body. Do not remove actual headings inside the answer.
   if(modern)for(const child of [...clone.children])if(child.localName==='h4')child.remove();
   // An image/attachment can be wrapped by a clickable button. Preserve
   // only accessible media/link children instead of removing the payload.
   for(const button of clone.querySelectorAll('button,[role="button"]')){
     if(button.closest('pre,code'))continue;
     const payload=[...button.querySelectorAll('img,a[download]')].filter(e=>!e.closest('[aria-hidden="true"],[hidden]'));
     if(payload.length)button.replaceWith(...payload);
   }
   clone.querySelectorAll('button,textarea,input,form,script,style,[role="button"],[aria-hidden="true"],h5.sr-only,h6.sr-only,[data-testid*="turn-actions"]').forEach(x=>{if(!x.closest('pre,code'))x.remove()});
   const keys=new Set([...clone.querySelectorAll('img')].map(x=>x.getAttribute('src')));
   for (const a of clone.querySelectorAll('a[href]')){
      let u;try{u=new URL(a.getAttribute('href'),location.href)}catch(e){a.removeAttribute('href');continue}
      const isFile=a.hasAttribute('download')||(/\/(backend-api\/)?(?:files|attachments|assets)\//i.test(u.pathname));
      if(isFile){
         links.push({key:'attachment-'+links.length,src:u.href,name:a.getAttribute('download')||a.textContent.trim()||'attachment'});
         a.removeAttribute('href');
      }else if(['http:','https:','mailto:'].includes(u.protocol))a.setAttribute('href',u.href);
      else a.removeAttribute('href');
   }
   // Keep line boundaries for plain-text search/export and avoid copying
   // application-specific attributes, styles or event handler strings.
   const blocks=new Set(['p','div','section','article','li','pre','h1','h2','h3','h4','h5','h6','tr','blockquote','br']);
   function plain(e){if(e.nodeType===3)return e.nodeValue||'';if(e.nodeType!==1)return '';if(e.localName==='br')return '\n';const s=[...e.childNodes].map(plain).join('');return blocks.has(e.localName)?s+'\n':s}
   const text=plain(clone).trim();
   for(const e of clone.querySelectorAll('*')){
     for(const a of e.getAttributeNames()){
       if(!['href','src','alt','title','dir','colspan','rowspan','class'].includes(a)||a==='class'&&e.localName!=='code')e.removeAttribute(a);
     }
   }
   out.push({id,role,text,html:clone.innerHTML,images:images.filter(x=>keys.has(x.key)),links});
 }
 return out;
}""".replace("FIND_TURNS_PLACEHOLDER","("+FIND_TURNS+")")
SCROLL = r"""({action, step})=>{
 const turn=FIND_TURNS_PLACEHOLDER()[0]?.node;
 const host=turn?.closest('[data-app-action-timeline-scroll],[data-thread-reading]');
 const n=host||turn||document.querySelector('[data-app-action-timeline-scroll][data-thread-reading]')||document.querySelector('main');
 let e=n; const candidates=[];
 while(e){if(e.scrollHeight>e.clientHeight+30 && ['auto','scroll','overlay'].includes(getComputedStyle(e).overflowY))candidates.push(e);e=e.parentElement}
 if(!candidates.length&&n&&!turn){
   for(const x of n.querySelectorAll('div,section')){
     if(x.scrollHeight>x.clientHeight+30&&x.clientHeight>200&&['auto','scroll','overlay'].includes(getComputedStyle(x).overflowY))candidates.push(x);
   }
   candidates.sort((a,b)=>b.clientHeight-a.clientHeight);
 }
 const s=candidates[0]||document.scrollingElement;
 if(action==='top')s.scrollTop=0;
 if(action==='down')s.scrollTop+=Math.max(150,s.clientHeight*step);
 return {y:s.scrollTop,h:s.scrollHeight,v:s.clientHeight};
}""".replace("FIND_TURNS_PLACEHOLDER","("+FIND_TURNS+")")
DIAGNOSTIC = r"""() => {
 const selectors=['main','article','section','[data-message-author-role]','[data-turn]','[data-turn-id]','[data-message-id]','[data-author-role]','[data-role]','[data-testid^="conversation-turn"]','[data-testid^="chat-turn"]','[data-testid="user-message"]','[data-testid="assistant-message"]','.user-message-bubble','.markdown','.prose','[class*="MarkdownRoot-"]','[role="log"]','[data-user-message-bubble]','[data-chatgpt-assistant-response]','[data-turn-transcript]','[data-virtualized-turn]','[data-thread-reading]'];
 const counts=Object.fromEntries(selectors.map(s=>[s,document.querySelectorAll(s).length]));
 const roleCounts={};
 for(const attr of ['data-message-author-role','data-turn','data-author-role','data-role']){
   roleCounts[attr]={user:document.querySelectorAll('['+attr+'="user"]').length,assistant:document.querySelectorAll('['+attr+'="assistant"]').length};
 }
 const shapes={};
 for(const el of document.querySelectorAll('main article,main section,main [data-message-id],main [data-turn-id]')){
   const names=el.getAttributeNames().filter(x=>x.startsWith('data-')||x.startsWith('aria-')).sort().join(',');
   const key=el.tagName.toLowerCase()+':'+names;shapes[key]=(shapes[key]||0)+1;
 }
 return {format:'cgpb-diagnostic-v1',counts,roleCounts,shapes,detectedTurns:FIND_TURNS_PLACEHOLDER().length};
}""".replace("FIND_TURNS_PLACEHOLDER","("+FIND_TURNS+")")
FETCH = r"""async ({src,maxBytes})=>{
  try{
    const u=new URL(src,location.href);
    if(!(u.protocol==='data:'||u.protocol==='blob:'||u.origin===location.origin||(/(^|\.)oaiusercontent\.com$/.test(u.hostname)&&u.protocol==='https:')))return {error:'External resource not downloaded automatically'};
    const resp=await fetch(u.href,{credentials:u.origin===location.origin?'same-origin':'omit',signal:AbortSignal.timeout(12000),redirect:'error'});
    if(!resp.ok)return {error:'HTTP '+resp.status};
    if(Number(resp.headers.get('content-length'))>maxBytes)return {error:'Asset exceeds size limit'};
    const reader=resp.body.getReader(), chunks=[];let total=0;
    while(true){const {done,value}=await reader.read();if(done)break;total+=value.length;if(total>maxBytes){await reader.cancel();return {error:'Asset exceeds size limit'}}chunks.push(value)}
    const blob=new Blob(chunks,{type:resp.headers.get('content-type')||'application/octet-stream'});
    return await new Promise(resolve=>{const f=new FileReader();f.onload=()=>resolve({data:f.result});f.onerror=()=>resolve({error:'Read error'});f.readAsDataURL(blob)});
  }catch(e){return {error:String(e).replace(/https?:\/\/\S+/g,'[URL]')}}
}"""
def browser_options(choice="Auto"):
    if choice not in ("Auto","Google Chrome","Microsoft Edge"):
        raise ValueError("Invalid browser selection")
    if os.name=="nt":
        brands=["Microsoft Edge","Google Chrome"] if choice=="Auto" else [choice]
        opts=[]
        for brand in brands:
            is_chrome=brand=="Google Chrome"
            opts.append({"channel":"chrome" if is_chrome else "msedge"})
            relative=Path("Google/Chrome/Application/chrome.exe" if is_chrome else "Microsoft/Edge/Application/msedge.exe")
            for var in ("LOCALAPPDATA","ProgramFiles","ProgramFiles(x86)"):
                base=os.environ.get(var)
                if base and (Path(base)/relative).is_file():
                    opts.append({"executable_path":str(Path(base)/relative)})
        return opts
    names={"Auto":("chromium","google-chrome","microsoft-edge"),"Google Chrome":("google-chrome","google-chrome-stable"),"Microsoft Edge":("microsoft-edge","microsoft-edge-stable")}[choice]
    for name in names:
        path=shutil.which(name)
        if path:return [{"executable_path":path}]
    return [{}] if choice=="Auto" else []

def start_context(p, profile, choice="Auto", headless=False):
    errors=[]
    for opts in browser_options(choice):
        try:return p.chromium.launch_persistent_context(str(profile),headless=headless,chromium_sandbox=True,**opts)
        except Exception as e:errors.append(str(e))
    detail=errors[-1][:400] if errors else "Executable not found"
    raise RuntimeError(f"مرورگر {choice} اجرا نشد. نصب بودن آن را بررسی کنید. مرورگر دیگری بدون اجازه باز نمی‌شود.\n{detail}")
def start_headless(p,choice="Auto"):
    errors=[]
    for opts in browser_options(choice):
        try:return p.chromium.launch(headless=True,chromium_sandbox=True,**opts)
        except Exception as e:errors.append(str(e))
    raise RuntimeError("No compatible browser for PDF. "+str(errors[-1])[:500])
def is_chat(url):
    u=urlsplit(url)
    return u.scheme=="https" and u.hostname=="chatgpt.com" and bool(re.search(r"/c/[^/]+",u.path))

def capture(page,archive,progress=lambda s:None,max_steps=1800,delay=180):
    warnings=[]; messages={}; missing=set(); fallback=False; last=None; stable=0; bottom=False
    # Wait for the DOM to catch up with scrolling, even on a busy Windows host.
    delay=max(180,delay)
    def acquire(asset,is_image):
        try:
            r=page.evaluate(FETCH,{"src":asset["src"],"maxBytes":25*1024*1024})
            if "data" not in r:raise ValueError(r.get("error"))
            hdr,payload=r["data"].split(",",1); mime=hdr.split(";")[0][5:]
            if is_image and mime not in IMAGE_TYPES: raise ValueError("Unsupported image format")
            if not is_image and mime in ("text/html","application/json"):raise ValueError("Link did not return a downloadable file")
            a=archive.asset(base64.b64decode(payload,validate=True),asset["name"],mime)
            if is_image:a["source"]=asset["key"]
            return a
        except Exception as e:
            missing.add(f"Unavailable {'image' if is_image else 'attachment'}: {asset['name'][:100]} ({str(e)[:120]})")
            return None
    # Give SPA layouts time to mount before attempting scroll discovery.
    for _ in range(25):
        if page.evaluate(SNAP):break
        page.wait_for_timeout(400)
    # Go to the beginning before collecting, including older lazy-loaded messages.
    for _ in range(8):
        page.evaluate(SCROLL,{"action":"top","step":0.65});page.wait_for_timeout(max(delay,250))
        s=page.evaluate(SCROLL,{"action":"read","step":0.65})
        if last==s:break
        last=s
    last=None
    for step in range(max_steps):
        snapshot=page.evaluate(SNAP)
        for n in snapshot:
            mid=n["id"]
            if not mid:
                fallback=True;mid="fingerprint-"+digest((n["role"]+n["text"]).encode())
            old=messages.get(mid)
            # Update a partial DOM node if later materialized more fully.
            if old and old["text"]==n["text"] and old.get("_shape")==n["html"]:continue
            assets=[]
            for a in n["images"]+n["links"]:
                got=acquire(a,a in n["images"])
                if got:assets.append(got)
            messages[mid]={"id":mid,"role":n["role"],"text":n["text"],"html":n["html"],"assets":assets,"_shape":n["html"]}
        s=page.evaluate(SCROLL,{"action":"read","step":0.65})
        progress(f"Captured {len(messages)} messages | scroll {int(s['y'])}/{int(s['h'])}")
        if s["y"]+s["v"]>=s["h"]-5 and s==last:stable+=1
        else:stable=0
        if stable>=5:bottom=True;break
        last=s
        page.evaluate(SCROLL,{"action":"down","step":0.55})
        page.wait_for_timeout(max(delay,350) if s["y"]+s["v"]>=s["h"]-5 else delay)
    if not messages:raise RuntimeError("No supported chat turns found. Layout counts: "+json.dumps(page.evaluate(DIAGNOSTIC),ensure_ascii=False))
    if not bottom:warnings.append("Scroll scan did not confirm the end; capture may be incomplete.")
    if fallback:warnings.append("Some messages lacked stable IDs; identical messages may be merged.")
    warnings += sorted(missing)
    warnings.append("Browser capture reading displayed turns has no authoritative server message count; branches, collapsed content, interactive widgets, and inaccessible assets may be missing.")
    for m in messages.values():m.pop("_shape",None)
    url=page.url; match=re.search(r"/c/([^/?#]+)",urlsplit(url).path)
    cid=match.group(1) if match else digest(url.encode())
    title=page.title().strip()
    if not title or title=="ChatGPT":title="Conversation "+cid[:12]
    record={"id":cid,"title":title,"source":"browser-visible-ui","status":"unverified-browser","expected_count":None,"messages":list(messages.values()),"warnings":warnings}
    record["warnings"]+=archive.validate(record)
    return record

def print_html_to_pdf(path,dest):
    """Both the saved HTML and direct PDF use the same print stylesheet."""
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        if os.name=="nt":
            try:b=start_headless(p,"Google Chrome")
            except RuntimeError:b=start_headless(p,"Microsoft Edge")
        else:b=start_headless(p)
        try:
            page=b.new_page()
            page.route("**/*",lambda route:route.continue_() if route.request.url.startswith(("file:","data:")) else route.abort())
            page.goto(Path(path).resolve().as_uri(),wait_until="load")
            page.emulate_media(media="print")
            page.evaluate("document.fonts.ready")
            page.pdf(path=str(dest),print_background=True,prefer_css_page_size=True,format="A4")
        finally:b.close()
    return Path(dest)

def export_pdf(record,archive,dest,font_family="Tahoma",font_size=12):
    with tempfile.TemporaryDirectory() as d:
        path=render(record,archive,Path(d)/"conversation.html",font_family,font_size)
        return print_html_to_pdf(path,dest)

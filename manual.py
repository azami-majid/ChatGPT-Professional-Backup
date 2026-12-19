"""User-activated, no-extension capture for the existing default browser profile."""
from __future__ import annotations
from urllib.parse import quote
from pathlib import Path
from browser import SNAP, SCROLL, FETCH, DIAGNOSTIC
from core import esc, write_atomic

# No cookies, credentials, private API calls, remote debugger, local server or uploads.
# The same DOM selectors and asset restrictions as the automatic capture are used.
# Shadow DOM prevents ChatGPT's global button CSS from hiding the close control.
TOAST=r"""(id,onClose)=>{
 const host=document.createElement('div');host.id=id;
 host.style.cssText='all:initial!important;position:fixed!important;bottom:18px!important;right:18px!important;z-index:2147483647!important;width:340px!important;max-width:calc(100vw - 36px)!important;display:block!important;pointer-events:auto!important';
 const root=host.attachShadow({mode:'open'});const style=document.createElement('style');
 style.textContent=':host{color-scheme:light} .box{box-sizing:border-box;background:#163e4d;color:white;padding:14px;border:1px solid #65aaa5;border-radius:12px;box-shadow:0 6px 25px #0005;font:14px/1.7 Tahoma,Arial,sans-serif;direction:rtl;text-align:right} .head{display:flex;align-items:center;justify-content:space-between;margin-bottom:8px;font-weight:bold} button{all:revert;box-sizing:border-box;cursor:pointer;background:white;color:#163e4d;padding:7px 12px;border:1px solid #c7e5e3;border-radius:5px;font:14px Tahoma,Arial,sans-serif;margin:8px 0 0 8px} button:hover{background:#d9f1ef} .close{margin:0;padding:4px 10px;font-size:19px;line-height:1.2} .status{overflow-wrap:anywhere;white-space:normal}';
 const box=document.createElement('div');box.className='box';const head=document.createElement('div');head.className='head';const name=document.createElement('span');name.textContent='ChatGPT Backup';const x=document.createElement('button');x.type='button';x.className='close';x.id='cgpb-close';x.textContent='×';x.title='بستن (Esc)';x.setAttribute('aria-label','بستن اعلان');head.append(name,x);
 const panel=document.createElement('div');box.append(head,panel);root.append(style,box);
 let timer=null,closed=false;
 function key(e){if(e.key==='Escape'){e.preventDefault();e.stopImmediatePropagation();close()}}
 function close(){if(closed)return;closed=true;clearTimeout(timer);document.removeEventListener('keydown',key,true);host.remove();onClose()}
 function autoClose(){clearTimeout(timer);timer=setTimeout(close,2500)}
 x.onclick=close;document.addEventListener('keydown',key,true);document.body.append(host);
 return {host,panel,close,autoClose}
}"""
BODY=r"""
const cid=location.pathname.match(/\/c\/([^/?#]+)/);
if(location.origin!=='https://chatgpt.com'||!cid){alert('ابتدا یک گفتگوی ذخیره‌شده در chatgpt.com باز کنید.');return}
const panelId='cgpb-local-capture';
if(document.getElementById(panelId)){alert('عملیات ذخیره قبلی باز است.');return}
let stopped=false;
const toast=makeToast(panelId,()=>{stopped=true}),panel=toast.panel;
const status=document.createElement('div');status.className='status';status.id='cgpb-status';status.textContent='آماده‌سازی آرشیو محلی (1.1.6)...';
const cancel=document.createElement('button');cancel.type='button';cancel.textContent='لغو';cancel.onclick=toast.close;
panel.append(status,cancel);
const pause=ms=>new Promise(r=>setTimeout(r,ms)), messages=new Map(), assets=new Map(), warnings=new Set();
let totalBytes=0, fallback=false, complete=true;
const MAX_TOTAL=100*1024*1024, MAX_ONE=25*1024*1024;
const getAsset=async(a,img)=>{
  if(stopped)return null;
  let cacheKey=(img?'image:':'file:')+a.src;
  if(!assets.has(cacheKey)){
    const r=await fetchAsset({src:a.src,maxBytes:MAX_ONE});
    if(!r.data){warnings.add('Unavailable asset: '+a.name+' ('+(r.error||'fetch failed')+')');return null}
    const m=/^data:([^;,]+)(?:;[^;,]+)*;base64,([A-Za-z0-9+/=]+)$/.exec(r.data);
    if(!m){warnings.add('Unsupported asset: '+a.name);return null}
    const mime=m[1].toLowerCase(),data=m[2];
    if(img&&!/^image\/(png|jpeg|gif|webp|bmp|avif)$/.test(mime)){warnings.add('Unsupported image: '+a.name);return null}
    if(!img&&['text/html','application/json'].includes(mime)){warnings.add('File link did not return a file: '+a.name);return null}
    const size=Math.floor(data.length*3/4)-(data.endsWith('==')?2:data.endsWith('=')?1:0);
    if(size<0||totalBytes+size>MAX_TOTAL){warnings.add('Total asset limit reached: '+a.name);return null}
    const bytes=Uint8Array.from(atob(data),c=>c.charCodeAt(0));
    const hash=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes))).map(x=>x.toString(16).padStart(2,'0')).join('');
    assets.set(cacheKey,{hash,mime,data,size});totalBytes+=size;
  }
  const {hash,mime,size}=assets.get(cacheKey);return {hash,mime,size,name:a.name,source:img?a.key:null}
};
const fingerprint=async(s)=>Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',new TextEncoder().encode(s)))).map(x=>x.toString(16).padStart(2,'0')).join('');
async function scan(pass){
 let last='',stable=0,topLast='',order=[],seen=new Set(),bottom=false,top=false;
 for(let i=0;i<8;i++){if(stopped)return {order,bottom};scroll({action:'top',step:0.55});await pause(300);const s=JSON.stringify(scroll({action:'read',step:0.55}));if(s===topLast){top=scroll({action:'read',step:0.55}).y<=5;break}topLast=s}
 for(let i=0;i<1800;i++){
   if(stopped)return {order,bottom,top};
   if(location.pathname.match(/\/c\/([^/?#]+)/)?.[1]!==cid[1])throw Error('گفتگو در حین ذخیره تغییر کرد.');
   const snapshot=await snap();
   for(const n of snapshot){
     let id=n.id;
     if(!id){fallback=true;id='fingerprint-'+await fingerprint(n.role+n.text)}
     if(!seen.has(id)){seen.add(id);order.push(id)}
     const old=messages.get(id);
     if(old&&old.text===n.text&&old.html===n.html)continue;
     const found=[];
     for(const a of n.images){const v=await getAsset(a,true);if(v)found.push(v)}
     for(const a of n.links){const v=await getAsset(a,false);if(v)found.push(v)}
     messages.set(id,{id,role:n.role,text:n.text,html:n.html,assets:found})
   }
   const s=scroll({action:'read',step:0.55}),cur=JSON.stringify(s);
   status.textContent='پیمایش '+pass+' از ۲ | '+messages.size+' پیام بازیابی‌شده';
   if(s.y+s.v>=s.h-5&&cur===last)stable++;else stable=0;
   if(stable>=5){bottom=true;break}
   last=cur;scroll({action:'down',step:0.55});await pause(s.y+s.v>=s.h-5?350:200)
 }
 return {order,bottom,top};
}
try{
 // React may mount the message list after the conversation route is visible.
 for(let i=0;i<25;i++){if(stopped)return;if((await snap()).length)break;status.textContent='در انتظار بارگذاری پیام‌ها...';await pause(400)}
 const first=await scan(1);if(stopped)return;
 const second=await scan(2);if(stopped)return;
 complete=first.top&&second.top&&first.bottom&&second.bottom;
 if(!complete)warnings.add('Scroll scan did not confirm the end; capture may be incomplete.');
 if(fallback)warnings.add('Some messages had no stable ID; repeated identical messages may be merged.');
 const same=JSON.stringify(first.order)===JSON.stringify(second.order);
 if(!same)warnings.add('Two passes observed different message sets or order; verify the archived conversation.');
 const ordered=second.order.slice(), indexed=new Set(ordered);
 // Insert messages observed only during the first pass before the next known neighbor.
 for(let i=0;i<first.order.length;i++){
   const id=first.order[i];if(indexed.has(id))continue;
   const next=first.order.slice(i+1).find(x=>indexed.has(x));
   if(next)ordered.splice(ordered.indexOf(next),0,id);else ordered.push(id);
   indexed.add(id);
 }
 if(!ordered.length)throw Error('هیچ پیام قابل شناسایی یافت نشد. گزارش تشخیصی را دانلود کنید.');
 warnings.add('Browser scan covers displayed messages only. The server total, collapsed branches and inaccessible attachments cannot be verified.');
 const payload={format:'cgpb-browser-capture-v1',id:cid[1],title:document.title||'ChatGPT',observed_count:ordered.length,passes_agree:same,scroll_complete:complete,warnings:[...warnings],assets:Object.fromEntries([...assets.values()].map(a=>[a.hash,a])),messages:ordered.map(id=>messages.get(id))};
 status.textContent=ordered.length+' پیام آماده است؛ '+ordered.filter(id=>messages.get(id).role==='user').length+' سؤال، '+ordered.filter(id=>messages.get(id).role==='assistant').length+' پاسخ. برای ذخیره فایل کلیک کنید.'+(same&&complete?'':' (هشدار: کامل بودن پیمایش تأیید نشد)');
 cancel.textContent='بستن';
 const download=document.createElement('button');download.id='cgpb-download';download.type='button';download.textContent='دانلود فایل آرشیو';download.style.cssText=cancel.style.cssText+';background:#c7e5e3;font-weight:bold';
 download.onclick=()=>{const blob=new Blob([JSON.stringify(payload)],{type:'application/json'}),url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download='ChatGPT-Capture-'+cid[1]+'.json';document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),60000);status.textContent='درخواست دانلود JSON ارسال شد. فایل را در نرم‌افزار Import کنید.';download.disabled=true;toast.autoClose()};
 panel.append(download)
}catch(e){
 status.textContent='خطا: '+String(e.message||e);cancel.textContent='بستن';
 const diagnostic=document.createElement('button');diagnostic.id='cgpb-diagnostic';diagnostic.type='button';diagnostic.textContent='دانلود گزارش تشخیصی';diagnostic.style.cssText=cancel.style.cssText+';background:#c7e5e3';
 diagnostic.onclick=()=>{const info={...diag(),version:'1.1.6',observedMessages:messages.size};const blob=new Blob([JSON.stringify(info,null,2)],{type:'application/json'}),url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download='ChatGPT-Layout-Diagnostic.json';document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),60000);status.textContent='درخواست دانلود گزارش تشخیصی ارسال شد.';diagnostic.disabled=true;toast.autoClose()};
 panel.append(diagnostic);
 const point=document.createElement('button');point.type='button';point.textContent='تشخیص با کلیک روی متن پیام';point.style.cssText=cancel.style.cssText;
 point.onclick=()=>{toast.close();pointDiag()};panel.append(point)
}
"""


# Diagnostic is separate from capture: the user points to the actual question
# and answer, not the sidebar. Never copy text, attribute values, IDs or URLs.
POINT_DIAG=r"""() => {
 if(document.getElementById('cgpb-point-diagnostic'))return;
 const toast=makeToast('cgpb-point-diagnostic',()=>document.removeEventListener('click',pick,true));
 const panel=toast.panel;
 const info=document.createElement('div'),cancel=document.createElement('button');
 info.className='status';info.textContent='روی متن یکی از سوال‌های خودتان در صفحه کلیک کنید (نه لینک یا دکمه).';
 cancel.textContent='لغو';panel.append(info,cancel);
 const samples=[];
 function shape(e) {
   return {tag:e.localName,attrs:e.getAttributeNames().sort(),children:e.children.length,
     directTags:[...new Set([...e.children].map(c=>c.localName))].slice(0,30),
     siblings:e.parentElement?.children.length||0,
     scrollable:e.scrollHeight>e.clientHeight+30&&['auto','scroll','overlay'].includes(getComputedStyle(e).overflowY)};
 }
 cancel.onclick=toast.close;
 function pick(ev) {
   if(ev.composedPath().includes(toast.host))return;
   const node=ev.composedPath().find(e=>e instanceof Element);
   if(!node||node.closest('button,input,textarea,nav,aside,[contenteditable="true"]'))return;
   ev.preventDefault();ev.stopImmediatePropagation();
   const trail=[];let e=node;
   while(e&&trail.length<25){trail.push(shape(e));e=e.parentElement||e.getRootNode()?.host||null}
   samples.push({kind:samples.length?'answer':'question',trail});
   if(samples.length===1){info.textContent='حالا روی متن یکی از پاسخ‌های ChatGPT کلیک کنید.';return}
   document.removeEventListener('click',pick,true);
   const report={format:'cgpb-point-diagnostic-v1',version:'1.1.6',samples,
       frames:document.querySelectorAll('iframe').length,
       openShadowHosts:[...document.querySelectorAll('*')].filter(e=>e.shadowRoot).length};
   info.textContent='آماده دانلود گزارش ساختاری بدون متن مکالمه.';
   cancel.textContent='بستن';
   const b=document.createElement('button');b.type='button';b.textContent='دانلود گزارش ساختار';
   b.onclick=()=>{const u=URL.createObjectURL(new Blob([JSON.stringify(report,null,2)],{type:'application/json'}));const a=document.createElement('a');a.href=u;a.download='ChatGPT-Point-Diagnostic.json';a.click();setTimeout(()=>URL.revokeObjectURL(u),60000);info.textContent='درخواست دانلود گزارش ارسال شد.';b.disabled=true;toast.autoClose()};
   panel.append(b);
 }
 document.addEventListener('click',pick,true);
}"""
def point_bookmarklet():
    return "javascript:"+quote("void (()=>{const makeToast="+TOAST+";("+POINT_DIAG+")()})()",safe="")

def bookmarklet():
    source="void (async()=>{const makeToast="+TOAST+";const snap="+SNAP+";const scroll="+SCROLL+";const fetchAsset="+FETCH+";const diag="+DIAGNOSTIC+";const pointDiag="+POINT_DIAG+";"+BODY+"})()"
    return "javascript:"+quote(source,safe="")

def write_bookmark_guide(path):
    path=Path(path)
    url=bookmarklet();diagnostic_url=point_bookmarklet()
    document=f"""<!doctype html><html lang="fa" dir="rtl"><meta charset="utf-8"><title>ChatGPT Professional Backup — Default Browser</title>
<style>body{{font:16px/1.9 Tahoma,Arial;background:#edf3f5;color:#163e4d;margin:0}}main{{max-width:780px;margin:50px auto;background:white;padding:35px;border-radius:15px;box-shadow:0 8px 40px #17354314}}a.bookmark{{display:inline-block;background:#163e4d;color:white;padding:13px 22px;text-decoration:none;border-radius:8px;font-weight:bold;cursor:grab}}textarea{{width:100%;height:90px;direction:ltr;box-sizing:border-box}}button{{padding:8px 16px}}.note{{background:#fff4db;padding:12px;border-radius:8px}}</style>
<main><h1>آرشیو از پروفایل اصلی مرورگر</h1><p>بدون نصب اکستنشن. فقط یک بار نشانک را اضافه کنید.</p>
<ol><li>در Chrome با Ctrl+Shift+B نوار Bookmarks را نمایش دهید.</li><li>دکمه زیر را با ماوس روی نوار Bookmarks بکشید (روی آن کلیک نکنید).</li></ol>
<p><a class="bookmark" id="bookmark" draggable="true" href="{esc(url)}">ذخیره گفتگوی ChatGPT (1.1.6)</a></p>
<p>اگر کشیدن دکمه کار نکرد: نشانک جدید بسازید، URL زیر را کامل کپی و در قسمت URL نشانک وارد کنید.</p><textarea id="code" readonly>{esc(url)}</textarea><button onclick="let t=document.getElementById('code');t.focus();t.select();document.execCommand('copy')">کپی آدرس نشانک</button>
<ol start="3"><li>در همان پروفایل اصلی خود، ChatGPT و گفتگوی موردنظر را باز کنید.</li><li>پس از پایان پاسخ، نشانک ذخیره گفتگو را بزنید و به مرورگر دست نزنید تا هر دو پیمایش تمام شوند.</li><li>در صفحه روی «دانلود فایل آرشیو» بزنید. فایل ChatGPT-Capture-....json را از طریق Import در برنامه باز کنید. اعلان بعد از درخواست دانلود خودکار بسته می‌شود؛ با × یا Esc هم می‌توانید آن را ببندید.</li></ol>
<h2>اگر پیام‌ها شناخته نمی‌شوند</h2><p>این نشانک تشخیصی جداگانه را به نوار نشانک‌ها بکشید. در صفحه گفتگو اجرا کنید، روی متن یک سؤال و سپس روی متن یک پاسخ کلیک کنید و گزارش ساختاری را دانلود کنید. گزارش هیچ‌یک از متن‌ها یا مقادیر صفات را ذخیره نمی‌کند.</p><p><a class="bookmark" draggable="true" href="{esc(diagnostic_url)}">تشخیص ساختار پیام‌ها</a></p><p class="note">نسخه 1.1.6: اگر نشانک قبلی را دارید ابتدا آن را حذف کرده و همین نشانک جدید را جایگزین کنید. در صورت خطای عدم شناسایی پیام، «دانلود گزارش تشخیصی» را بزنید؛ گزارش فقط شمارش ساختار عناصر را دارد و هیچ متن گفتگو یا شناسه حسابی ندارد.</p><p class="note">نشانک تنها محتوای قابل مشاهده گفتگو را می‌خواند، فایل را محلی دانلود می‌کند و اطلاعاتی را به سرور آرشیو ارسال نمی‌کند. تعداد کل پیام‌های سمت سرور و شاخه‌های مخفی قابل تأیید نیستند.</p></main></html>"""
    write_atomic(path,document.encode("utf-8"))
    return path

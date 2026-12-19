"""User-activated, no-extension capture for the existing default browser profile."""
from __future__ import annotations
from urllib.parse import quote
from pathlib import Path
from browser import SNAP, SCROLL, FETCH, DIAGNOSTIC
from core import esc, write_atomic

# No cookies, credentials, private API calls, remote debugger, local server or uploads.
# The same DOM selectors and asset restrictions as the automatic capture are used.
BODY=r"""
const cid=location.pathname.match(/\/c\/([^/?#]+)/);
if(location.origin!=='https://chatgpt.com'||!cid){alert('ابتدا یک گفتگوی ذخیره‌شده در chatgpt.com باز کنید.');return}
const panelId='cgpb-local-capture';
if(document.getElementById(panelId)){alert('عملیات ذخیره قبلی باز است.');return}
let stopped=false;
const panel=document.createElement('div');panel.id=panelId;
panel.style.cssText='position:fixed;bottom:18px;right:18px;z-index:2147483647;width:315px;max-width:90vw;background:#163e4d;color:white;padding:16px;border:1px solid #65aaa5;border-radius:12px;box-shadow:0 6px 25px #0005;font:14px/1.6 Tahoma,Arial,sans-serif;direction:rtl';
const status=document.createElement('div');status.id='cgpb-status';status.textContent='آماده‌سازی آرشیو محلی (1.1.1)...';
const cancel=document.createElement('button');cancel.type='button';cancel.textContent='لغو';cancel.style.cssText='padding:7px 14px;margin:9px 0 0 8px;background:#fff;color:#163e4d;border:0;border-radius:5px;cursor:pointer';cancel.onclick=()=>{stopped=true;panel.remove()};
panel.append(status,cancel);document.body.append(panel);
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
 let last='',stable=0,topLast='',order=[],seen=new Set(),bottom=false;
 for(let i=0;i<8;i++){if(stopped)return {order,bottom};scroll({action:'top',step:0.55});await pause(300);const s=JSON.stringify(scroll({action:'read',step:0.55}));if(s===topLast)break;topLast=s}
 for(let i=0;i<1800;i++){
   if(stopped)return {order,bottom};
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
 return {order,bottom};
}
try{
 // React may mount the message list after the conversation route is visible.
 for(let i=0;i<25;i++){if(stopped)return;if((await snap()).length)break;status.textContent='در انتظار بارگذاری پیام‌ها...';await pause(400)}
 const first=await scan(1);if(stopped)return;
 const second=await scan(2);if(stopped)return;
 complete=first.bottom&&second.bottom;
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
 status.textContent=ordered.length+' پیام آماده است؛ برای ذخیره فایل کلیک کنید.'+(same?'':' (هشدار: دو پیمایش متفاوت بودند)');
 cancel.textContent='بستن';
 const download=document.createElement('button');download.id='cgpb-download';download.type='button';download.textContent='دانلود فایل آرشیو';download.style.cssText=cancel.style.cssText+';background:#c7e5e3;font-weight:bold';
 download.onclick=()=>{const blob=new Blob([JSON.stringify(payload)],{type:'application/json'}),url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download='ChatGPT-Capture-'+cid[1]+'.json';document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),60000);status.textContent='فایل JSON دانلود شد. آن را در نرم‌افزار Import کنید.'};
 panel.append(download)
}catch(e){
 status.textContent='خطا: '+String(e.message||e);cancel.textContent='بستن';
 const diagnostic=document.createElement('button');diagnostic.id='cgpb-diagnostic';diagnostic.type='button';diagnostic.textContent='دانلود گزارش تشخیصی';diagnostic.style.cssText=cancel.style.cssText+';background:#c7e5e3';
 diagnostic.onclick=()=>{const info={...diag(),version:'1.1.1',observedMessages:messages.size};const blob=new Blob([JSON.stringify(info,null,2)],{type:'application/json'}),url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download='ChatGPT-Layout-Diagnostic.json';document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),60000);status.textContent='گزارش تشخیصی بدون متن گفتگو دانلود شد.'};
 panel.append(diagnostic)
}
"""

def bookmarklet():
    source="void (async()=>{const snap="+SNAP+";const scroll="+SCROLL+";const fetchAsset="+FETCH+";const diag="+DIAGNOSTIC+";"+BODY+"})()"
    return "javascript:"+quote(source,safe="")

def write_bookmark_guide(path):
    path=Path(path)
    url=bookmarklet()
    document=f"""<!doctype html><html lang="fa" dir="rtl"><meta charset="utf-8"><title>ChatGPT Professional Backup — Default Browser</title>
<style>body{{font:16px/1.9 Tahoma,Arial;background:#edf3f5;color:#163e4d;margin:0}}main{{max-width:780px;margin:50px auto;background:white;padding:35px;border-radius:15px;box-shadow:0 8px 40px #17354314}}a.bookmark{{display:inline-block;background:#163e4d;color:white;padding:13px 22px;text-decoration:none;border-radius:8px;font-weight:bold;cursor:grab}}textarea{{width:100%;height:90px;direction:ltr;box-sizing:border-box}}button{{padding:8px 16px}}.note{{background:#fff4db;padding:12px;border-radius:8px}}</style>
<main><h1>آرشیو از پروفایل اصلی مرورگر</h1><p>بدون نصب اکستنشن. فقط یک بار نشانک را اضافه کنید.</p>
<ol><li>در Chrome با Ctrl+Shift+B نوار Bookmarks را نمایش دهید.</li><li>دکمه زیر را با ماوس روی نوار Bookmarks بکشید (روی آن کلیک نکنید).</li></ol>
<p><a class="bookmark" id="bookmark" draggable="true" href="{esc(url)}">ذخیره گفتگوی ChatGPT</a></p>
<p>اگر کشیدن دکمه کار نکرد: نشانک جدید بسازید، URL زیر را کامل کپی و در قسمت URL نشانک وارد کنید.</p><textarea id="code" readonly>{esc(url)}</textarea><button onclick="let t=document.getElementById('code');t.focus();t.select();document.execCommand('copy')">کپی آدرس نشانک</button>
<ol start="3"><li>در همان پروفایل اصلی خود، ChatGPT و گفتگوی موردنظر را باز کنید.</li><li>پس از پایان پاسخ، نشانک ذخیره گفتگو را بزنید و به مرورگر دست نزنید تا هر دو پیمایش تمام شوند.</li><li>در صفحه روی «دانلود فایل آرشیو» بزنید. فایل ChatGPT-Capture-....json را از طریق Import در برنامه باز کنید.</li></ol>
<p class="note">نسخه 1.1.1: اگر نشانک قبلی را دارید ابتدا آن را حذف کرده و همین نشانک جدید را جایگزین کنید. در صورت خطای عدم شناسایی پیام، «دانلود گزارش تشخیصی» را بزنید؛ گزارش فقط شمارش ساختار عناصر را دارد و هیچ متن گفتگو یا شناسه حسابی ندارد.</p><p class="note">نشانک تنها محتوای قابل مشاهده گفتگو را می‌خواند، فایل را محلی دانلود می‌کند و اطلاعاتی را به سرور آرشیو ارسال نمی‌کند. تعداد کل پیام‌های سمت سرور و شاخه‌های مخفی قابل تأیید نیستند.</p></main></html>"""
    write_atomic(path,document.encode("utf-8"))
    return path

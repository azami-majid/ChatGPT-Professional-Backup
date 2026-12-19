"""Portable desktop user interface. All archive processing happens locally."""
from __future__ import annotations
import json, os, queue, shutil, sys, threading, time, webbrowser
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from core import Archive, VERSION, import_export, render, export_zip, encode, write_atomic, safe_name
from browser import capture, export_pdf, start_context, is_chat
from manual import write_bookmark_guide, bookmarklet

def open_system_browser(url):
    # Windows ShellExecute uses the user's normal browser association; no
    # automation arguments, alternate profile, or default-browser override.
    if os.name=="nt":
        os.startfile(url)
    elif not webbrowser.open(url):
        raise RuntimeError("Could not open the default browser")
    
BASE=Path(sys.executable if getattr(sys,"frozen",False) else __file__).resolve().parent
class App(tk.Tk):
    def __init__(self):
        super().__init__();self.title("ChatGPT Professional Backup | "+VERSION);self.geometry("1130x730");self.minsize(890,575)
        self.configure(bg="#edf3f5");self.q=queue.Queue();self.busy=False;self.event=threading.Event();self.cancel=threading.Event();self.records=[];self.visible=[];self.capture_ready=False
        self.archive=Archive(BASE/"Archive")
        style=ttk.Style(self);style.theme_use("clam");style.configure("TButton",padding=8,font=("Tahoma",10));style.configure("Treeview",rowheight=31,font=("Tahoma",10));style.configure("Treeview.Heading",font=("Tahoma",10,"bold"));style.configure("TFrame",background="#edf3f5");style.configure("TLabel",background="#edf3f5",foreground="#173543")
        header=tk.Frame(self,bg="#163e4d",padx=20,pady=14);header.pack(fill="x")
        tk.Label(header,text="ChatGPT Professional Backup",font=("Segoe UI",22,"bold"),bg="#163e4d",fg="white").pack(anchor="w")
        tk.Label(header,text="آرشیو محلی مکالمات  |  Portable • Local • Offline",font=("Tahoma",11),bg="#163e4d",fg="#c7e5e3").pack(anchor="w")
        bar=ttk.Frame(self,padding=(14,10));bar.pack(fill="x")
        self.buttons=[]
        for txt,fn in [("باز کردن ChatGPT (مرورگر اصلی)",self.open_default),("Import ZIP / JSON",self.import_file),("انتخاب پوشه آرشیو",self.change_folder),("باز کردن پوشه",self.open_folder)]:
            b=ttk.Button(bar,text=txt,command=fn);b.pack(side="left",padx=3);self.buttons.append(b)
        self.capture_btn=ttk.Button(bar,text="ذخیره گفتگوی باز",command=self.request_capture,state="disabled");self.capture_btn.pack(side="left",padx=3)
        self.stop_btn=ttk.Button(bar,text="لغو انتظار",command=self.cancel_capture,state="disabled");self.stop_btn.pack(side="left",padx=3)
        browserbar=ttk.Frame(self,padding=(15,0,15,7));browserbar.pack(fill="x")
        ttk.Label(browserbar,text="حالت خودکار اختیاری:").pack(side="left",padx=(0,8))
        self.browser_choice=tk.StringVar(value="Google Chrome")
        self.browser_select=ttk.Combobox(browserbar,textvariable=self.browser_choice,values=("Google Chrome","Microsoft Edge"),state="readonly",width=20)
        self.browser_select.pack(side="left")
        b=ttk.Button(browserbar,text="باز کردن پروفایل اختصاصی (خودکار)",command=self.open_chat)
        b.pack(side="left",padx=8);self.buttons.append(b)
        ttk.Label(browserbar,text="نشست جداگانه").pack(side="left",padx=4)
        manualbar=ttk.Frame(self,padding=(15,0,15,7));manualbar.pack(fill="x")
        ttk.Label(manualbar,text="حالت پروفایل اصلی:").pack(side="left",padx=(0,8))
        for txt,fn in [("راهنما و نصب نشانک",self.install_bookmark),("کپی نشانک",self.copy_bookmark),("وارد کردن فایل ذخیره‌شده",self.import_file)]:
            b=ttk.Button(manualbar,text=txt,command=fn);b.pack(side="left",padx=3);self.buttons.append(b)
        self.folder=tk.StringVar(value=str(self.archive.root));ttk.Label(self,textvariable=self.folder,padding=(18,1)).pack(fill="x")
        searchbar=ttk.Frame(self,padding=(15,5));searchbar.pack(fill="x");ttk.Label(searchbar,text="جستجو در عنوان و متن:").pack(side="left")
        self.query=tk.StringVar();entry=ttk.Entry(searchbar,textvariable=self.query,font=("Tahoma",11));entry.pack(side="left",fill="x",expand=True,padx=10);self.query.trace_add("write",lambda *a:self.filter())
        self.count=tk.StringVar();ttk.Label(searchbar,textvariable=self.count).pack(side="right")
        body=ttk.Panedwindow(self,orient="horizontal");body.pack(fill="both",expand=True,padx=15,pady=5)
        left=ttk.Frame(body);right=ttk.Frame(body);body.add(left,weight=3);body.add(right,weight=2)
        self.tree=ttk.Treeview(left,columns=("name","count","source"),show="headings",selectmode="browse")
        for col,txt,w in [("name","Conversation / گفتگو",300),("count","پیام",65),("source","Source",125)]:self.tree.heading(col,text=txt);self.tree.column(col,width=w,anchor="w")
        ys=ttk.Scrollbar(left,orient="vertical",command=self.tree.yview);self.tree.configure(yscrollcommand=ys.set);ys.pack(side="right",fill="y");self.tree.pack(fill="both",expand=True)
        self.tree.bind("<<TreeviewSelect>>",self.show_details);self.tree.bind("<Double-1>",lambda e:self.preview())
        self.details=tk.Text(right,wrap="word",font=("Tahoma",11),padx=12,pady=10,bg="white",fg="#173543",relief="flat");self.details.pack(fill="both",expand=True)
        self.details.tag_configure("rtl",justify="right");self.details.configure(state="disabled")
        actions=ttk.Frame(self,padding=(15,7));actions.pack(fill="x")
        for txt,fn in [("نمایش HTML",self.preview),("HTML",lambda:self.export("html")),("PDF",lambda:self.export("pdf")),("JSON",lambda:self.export("json")),("ZIP",lambda:self.export("zip")),("اعتبارسنجی",self.verify)]:
            b=ttk.Button(actions,text=txt,command=fn);b.pack(side="left",padx=3);self.buttons.append(b)
        self.status=tk.StringVar(value="آماده");ttk.Label(self,textvariable=self.status,padding=(15,8),wraplength=1050).pack(fill="x")
        self.protocol("WM_DELETE_WINDOW",self.close);self.refresh();self.after(100,self.poll)
    def log(self,s):self.q.put(("status",str(s)))
    def job(self,f):
        if self.busy:return
        self.busy=True
        for b in self.buttons:b.config(state="disabled")
        self.browser_select.config(state="disabled")
        def run():
            try:self.q.put(("done",f()))
            except Exception as e:self.q.put(("error",str(e)))
        threading.Thread(target=run,daemon=True).start()
    def poll(self):
        try:
            while True:
                k,v=self.q.get_nowait()
                if k=="status":self.status.set(v)
                elif k=="ready":
                    self.capture_ready=True;self.capture_btn.config(state="normal");self.stop_btn.config(state="normal");self.status.set(v)
                elif k=="capturing":
                    self.capture_btn.config(state="disabled");self.stop_btn.config(state="disabled");self.capture_ready=False;self.status.set(v)
                elif k in ("done","error"):
                    self.busy=False;self.capture_ready=False;self.capture_btn.config(state="disabled");self.stop_btn.config(state="disabled")
                    for b in self.buttons:b.config(state="normal")
                    self.browser_select.config(state="readonly")
                    self.refresh();self.status.set(v or "آماده")
                    if k=="error":messagebox.showerror("خطا",v)
        except queue.Empty:pass
        self.after(100,self.poll)
    def refresh(self):
        try:self.records=sorted(self.archive.records(),key=lambda x:x["title"].casefold());self.filter()
        except Exception as e:self.status.set(str(e))
    def filter(self):
        q=self.query.get().casefold().strip();self.tree.delete(*self.tree.get_children());self.visible=[]
        for r in self.records:
            if q and q not in r["title"].casefold() and not any(q in m.get("text","").casefold() for m in r["messages"]):continue
            i=len(self.visible);self.visible.append(r);self.tree.insert("", "end",iid=str(i),values=(r["title"],len(r["messages"]),r["source"]))
        self.count.set(f"{len(self.visible)} / {len(self.records)}")
        if self.visible:self.tree.selection_set("0")
        else:self.set_details("هیچ گفتگویی یافت نشد.")
    def selected(self):
        s=self.tree.selection()
        return self.visible[int(s[0])] if s else None
    def set_details(self,s):
        self.details.config(state="normal");self.details.delete("1.0","end");self.details.insert("1.0",s,"rtl");self.details.config(state="disabled")
    def show_details(self,*args):
        r=self.selected()
        if not r:return
        self.set_details(r["title"]+"\n\n"+f"تعداد پیام: {len(r['messages'])}\nمنبع: {r['source']}\nوضعیت: {r['status']}\n\n"+"\n".join(r.get("warnings",[]))+"\n\n"+"\n\n".join(m.get("text","")[:350] for m in r["messages"][:5]))
    def import_file(self):
        p=filedialog.askopenfilename(filetypes=[("ChatGPT export","*.zip *.json"),("All files","*.*")])
        if not p:return
        def run():
            c,e=import_export(p,self.archive,self.log)
            return "Import: "+str(c)+(" | "+ "; ".join(e[:5]) if e else "")
        self.job(run)
    def install_bookmark(self):
        try:
            path=write_bookmark_guide(BASE/"Install-Backup-Bookmark.html")
            open_system_browser(path.as_uri())
            self.status.set("نشانک را یک بار به Bookmarks مرورگر اصلی اضافه کنید.")
        except Exception as e:messagebox.showerror("خطا",str(e))
    def copy_bookmark(self):
        self.clipboard_clear();self.clipboard_append(bookmarklet())
        self.status.set("آدرس نشانک کپی شد. در Chrome یک Bookmark ایجاد و URL آن را جایگزین کنید.")
    def open_default(self):
        try:
            open_system_browser("https://chatgpt.com/")
            self.status.set("در مرورگر اصلی گفتگو را باز و نشانک ذخیره را اجرا کنید؛ سپس فایل JSON را Import کنید.")
        except Exception as e:messagebox.showerror("خطا",str(e))
    def open_chat(self):
        if self.busy:return
        choice=self.browser_choice.get()
        if not messagebox.askyesno("پروفایل اختصاصی", "این حالت "+choice+" را با نشست جداگانه باز می‌کند. برای استفاده از حساب فعلی، دکمه مرورگر اصلی را بزنید. ادامه می‌دهید؟"):return
        self.event.clear();self.cancel.clear()
        # Preserve the previous Edge login/profile; Chrome gets a separate profile.
        profile=BASE/("BrowserProfile-Chrome" if choice=="Google Chrome" else "BrowserProfile")
        self.status.set("در حال باز کردن "+choice+" ...")
        def run():
            from playwright.sync_api import sync_playwright
            with sync_playwright() as p:
                ctx=start_context(p,profile,choice)
                try:
                    page=ctx.pages[0] if ctx.pages else ctx.new_page()
                    page.goto("https://chatgpt.com/",wait_until="domcontentloaded",timeout=60000)
                    self.q.put(("ready","در مرورگر وارد حساب شوید، گفتگوی موردنظر را باز کنید و سپس دکمه ذخیره را بزنید."))
                    while not self.event.is_set():
                        if self.cancel.is_set():return "لغو شد"
                        if not ctx.pages:return "مرورگر بسته شد"
                        ctx.pages[0].wait_for_timeout(250)
                    pages=[p for p in ctx.pages if is_chat(p.url)]
                    if not pages:raise ValueError("ابتدا یک گفتگوی ذخیره‌شده را در مرورگر باز کنید.")
                    if len(pages)>1:raise ValueError("برای جلوگیری از ذخیره اشتباه، فقط یک تب گفتگوی ChatGPT باز بماند.")
                    self.q.put(("capturing","در حال پیمایش و ذخیره گفتگو؛ مرورگر را دستکاری نکنید."))
                    r=capture(pages[0],self.archive,self.log)
                    self.archive.save(r);return f"ذخیره شد: {len(r['messages'])} پیام | تعداد کل سرور تأیید نشده"
                finally:ctx.close()
        self.job(run)
    def request_capture(self):
        self.capture_btn.config(state="disabled");self.stop_btn.config(state="disabled");self.event.set()
    def cancel_capture(self):self.cancel.set()
    def change_folder(self):
        p=filedialog.askdirectory(initialdir=str(self.archive.root))
        if p:self.archive=Archive(p);self.folder.set(str(self.archive.root));self.refresh()
    def open_folder(self):
        if os.name=="nt":os.startfile(str(self.archive.root))
        else:webbrowser.open(self.archive.root.as_uri())
    def preview(self):
        if self.busy:return
        r=self.selected()
        if not r:return
        def run():
            p=render(r,self.archive,self.archive.root/"view"/(self.archive.path(r["id"]).stem+".html"));webbrowser.open(p.as_uri());return "HTML آماده است"
        self.job(run)
    def export(self,fmt):
        r=self.selected()
        if not r:return
        p=filedialog.asksaveasfilename(defaultextension="."+fmt,initialfile=safe_name(r["title"])+"."+fmt,filetypes=[(fmt.upper(),"*."+fmt)])
        if not p:return
        def run():
            if fmt=="html":render(r,self.archive,p)
            elif fmt=="json":write_atomic(Path(p),encode(r))
            elif fmt=="zip":export_zip(r,self.archive,p)
            elif fmt=="pdf":export_pdf(r,self.archive,p)
            return "Export saved: "+p
        self.job(run)
    def verify(self):
        r=self.selected()
        if not r:return
        def run():
            issues=self.archive.validate(r)
            return "Structural / SHA-256: "+("FAIL: "+"; ".join(issues) if issues else "PASS")+f" | {r['status']} | warnings: {len(r.get('warnings',[]))}"
        self.job(run)
    def close(self):
        if self.busy:
            if self.capture_ready:self.cancel.set();self.after(800,self.close);return
            messagebox.showwarning("در حال اجرا","لطفاً تا پایان عملیات صبر کنید.");return
        self.destroy()
def smoke_test(report):
    import tempfile, traceback
    result={"version":VERSION,"frozen":bool(getattr(sys,"frozen",False)),"status":"FAIL"}
    try:
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); a=Archive(root/"archive")
            r={"id":"smoke","title":"آزمایش", "source":"fixture","status":"export-branch","expected_count":2,"warnings":[],"messages":[{"id":"u","role":"user","text":"سلام SmokeStart","assets":[]},{"id":"a","role":"assistant","text":"SmokeEnd","assets":[]}]}
            assert a.save(r)=="saved"
            assert not a.validate(r)
            h=render(r,a,root/"smoke.html")
            assert "SmokeEnd" in h.read_text(encoding="utf-8")
            pdf=export_pdf(r,a,root/"smoke.pdf")
            assert pdf.read_bytes().startswith(b"%PDF")
            result["pdf"]="PASS"
            guide=write_bookmark_guide(root/"bookmark.html")
            assert "javascript:" in guide.read_text(encoding="utf-8")
            result["bookmark_guide"]="PASS"
            if os.name=="nt":
                from playwright.sync_api import sync_playwright
                with sync_playwright() as p:
                    for choice in ("Google Chrome","Microsoft Edge"):
                        ctx=start_context(p,root/("chrome" if choice=="Google Chrome" else "edge"),choice,headless=True)
                        try:
                            page=ctx.pages[0] if ctx.pages else ctx.new_page()
                            page.set_content("<title>Browser smoke test</title>")
                            assert page.title()=="Browser smoke test"
                            ua=page.evaluate("navigator.userAgent")
                            assert ("Edg/" in ua) == (choice=="Microsoft Edge"),ua
                            result[choice]="PASS"
                        finally:ctx.close()
            gui=tk.Tk();gui.withdraw();gui.update_idletasks();gui.destroy()
            result["tk"]="PASS"
        result["status"]="PASS"
    except Exception:
        result["error"]=traceback.format_exc()
    write_atomic(Path(report),encode(result))
    return 0 if result["status"]=="PASS" else 1

if __name__=="__main__":
    if len(sys.argv)==3 and sys.argv[1]=="--smoke-test":
        sys.exit(smoke_test(sys.argv[2]))
    else:
        App().mainloop()

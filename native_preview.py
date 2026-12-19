"""Windows Unicode RichEdit viewer hosted inside a Tk frame.

The archive remains in logical Unicode order. RichEdit performs shaping,
bidirectional layout, wrapping, selection and clipboard copying natively.
"""
import ctypes as C
from ctypes import wintypes as W
import tkinter as tk
import re
import unicodedata

def preview_text(text):
    # The browser DOM creates redundant blank lines around nested containers.
    # This is presentation only; never modify the archived text or export.
    return re.sub(r'\n(?:[ \t]*\n){2,}', '\n\n', text.replace('\r\n','\n').replace('\r','\n'))

def paragraph_runs(text):
    """RichEdit positions count UTF-16 code units and one CR per paragraph."""
    pos=0
    start=0
    last=None
    for line in text.split('\n'):
        rtl=any(unicodedata.bidirectional(c) in ('R','AL') for c in line)
        if last is not None and rtl!=last:
            yield start,pos,last
            start=pos
        last=rtl
        pos+=len(line.encode('utf-16-le',errors='surrogatepass'))//2+1
    if last is not None:
        yield start,pos-1,last

class PARAFORMAT2(C.Structure):
    _fields_=[('cbSize',W.UINT),('dwMask',W.DWORD),('wNumbering',W.WORD),('wEffects',W.WORD),
              ('dxStartIndent',W.LONG),('dxRightIndent',W.LONG),('dxOffset',W.LONG),
              ('wAlignment',W.WORD),('cTabCount',C.c_short),('rgxTabs',W.LONG*32),
              ('dySpaceBefore',W.LONG),('dySpaceAfter',W.LONG),('dyLineSpacing',W.LONG),
              ('sStyle',C.c_short),('bLineSpacingRule',W.BYTE),('bOutlineLevel',W.BYTE),
              ('wShadingWeight',W.WORD),('wShadingStyle',W.WORD),('wNumberingStart',W.WORD),
              ('wNumberingStyle',W.WORD),('wNumberingTab',W.WORD),('wBorderSpace',W.WORD),
              ('wBorderWidth',W.WORD),('wBorders',W.WORD)]

class CHARFORMATW(C.Structure):
    _fields_=[('cbSize',W.UINT),('dwMask',W.DWORD),('dwEffects',W.DWORD),
              ('yHeight',W.LONG),('yOffset',W.LONG),('crTextColor',W.DWORD),
              ('bCharSet',W.BYTE),('bPitchAndFamily',W.BYTE),('szFaceName',W.WCHAR*32)]

class NativePreview(tk.Frame):
    def __init__(self,parent,family,size):
        super().__init__(parent,bg='white',width=360,height=100)
        self.family=family;self.size=size
        self._text=''
        self._dll=C.WinDLL('Msftedit.dll')
        self._user=C.WinDLL('user32',use_last_error=True)
        self._kernel=C.WinDLL('kernel32',use_last_error=True)
        u=self._user
        u.CreateWindowExW.argtypes=[W.DWORD,W.LPCWSTR,W.LPCWSTR,W.DWORD,C.c_int,C.c_int,C.c_int,C.c_int,W.HWND,W.HMENU,W.HINSTANCE,C.c_void_p]
        u.CreateWindowExW.restype=W.HWND
        u.SendMessageW.argtypes=[W.HWND,W.UINT,C.c_size_t,C.c_ssize_t];u.SendMessageW.restype=C.c_ssize_t
        u.MoveWindow.argtypes=[W.HWND,C.c_int,C.c_int,C.c_int,C.c_int,W.BOOL];u.MoveWindow.restype=W.BOOL
        u.GetWindowTextLengthW.argtypes=[W.HWND];u.GetWindowTextLengthW.restype=C.c_int
        u.GetWindowTextW.argtypes=[W.HWND,W.LPWSTR,C.c_int];u.GetWindowTextW.restype=C.c_int
        u.DestroyWindow.argtypes=[W.HWND];u.DestroyWindow.restype=W.BOOL
        self._kernel.GetModuleHandleW.argtypes=[W.LPCWSTR];self._kernel.GetModuleHandleW.restype=W.HMODULE
        # WS_CHILD|WS_VISIBLE|WS_VSCROLL|WS_TABSTOP; ES_MULTILINE|ES_AUTOVSCROLL|ES_NOHIDESEL.
        # WS_EX_LEFTSCROLLBAR leaves the reading edge on the right unobstructed.
        self.hwnd=u.CreateWindowExW(0x4000,'RICHEDIT50W','',0x50210044|0x100,0,0,1,1,self.winfo_id(),None,self._kernel.GetModuleHandleW(None),None)
        if not self.hwnd:raise C.WinError(C.get_last_error())
        self.send(0x435,0,0x7ffffffe) # EM_EXLIMITTEXT
        self.send(0x443,0,0xFFFFFF) # EM_SETBKGNDCOLOR
        self.bind('<Configure>',self._resize)
        self.bind('<Destroy>',self._destroy)
        self.set_text('')
    def send(self,msg,w=0,l=0):
        return self._user.SendMessageW(self.hwnd,msg,w,l)
    def _resize(self,e):
        if self.hwnd:
            self._user.MoveWindow(self.hwnd,0,0,max(1,e.width),max(1,e.height),True)
            # EM_SETRECT: internal text padding, relative to client coordinates.
            r=W.RECT(16,12,max(17,e.width-36),max(13,e.height-12))
            self.send(0xB3,0,C.addressof(r))
    def _destroy(self,e):
        if e.widget is self and self.hwnd:
            self._user.DestroyWindow(self.hwnd);self.hwnd=None
    def select(self,a,b):
        self.send(0xB1,a,b) # EM_SETSEL
    def _format(self):
        cf=CHARFORMATW()
        cf.cbSize=C.sizeof(cf);cf.dwMask=0x80000000|0x20000000|0x40000000 # SIZE|FACE|COLOR
        cf.yHeight=self.size*20;cf.crTextColor=0x433517
        cf.szFaceName=self.family[:31]
        self.send(0x444,4,C.addressof(cf)) # EM_SETCHARFORMAT, SCF_ALL
        pf=PARAFORMAT2()
        pf.cbSize=C.sizeof(pf);pf.dwMask=0x10000|0x8|0x1|0x2 # RTLPARA|ALIGNMENT|STARTINDENT|RIGHTINDENT
        pf.wAlignment=2 # PFA_RIGHT
        pf.dxStartIndent=80;pf.dxRightIndent=80
        for a,b,rtl in paragraph_runs(self._text):
            self.select(a,max(a,b-1)) # exclude next paragraph boundary
            pf.wEffects=1 if rtl else 0 # PFE_RTLPARA
            self.send(0x447,0,C.addressof(pf)) # EM_SETPARAFORMAT
    def set_text(self,text):
        self._text=preview_text(text)
        self.send(0xB1,0,0)
        self.send(0xCF,0,0) # EM_SETREADONLY false
        self.send(0xB,0,0) # WM_SETREDRAW false
        try:
            buf=C.create_unicode_buffer(self._text.replace('\n','\r\n'))
            self.send(0xC,0,C.addressof(buf)) # WM_SETTEXT
            self._format()
            self.select(0,0)
            self.send(0xB7) # EM_SCROLLCARET
        finally:
            self.send(0xCF,1,0)
            self.send(0xB,1,0)
            self._user.InvalidateRect.argtypes=[W.HWND,C.c_void_p,W.BOOL]
            self._user.InvalidateRect(self.hwnd,None,True)
    def set_font(self,family,size):
        self.family=family;self.size=size
        self.set_text(self._text)
    def get(self,*args):
        length=self._user.GetWindowTextLengthW(self.hwnd)
        buf=C.create_unicode_buffer(length+1)
        self._user.GetWindowTextW(self.hwnd,buf,length+1)
        return buf.value
    def char_position(self,index):
        point=W.POINT()
        self.send(0xD6,C.addressof(point),index) # EM_POSFROMCHAR
        return point.x,point.y
    def get_paragraph(self,index):
        self.select(index,index)
        pf=PARAFORMAT2();pf.cbSize=C.sizeof(pf)
        self.send(0x43D,0,C.addressof(pf)) # EM_GETPARAFORMAT
        self.select(0,0)
        return pf.wAlignment,bool(pf.wEffects&1)

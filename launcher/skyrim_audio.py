"""Skyrim LE device picker. Enumerates audio endpoints without starting a stream."""
import ctypes as C,sys,os,json,uuid,time
from ctypes import wintypes as W
from pathlib import Path
BASE=Path(__file__).resolve().parent
P=C.c_void_p
U=C.c_uint32
GUID=C.c_ubyte*16
def guid(s):return GUID.from_buffer_copy(uuid.UUID(s).bytes_le)
ole=C.OleDLL("ole32")
mm=C.WinDLL("winmm")
def method(obj,idx,*args):
    v=C.cast(obj,C.POINTER(C.POINTER(P))).contents
    return C.WINFUNCTYPE(C.c_long,P,*args)(v[idx])
def release(obj):
    if obj:method(obj,2)(obj)
def check(hr):
    if hr<0:raise OSError(f'Windows audio: {hr&0xffffffff:08x}')
def defaults(flow):
    # IMMDeviceEnumerator -> GetDefaultAudioEndpoint -> IMMDevice::GetId
    result=[]
    init=C.WinDLL('ole32').CoInitializeEx(None,2)
    enum=P()
    try:
        cls=guid('BCDE0395-E52F-467C-8E3D-C4579291692E')
        iid=guid('A95664D2-9614-4F35-A746-DE8DB63617E6')
        ole.CoCreateInstance(C.byref(cls),None,1,C.byref(iid),C.byref(enum))
        for role in (0,1,2):
            dev=P();name=P()
            try:
                check(method(enum,4,U,U,P)(enum,flow,role,C.byref(dev)))
                check(method(dev,5,P)(dev,C.byref(name)))
                result.append(C.wstring_at(name).lower())
            except OSError:result.append('')
            finally:
                if name:ole.CoTaskMemFree(name)
                release(dev)
    finally:
        release(enum)
        if init>=0:ole.CoUninitialize()
    return result
class Caps(C.Structure):
    _fields_=[('manu',W.WORD),('product',W.WORD),('version',U),('name',C.c_wchar*32),
              ('formats',U),('channels',W.WORD),('reserved',W.WORD)]
class OutCaps(Caps):
    _fields_=[('support',U)]
def devices(flow):
    kind='In' if flow else 'Out'
    n=getattr(mm,'wave'+kind+'GetNumDevs')()
    get=getattr(mm,'wave'+kind+'GetDevCapsW')
    message=getattr(mm,'wave'+kind+'Message')
    message.argtypes=[P,U,P,C.c_size_t]
    result=[]
    for i in range(n):
        info=Caps() if flow else OutCaps()
        if get(i,C.byref(info),C.sizeof(info)):continue
        buf=C.create_unicode_buffer(1024)
        if message(i,0x811,buf,C.sizeof(buf)):continue
        ident=buf.value.lower()
        name=info.name
        if name.startswith('Realtek HD Audio 2nd output'):name='Realtek HD Audio 2nd output (Realtek Audio)'
        if name.startswith('MT-E27BF1M'):name='MT-E27BF1M (NVIDIA High Definition Audio)'
        try:
            import winreg
            k='Capture' if flow else 'Render'
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,'SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\MMDevices\\Audio\\'+k+'\\'+ident.rsplit('.',1)[-1]+'\\Properties') as key:
                friendly=winreg.QueryValueEx(key,'{a45c254e-df1c-4efd-8020-67d146a850e0},14')[0]
                if isinstance(friendly,str) and friendly:name=friendly
        except OSError:pass
        result.append((i,ident,name))
    return result

CONFIG=BASE/'audio.json'
def read():
    try:
        data=json.loads(CONFIG.read_bytes())
        return {k:str(data.get(k) or '') for k in ('input','output')}
    except (OSError,ValueError,TypeError,AttributeError):return {'input':'','output':''}
def save(data):
    temp=CONFIG.with_name(CONFIG.name+'.'+uuid.uuid4().hex)
    with temp.open('x',encoding='utf-8') as f:
        json.dump(data,f,indent=2,ensure_ascii=False)
        f.flush();os.fsync(f.fileno())
    os.replace(temp,CONFIG)

def choose(flow,requested):
    endpoints=devices(flow)
    if not requested:
        want=defaults(flow)[0]
        return next((d for d in endpoints if d[1]==want),(0xffffffff,'','По умолчанию в Windows'))
    return next((d for d in endpoints if d[1]==requested),None)

def mic_index():
    key=read()['input']
    if not key:return 0xffffffff
    found=choose(1,key)
    if found is None:
        raise OSError('Выбранный микрофон недоступен. Открой «Звук НейроСкайрима» и выбери другой.')
    return found[0]

def names():
    saved=read()
    for k,flow,title in [('output',0,'Звук игры'),('input',1,'Микрофон')]:
        dev=choose(flow,saved[k])
        print(title+' — '+(dev[2] if dev else 'устройство отключено'),flush=True)

# Windows 11 per-app output policy. Only call for the verified local TESV
# process. Do not edit global endpoint, app volume, mute or capture routing.
rt=C.WinDLL('combase')
rt.WindowsCreateString.argtypes=[C.c_wchar_p,U,P]
rt.WindowsDeleteString.argtypes=[P]
rt.WindowsGetStringRawBuffer.argtypes=[P,P]
rt.WindowsGetStringRawBuffer.restype=C.c_wchar_p
rt.RoGetActivationFactory.argtypes=[P,P,P]
def hstring(text):
    item=P()
    if text:check(rt.WindowsCreateString(text,len(text),C.byref(item)))
    return item
class OutputPolicy:
    def __init__(self):
        self.api=P()
        self.init=None
    def __enter__(self):
        iid=guid('ab3d4648-e242-459f-b02f-541c70306324')
        self.init=rt.RoInitialize(1)
        if self.init<0 and self.init!=-2147417850:check(self.init)
        cls=hstring('Windows.Media.Internal.AudioPolicyConfig')
        try:check(rt.RoGetActivationFactory(cls,C.byref(iid),C.byref(self.api)))
        except BaseException:
            self.__exit__();raise
        finally:rt.WindowsDeleteString(cls)
        return self
    def __exit__(self,*args):
        release(self.api)
        if self.init is not None and self.init>=0:rt.RoUninitialize()
    def get(self,pid,role):
        s=P()
        try:
            hr=method(self.api,26,U,U,U,P)(self.api,pid,0,role,C.byref(s))
            if hr in (-2147023728,-2147024894):return ''
            check(hr)
            return rt.WindowsGetStringRawBuffer(s,None) or '' if s else ''
        finally:
            if s:rt.WindowsDeleteString(s)
    def set(self,pid,role,value):
        s=hstring(value)
        try:check(method(self.api,25,U,U,U,P)(self.api,pid,0,role,s))
        finally:
            if s:rt.WindowsDeleteString(s)
    def route(self,pid,endpoint):
        value=('\\\\?\\SWD#MMDEVAPI#'+endpoint+'#{e6327cad-dcec-4949-ae8a-991e976a79d2}') if endpoint else ''
        before={role:self.get(pid,role) for role in (0,1)}
        if all(v.lower()==value.lower() for v in before.values()):return
        try:
            for role in before:
                if before[role].lower()!=value.lower():self.set(pid,role,value)
            for role in before:
                if self.get(pid,role).lower()!=value.lower():raise OSError('Windows не подтвердила выбор выхода')
        except Exception:
            for role,old in before.items():
                try:self.set(pid,role,old)
                except OSError:pass
            raise

def open_game(game):
    # Keep a process handle while updating the route. An unrelated process
    # cannot reuse this PID before the handle is closed.
    k=C.WinDLL('kernel32',use_last_error=True)
    k.CreateToolhelp32Snapshot.restype=P
    k.OpenProcess.restype=P
    class Entry(C.Structure):
        _fields_=[('size',U),('cnt',U),('pid',U),('heap',C.c_size_t),('mod',U),('threads',U),
                  ('parent',U),('pri',C.c_long),('flags',U),('exe',C.c_wchar*260)]
    snap=P(k.CreateToolhelp32Snapshot(2,0))
    if snap.value==P(-1).value:return None,None
    try:
        row=Entry();row.size=C.sizeof(row)
        ok=k.Process32FirstW(snap,C.byref(row))
        while ok:
            if row.exe.lower()=='tesv.exe':
                h=P(k.OpenProcess(0x101000,False,row.pid))
                if h:
                    path=C.create_unicode_buffer(32768)
                    n=U(len(path))
                    try:
                        if k.QueryFullProcessImageNameW(h,0,path,C.byref(n)) and (game/'TESV.exe').samefile(path.value):
                            return row.pid,h
                    except OSError:pass
                    k.CloseHandle(h)
            ok=k.Process32NextW(snap,C.byref(row))
    finally:k.CloseHandle(snap)
    return None,None

def track(game,stop):
    k=C.WinDLL('kernel32')
    h=None;applied=None;lastlog=None;retries=0
    try:
        while not stop.is_set():
            if not h:
                pid,h=open_game(game)
                if not h:
                    stop.wait(.25);continue
            if k.WaitForSingleObject(h,0)!=258:return
            choice=read()['output']
            if choice!=applied:
                try:
                    endpoint=choose(0,choice)
                    if choice and not endpoint:
                        raise OSError('Выбранный аудиовыход отключён')
                    with OutputPolicy() as ap:ap.route(pid,choice)
                    applied=choice;retries=0;lastlog=None
                    print('Выход Skyrim — '+(endpoint[2] if endpoint else 'по умолчанию в Windows'),flush=True)
                except (OSError,ValueError) as err:
                    retries+=1
                    if retries>18 and lastlog!=str(err):
                        print('Ожидаю звуковой сеанс Skyrim.',err,flush=True)
                        lastlog=str(err)
            stop.wait(.4 if choice!=applied and retries<30 else 1.8)
    finally:
        if h:k.CloseHandle(h)

def options(flow,pref):
    selected=0
    listed=devices(flow)
    current=defaults(flow)[0]
    name=next((x[2] for x in listed if x[1]==current),'Windows')
    choices=[('', 'Как в Windows  ·  '+name)]
    for i,ident,label in listed:
        if sum(d[2]==label for d in listed)>1:label+='  ·  '+ident[-5:-1].upper()
        choices.append((ident,label))
        if ident==pref:selected=len(choices)-1
    if pref and not selected:
        choices.append((pref,'Отключено. Выбери другое устройство'))
        selected=len(choices)-1
    return choices,selected

def window(hidden=False):
    import tkinter as tk
    from tkinter import ttk,messagebox
    try:C.WinDLL('user32').SetProcessDPIAware()
    except OSError:pass
    app=tk.Tk()
    if hidden:app.withdraw()
    app.title('Звук НейроСкайрима')
    app.resizable(False,False)
    box=ttk.Frame(app,padding=(24,18))
    box.grid()
    ttk.Label(box,text='Звук НейроСкайрима',font=('Segoe UI',15,'bold')).grid(row=0,column=0,sticky='w')
    ttk.Label(box,text='Выбирай колонки и микрофон независимо друг от друга.',font=('Segoe UI',10)).grid(row=1,column=0,sticky='w',pady=(4,6))
    boxes={}
    for i,(name,title) in enumerate([('output','Где слышно игру и ответы NPC'),('input','Куда ты говоришь')]):
        ttk.Label(box,text=title,font=('Segoe UI',10,'bold')).grid(row=2+i*2,column=0,sticky='w',pady=(12,5))
        boxes[name]=ttk.Combobox(box,width=57,state='readonly',font=('Segoe UI',10))
        boxes[name].grid(row=3+i*2,column=0,sticky='ew')
    ttk.Label(box,text='Микрофон сменится со следующего прослушивания. Если игра\nосталась в наушниках, перезапусти её через «НейроСкайрим».',font=('Segoe UI',9),justify='left').grid(row=6,column=0,sticky='w',pady=(14,18))
    buttons=ttk.Frame(box);buttons.grid(row=7,column=0,sticky='ew')
    choices={}
    def refresh():
        config=read()
        for flow,k in enumerate(boxes):
            rows,index=options(flow,config[k])
            choices[k]=rows
            boxes[k].configure(values=[name for _,name in rows])
            boxes[k].current(index)
    def commit():
        try:
            d={key:choices[key][combo.current()][0] for key,combo in boxes.items()}
            for i,k in enumerate(boxes):
                if d[k] and not choose(i,d[k]):raise OSError('Устройство отключено. Обнови список и выбери другое.')
            save(d)
        except OSError as err:
            if hidden:raise
            messagebox.showerror('Настройки звука',str(err),parent=app)
        else:app.destroy()
    ttk.Button(buttons,text='Обновить список',command=refresh).pack(side='left')
    ttk.Button(buttons,text='Сохранить',command=commit).pack(side='right')
    ttk.Button(buttons,text='Отмена',command=app.destroy).pack(side='right',padx=8)
    refresh()
    app.bind('<Escape>',lambda e:app.destroy())
    app.bind('<Return>',lambda e:commit())
    if hidden:
        app.update_idletasks()
        print('hidden GUI',app.winfo_reqwidth(),app.winfo_reqheight(),[b.get() for b in boxes.values()])
        app.destroy()
    else:app.mainloop()

if __name__=='__main__':window()

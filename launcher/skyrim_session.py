"""Temporary Skyrim LE client files and launcher-owned speech processes."""
import os,ctypes as C,contextlib,base64,json,hashlib,uuid
from pathlib import Path
P=C.c_void_p
D=C.c_uint32
Z=C.c_size_t
k=C.WinDLL('kernel32',use_last_error=True)
k.CreateJobObjectW.restype=P
k.CreateMutexW.restype=P
k.CreateMutexW.argtypes=[P,D,C.c_wchar_p]
k.AssignProcessToJobObject.argtypes=[P,P]
class Limits(C.Structure):
    _fields_=[('proc_time',C.c_int64),('job_time',C.c_int64),('flags',D),('min',Z),('max',Z),
              ('count',D),('affinity',Z),('priority',D),('scheduling',D),('io',C.c_uint64*6),
              ('proc',Z),('job',Z),('proc_peak',Z),('job_peak',Z)]
class Children:
    """One kill-on-close job per server. Store Python can inherit its own
    parent job. A job that already holds Whisper cannot be nested under it.
    Only the Popen process handles passed by this launcher are attached."""
    def __init__(self):
        self.handles=[]
    def own(self,proc):
        h=P(k.CreateJobObjectW(None,None))
        if not h:raise C.WinError(C.get_last_error())
        try:
            limits=Limits();limits.flags=0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            if not k.SetInformationJobObject(h,9,C.byref(limits),C.sizeof(limits)):
                raise C.WinError(C.get_last_error())
            if not k.AssignProcessToJobObject(h,int(proc._handle)):
                raise C.WinError(C.get_last_error())
            self.handles.append(h)
        except BaseException:
            k.CloseHandle(h)
            raise
    def close(self):
        while self.handles:
            k.CloseHandle(self.handles.pop())

@contextlib.contextmanager
def exclusive(running):
    h=P(k.CreateMutexW(None,False,'Local\\SkyrimAI-SentientRU-Launcher-v1'))
    if not h:raise C.WinError(C.get_last_error())
    try:
        if running('TESV.exe'):raise RuntimeError('Skyrim уже запущена.')
        rc=k.WaitForSingleObject(h,0)
        if rc==258:
            print('Дожидаюсь закрытия предыдущего запуска…',flush=True)
            rc=k.WaitForSingleObject(h,15000)
        if rc not in (0,128):raise RuntimeError('Уже открыто другое окно НейроСкайрима.')
        try:
            if running('TESV.exe') or running('skse_loader.exe'):raise RuntimeError('Skyrim уже запускается.')
            yield
        finally:k.ReleaseMutex(h)
    finally:k.CloseHandle(h)

def put(path,data):
    if path.is_symlink():raise RuntimeError('Проверь путь к файлу '+path.name)
    tmp=path.with_name(path.name+'.'+uuid.uuid4().hex)
    with tmp.open('xb') as f:
        f.write(data);f.flush();os.fsync(f.fileno())
    os.replace(tmp,path)
def digest(b):return hashlib.sha256(b).hexdigest()

class TempFiles:
    def __init__(self,base,game,profile):
        self.game=game
        self.source=base/'SkyrimLEAIChat.dll'
        self.note=base/'logs/active-files.json'
        self.targets={'plugin':game/'Data/SKSE/Plugins/SkyrimLEAIChat.dll',
                      'plugins.txt':profile/'plugins.txt','loadorder.txt':profile/'loadorder.txt'}
    def recover(self):
        if not self.note.exists():return
        for key,row in json.loads(self.note.read_bytes()).items():
            f=self.targets[key]
            if not f.is_file() or f.is_symlink():continue
            if digest(f.read_bytes())!=row['installed']:
                print('Файл изменён после запуска, оставляю его без изменений — '+f.name,flush=True)
                continue
            if row['before'] is None:f.unlink()
            elif key!='plugin':put(f,base64.b64decode(row['before'],validate=True))
        self.note.unlink()
    def start(self):
        data=self.game/'Data'
        private=(data/'RUPrivate.esp').is_file()
        if private:
            for name in ('SexLab.esm','SkyUI.esp','FNIS.esp'):
                if not (data/name).is_file():
                    raise RuntimeError('RUPrivate.esp requires '+name)
            marker=data/'Scripts/FNISVersionGenerated.pex'
            if not marker.is_file() or marker.stat().st_size==0:
                raise RuntimeError('Анимации ещё не собраны. Открой GenerateFNISforUsers.exe, нажми Update FNIS Behavior и дождись завершения.')
        if self.note.exists():raise RuntimeError('Не восстановлены временные файлы прошлого запуска.')
        changes={};files={}
        for key,f in self.targets.items():
            f.parent.mkdir(parents=True,exist_ok=True)
            if f.is_symlink():raise RuntimeError('Нестандартный путь '+f.name)
            old=f.read_bytes() if f.exists() else None
            if key=='plugin':
                new=self.source.read_bytes()
                if old is not None:
                    if old!=new:raise RuntimeError('В папке игры есть другая версия SkyrimLEAIChat.dll.')
                    continue
            else:
                have={l.strip().lower().lstrip(b'*') for l in (old or b'').splitlines()}
                wanted=('Skyrim.esm','Update.esm','Dawnguard.esm','HearthFires.esm','Dragonborn.esm')
                if private:wanted+=('SexLab.esm',)
                wanted+=('Sentient.esp','RUTravel.esp','RUCompany.esp')
                if private:wanted+=('SkyUI.esp','FNIS.esp','RUPrivate.esp')
                wanted+=('RUContact.esp','RUIntrigue.esp')
                add=[s.encode() for s in wanted if (self.game/'Data'/s).is_file() and s.lower().encode() not in have]
                if not add:continue
                rows=(old or b'').splitlines()
                order=[s.encode().lower() for s in wanted]
                for line in add:
                    if not line.lower().endswith(b'.esm'):
                        rows.append(line)
                        continue
                    idx=order.index(line.lower())
                    for i,existing in enumerate(rows):
                        name=existing.strip().lower().lstrip(b'*')
                        if name.endswith(b'.esp') or (name in order and order.index(name)>idx):
                            rows.insert(i,line)
                            break
                    else:rows.append(line)
                new=b'\r\n'.join(rows)+b'\r\n'
            files[key]=(old,new)
            changes[key]={'before':base64.b64encode(old).decode() if old is not None else None,'installed':digest(new)}
        self.note.parent.mkdir(parents=True,exist_ok=True)
        put(self.note,json.dumps(changes).encode())
        for key,(old,new) in files.items():
            f=self.targets[key]
            if (f.read_bytes() if f.exists() else None)!=old:raise RuntimeError('Файл изменён во время запуска — '+f.name)
            put(f,new)

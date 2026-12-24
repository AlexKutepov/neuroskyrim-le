"""Русская локальная озвучка для Sentient Skyrim LE (BooskTheBold / Booska9185).
https://github.com/Booska9185/Sentient-Skyrim-LE — free, noncommercial, share alike.
"""
import io, wave, re, threading, functools, os, hashlib
from pathlib import Path
try:
    from piper_tts import PiperVoice, SynthesisConfig
except ImportError:
    from piper import PiperVoice, SynthesisConfig
import onnxruntime as ort

ROOT = Path(os.environ["SKYRIMAI_COMPONENTS"])
_lock = threading.Lock()

@functools.lru_cache(maxsize=4)
def model(name):
    path = ROOT / 'voices' / f'ru_RU-{name}-medium.onnx'
    # Keep the game's threads and the recognition engine responsive.
    original = ort.InferenceSession
    def load(*args, **kwargs):
        options = ort.SessionOptions()
        options.intra_op_num_threads = 3
        options.inter_op_num_threads = 1
        options.add_session_config_entry("session.intra_op.allow_spinning", "0")
        kwargs['sess_options'] = options
        return original(*args, **kwargs)
    ort.InferenceSession = load
    try:
        return PiperVoice.load(path)
    finally:
        ort.InferenceSession = original

def _piper(text, key, gender, identity, delivery):
    k = key.lower()
    female = 'female' in k or str(gender).lower() in ('f','female','женский','ж')
    seed = int.from_bytes(hashlib.sha256(str(identity or k).encode()).digest()[:4],'big')
    if female:
        voice = 'irina'
    elif any(x in k for x in ('old','orc','brute','dragon','draugr','nord','commander')):
        voice = 'dmitri'
    else:
        voice = ('denis','ruslan','dmitri')[seed%3]
    rate = {'grief':1.12, 'urgent':.93, 'anger':.95,'joy':.97}.get(delivery.split('|')[0],1.0)
    rate *= 1 + ((seed//3)%7-3)*.016
    text = re.sub(r'\[[^]]{1,160}\]|\*[^*]+\*','',text)
    text = text.replace('—',', ').replace('«','').replace('»','').strip(' ,')
    if not text:
        raise ValueError("Нет текста для озвучки")
    buf = io.BytesIO()
    with _lock, wave.open(buf,'wb') as out:
        model(voice).synthesize_wav(text,out,syn_config=SynthesisConfig(length_scale=rate,volume=.88,sentence_silence=.15))
    return buf.getvalue()

# Official Silero V5.6 Russian. Load once on CPU so the game and Gemma keep the GPU.
import sys, time
from functools import lru_cache

SILERO_FILE = ROOT / "voices" / "v5_6_ru.pt"
_STRESS = {
    "скайрим":"скайр+им", "вайтран":"вайтр+ан", "ривервуд":"р+ивервуд",
    "виндхельм":"в+индхельм", "маркарт":"марк+арт", "хелген":"х+елген",
    "рифтен":"р+ифтен", "солитьюд":"солить+юд", "довакин":"довак+ин",
    "каджит":"кадж+ит","тамриэль":"тамри+эль","совнгард":"совнг+ард",
    "балгруф":"б+алгруф","ульфрик":"+ульфрик","алдуин":"алду+ин",
    "даэдр":"да+эдр", "хульд":"х+ульд","талос":"т+алос",
}
_PROPER = re.compile(r'\b('+'|'.join(_STRESS)+r')(?=[аеёиоуыэюяьймхв]*\b)',re.I)

@functools.lru_cache(maxsize=1)
def _fits():
    import json
    try:
        table=json.loads((ROOT/'voice-color'/'speaker_fit.json').read_text('utf8'))
        return table if isinstance(table,dict) else {}
    except (OSError,ValueError):
        return {}

def _voice_fit(key,identity):
    if not identity or os.getenv('SKYRIMAI_TIMBRE','1')=='0':return None
    sid=str(identity).lower().split('#',1)[0].strip().removeprefix('0x')
    if not re.fullmatch('[a-f0-9]{1,8}',sid):return None
    profile='id'+sid.zfill(8)
    row=_fits().get(profile)
    if not isinstance(row,list) or len(row)!=3:return None
    kind=re.sub('[^a-z0-9]','',Path(str(key)).stem.lower().removeprefix('skyrim_'))
    if row[0]!=kind or row[1] not in ('aidar','eugene','xenia','baya','kseniya'):return None
    return row[1],(profile if row[2]==1 else kind)

def speaker(key, gender, identity):
    fit=_voice_fit(key,identity)
    if fit:return fit[0]
    key = key.lower()
    seed = int.from_bytes(hashlib.sha256(str(identity or key).encode()).digest()[:4],'big')
    female = 'female' in key or str(gender).lower() in ('f','female','женский','ж')
    if female:
        if any(s in key for s in ('child','young','eager','lydia')): return 'kseniya'
        if any(s in key for s in ('old','orc','commander','sultry','husky')): return 'baya'
        return ('baya','kseniya','xenia')[seed%3]
    if any(s in key for s in ('young','eager','child','sly','jester')): return 'aidar'
    if any(s in key for s in ('old','commander','brute','dragon','draugr','orc','guard')): return 'eugene'
    return ('aidar','eugene')[seed%2]

@lru_cache(maxsize=1)
def _load_silero():
    sys.path.insert(0,str(ROOT/'speech'))
    import torch
    torch.set_num_threads(4)
    tts = torch.package.PackageImporter(str(SILERO_FILE)).load_pickle('tts_models','model')
    tts.to(torch.device('cpu'))
    return tts

def _silero(text, name):
    v = _load_silero()
    import torch
    import numpy as np
    # This substitution affects only pronunciation. Keep original spellings in subtitles and memory.
    spoken = _PROPER.sub(lambda m: _STRESS[m.group().lower()], text)
    spoken = re.sub(r'\s+', ' ', spoken.replace('…','...')).strip()
    if not re.search('[а-яё]', spoken, re.I): raise ValueError('No Russian text')
    with torch.inference_mode():
        pcm = v.apply_tts(text=spoken, speaker=name, sample_rate=48000, put_accent=True, put_yo=True)
        a = pcm.detach().cpu().contiguous().numpy().reshape(-1)
    if a.size < 2400 or not np.isfinite(a).all() or np.max(np.abs(a))<.001:
        raise ValueError('Empty speech')
    a = a - np.mean(a)
    a *= min(2.8, .83 / max(.001, float(np.max(np.abs(a)))))
    # Fade only the edges, to prevent clicks in short consecutive sentences.
    fade = min(240,len(a)//2)
    a[:fade] *= np.linspace(0,1,fade)
    a[-fade:] *= np.linspace(1,0,fade)
    buf=io.BytesIO()
    with wave.open(buf,'wb') as out:
        out.setparams((1,2,48000,0,'NONE','not compressed'))
        out.writeframes(np.rint(a*32767).astype('<i2').tobytes())
    return buf.getvalue()

def warmup():
    engine.prepare()
    if not SILERO_FILE.is_file():return False
    try:
        with _lock:
            _silero('Здравствуй, путник!', 'baya')
        os.environ['SKYRIMAI_VOICE_NAME']='Silero RU v5.6 (48 kHz)'
        print('Silero RU v5.6 ready, 48 kHz.',flush=True)
        return True
    except Exception as exc:
        print('Silero init, using Piper:', repr(exc),flush=True)
        return False

def synth(text,key,gender,identity,delivery):
    text = re.sub(r'\[[^]]{1,160}\]|\*[^*]+\*','',text)
    text = text.replace('—',', ').replace('«','').replace('»','').strip(' ,')
    if not text:raise ValueError("Нет текста для озвучки")
    if SILERO_FILE.is_file():
        try:
            name = speaker(key,gender,identity)
            with _lock:
                return _silero(text,name)
        except Exception as exc:
            print("Silero line, using Piper:", repr(exc),flush=True)
    return _piper(text,key,gender,identity,delivery)



"""Optional local timbre transfer on a dedicated GPU process, with original speech fallback."""
import sys,os,subprocess,threading,io,queue,struct,time,atexit,re
from pathlib import Path
from functools import lru_cache

class Color:
    def __init__(self,root):
        self.home=root
        self.lock=threading.Lock()
        self.proc=None
        self.responses=queue.Queue(maxsize=2)
        self.disabled=False
    def receive(self,proc):
        try:
            while True:
                first=proc.stdout.read(4)
                if len(first)!=4:break
                size,=struct.unpack('<I',first)
                if size>1600000:break
                data=proc.stdout.read(size)
                if len(data)!=size:break
                self.responses.put_nowait(data)
        except (ValueError,OSError,queue.Full):pass
        finally:
            try:self.responses.put_nowait(None)
            except queue.Full:pass
    def close(self):
        p=self.proc
        self.proc=None
        if p is None:return
        try:
            if p.poll() is None:p.terminate()
            p.wait(timeout=1)
        except (subprocess.TimeoutExpired,OSError):pass
        for f in (p.stdin,p.stdout):
            try:f.close()
            except (ValueError,OSError):pass
    def prepare(self):
        if self.proc:return True
        if self.disabled or os.getenv('SKYRIMAI_TIMBRE','1')=='0':return False
        with self.lock:
            if self.proc:return True
            try:
                worker=self.home/'voice_filter.py'
                if not worker.is_file():
                    self.disabled=True
                    return False
                p=subprocess.Popen([sys.executable,'-I','-B','-u','-X','utf8',str(worker)],
                    cwd=self.home,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                    creationflags=subprocess.CREATE_NO_WINDOW)
                self.proc=p
                threading.Thread(target=self.receive,args=(p,),daemon=True).start()
                if self.responses.get(timeout=17)!=b'ready':raise RuntimeError('DML not available')
                print('[RU color] DirectML ready',flush=True)
                return True
            except Exception as exc:
                self.disabled=True
                self.close()
                print('[RU color] fallback',type(exc).__name__,flush=True)
                return False
    def adjust(self,raw,candidate,identity=""):
        key=Path(str(candidate)).stem.lower().removeprefix('skyrim_')
        key=re.sub(r'[^a-z0-9]','',key)
        if not key or not raw or len(raw)>1500000 or self.disabled or self.proc is None:return raw
        fit=_voice_fit(key,identity)
        original=key
        if fit:key=fit[1]
        with self.lock:
            try:
                t=time.perf_counter()
                packet=key.encode('ascii')+b'\0'+raw
                self.proc.stdin.write(struct.pack('<I',len(packet))+packet)
                self.proc.stdin.flush()
                toned=self.responses.get(timeout=1.5)
                if toned==b'' and key!=original:
                    key=original
                    packet=key.encode('ascii')+b'\0'+raw
                    self.proc.stdin.write(struct.pack('<I',len(packet))+packet)
                    self.proc.stdin.flush()
                    toned=self.responses.get(timeout=1.5)
                if toned is None:raise EOFError()
                if toned.startswith(b'RIFF') and len(toned)>44:
                    print('[RU color] match_ms',round((time.perf_counter()-t)*1000),'profile',key,flush=True)
                    return toned
            except Exception as exc:
                self.disabled=True
                self.close()
                print('[RU color] original voice',type(exc).__name__,flush=True)
        return raw
engine=Color(Path(os.environ['SKYRIMAI_COMPONENTS'])/'voice-color')
atexit.register(engine.close)

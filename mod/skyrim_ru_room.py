"""Skyrim LE only. The render reference is transient, never sent to recognition."""
from pathlib import Path
import atexit,ctypes,collections,difflib,os,re,subprocess,threading,time
import numpy as np
_HOME=Path(__file__).resolve().parent
_lines=collections.deque(maxlen=10)
def _words(v):
    return ' '.join(re.findall(r'[а-яa-z0-9]+',str(v).casefold().replace('ё','е')))

def spoken(text):
    words=_words(text)
    if len(words)>=12:_lines.append((time.monotonic(),words))

def repeated(text):
    words=_words(text)
    if len(words)<12 or len(words.split())<3:return False
    t=time.monotonic()
    for stamp,line in tuple(_lines):
        if t-stamp>min(13,3+len(line)/11):continue
        if words==line or len(words)>18 and words in line:return True
        if len(words)>19 and difflib.SequenceMatcher(None,words,line,autojunk=False).ratio()>.86:return True
    return False

def filter_frame(raw,reference):
    # A 100 ms mic chunk, unknown USB/speaker latency. Search the last render
    # packets, with light pre-emphasis to keep bass/room hum out of the match.
    if len(raw)<1600 or len(reference)<len(raw):return raw
    x=np.frombuffer(raw,dtype='<i2').astype('float32')
    r=np.frombuffer(reference,dtype='<i2').astype('float32')
    if x@x<len(x)*36**2:return raw
    x=x[1:]-.78*x[:-1]
    r=r[1:]-.78*r[:-1]
    n=min(len(x),1200)
    x=x[:n]
    if x@x<n*12**2:return raw
    power=np.concatenate(([0.],np.cumsum(r*r,dtype='float64')))
    energy=power[n:]-power[:-n]
    if energy.max()<n*5**2:return raw
    size=1 << (len(r)+n-2).bit_length()
    corr=np.fft.irfft(np.fft.rfft(r,size)*np.conj(np.fft.rfft(x,size)),size)[:len(energy)]
    norm=np.abs(corr)/np.sqrt((x@x)*np.maximum(energy,n*5**2))
    peak=int(norm.argmax())
    score=norm[peak]
    if score<.21:return raw
    y=r[peak:peak+n]
    # Spectral agreement distinguishes a reverberant copy from double talk.
    win=np.hanning(n)
    def spectrum(q):
        a=np.abs(np.fft.rfft(q*win,2048))[16:896].reshape(55,-1)
        return np.sqrt(np.sum(a*a,axis=1))
    a,b=spectrum(x),spectrum(y)
    same=(a@b)/(np.linalg.norm(a)*np.linalg.norm(b)+1e-9)
    if score>.71 or (score>.54 and same>.865) or (score>.34 and same>.957):
        return bytes(len(raw))
    return raw

class Reference:
    def __init__(self):
        self.p=None
        self.ring=b''
        self.at=0.
        self.used=0.
        self.retry=0.
        self.cut=0
        self.ready=threading.Event()
    def read(self,p):
        try:
            if p.stdout.read(4)!=b'REF1':return
            self.ready.set()
            print('[RU echo] TESV reference ready',flush=True)
            while self.p is p:
                buf=p.stdout.read(640)
                if not buf:break
                if len(buf)%2:break
                self.ring=(self.ring+buf)[-20640:]
                self.at=time.monotonic()
                if self.at-self.used>15:
                    self.cmd(b'Q')
                    break
        except (ValueError,OSError):pass
        finally:
            if self.p is p:self.ready.clear()
    def start(self):
        self.used=time.monotonic()
        if self.p and self.p.poll() is None:return
        if self.used<self.retry:return
        self.retry=self.used+10
        try:
            from skyrim_audio import open_game
            pid,h=open_game(_HOME)
            if not h:return
            try:
                self.ring=b''
                self.ready.clear()
                self.p=subprocess.Popen([str(_HOME/'SentientRU'/'RoomReference.exe'),str(pid)],
                    bufsize=0,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=None,
                    creationflags=subprocess.CREATE_NO_WINDOW)
                threading.Thread(target=self.read,args=(self.p,),daemon=True,name='TESV render reference').start()
                if not self.ready.wait(.38):print('[RU echo] reference pending',self.p.poll(),flush=True)
            finally:ctypes.windll.kernel32.CloseHandle(h)
        except Exception as e:print('[RU echo] fallback',type(e).__name__,flush=True)
    def cmd(self,letter):
        try:
            if self.p and self.p.poll() is None:self.p.stdin.write(letter)
        except (OSError,ValueError):pass
    def clean(self,raw):
        self.used=time.monotonic()
        if not self.ready.is_set() or self.used-self.at>.17:return raw
        try:result=filter_frame(raw,self.ring)
        except (ValueError,TypeError,FloatingPointError):return raw
        if result is not raw:self.cut+=1
        return result
    def end(self):
        self.cmd(b'R')
        if self.cut:print('[RU echo] suppressed_ms',self.cut*100,flush=True)
        self.cut=0
    def close(self):
        self.cmd(b'Q')
        if self.p:
            try:self.p.wait(timeout=.6)
            except (OSError,subprocess.TimeoutExpired):pass
ref=Reference()
atexit.register(ref.close)

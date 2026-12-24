"""Local Russian CTC recognizer for Sentient LE. Model t-tech/T-one (Apache-2.0).
https://huggingface.co/t-tech/T-one
The stream is private to one utterance and is never sent over the network.
"""
import os, re, functools, wave
from pathlib import Path
import numpy as np
import onnxruntime as ort

ROOT = Path(os.environ["SKYRIMAI_COMPONENTS"]) / "tone"
VOCAB = "абвгдеёжзийклмнопрстуфхцчшщъыьэюя "
CHUNK = 2400
# Low-pass filter for 16 kHz microphone -> 8 kHz recognizer.
_x = np.arange(-16,17)
_fir = (np.sinc(.44*_x)*np.hamming(33)).astype(np.float32)
_fir /= _fir.sum()

@functools.lru_cache(maxsize=1)
def network():
    if not (ROOT/"model.onnx").is_file():return None
    opts=ort.SessionOptions()
    opts.intra_op_num_threads=3
    opts.inter_op_num_threads=1
    opts.add_session_config_entry("session.intra_op.allow_spinning","0")
    return ort.InferenceSession(str(ROOT/"model.onnx"),sess_options=opts,providers=["CPUExecutionProvider"])

def spelling(s):
    # Join split proper names only. Do not rewrite regular words or speaker names.
    for pattern,word in [
        (r'\bскай\s?рим(?=[аеуом]*\b)','Скайрим'),
        (r'\bвай[тд]\s?ран(?=[аеуом]*\b)','Вайтран'),
        (r'\bриве?р\s?ву[дт](?=[аеуом]*\b)','Ривервуд'),
        (r'\bвин[дт]\s?хельм(?=[аеуом]*\b)','Виндхельм'),
        (r'\bдова\s?кин(?=[аеуом]*\b)','Довакин'),
        (r'\bи\s*[сз]\s*р(?:еье|еве|иве|иви)р[ув]\s*д[ао]\b','из Ривервуда'),
        (r'\b(?:реьеру|риверву)\s+да\b','Ривервуда'),
        (r'\bсоли\s?тю[дт](?=[аеуом]*\b)','Солитьюд'),
        (r'\bриф\s?тен(?=[аеуом]*\b)','Рифтен'),
    ]:s=re.sub(pattern,word,s,flags=re.I)
    return s[:1].upper()+s[1:] if s else ''

_DICTATE=re.compile(r'^(?:слушай (?:меня )?до конца|дослушай (?:меня )?до конца|дай договорить)(?: |$)')
_THINK=re.compile(r'(?:^| )(?:дай (?:мне )?подумать|дай (?:мне )?секунду|секунду я думаю|сейчас (?:скажу|соображу|сформулирую|вспомню|подумаю)|так секунду|минутку|как бы это сказать|дай ка подумать|погоди я думаю)$')
_DONE=re.compile(r'(?:^| )(?:все (?:можешь )?отвечай|я (?:все )?(?:закончил|закончила|договорил|договорила)|теперь отвечай)$')
_QUICK=re.compile(r'^(?:стой|стоп|постой|не бей|сдаюсь|убери оружие|прекрати бой|по рукам|отмена|отменяю|договорились|отбой|спасибо|ладно|да|нет|до встречи|хватит|отстань|прощай|пока|ты меня слышишь|за мной|идем|в бой)$')
_PENDING=re.compile(r'(?:^| )(?:и|или|но|а|что|как|про|от|до|за|на|с|в|у|к|для|из|о|об|по|между|без|когда|если|чтобы|потому|почему|хочу|скажи|расскажи|можешь|можно ли|мне бы|мне нужно|я хотел|я хотела|подожди|значит|например|ну|э+|м+|это самое|в общем|в смысле|короче|ну вот|думаю|предлагаю|хочу предложить|собираюсь|давай|давай так|я могу|мог бы|хотел бы|хотела бы|хотел сказать|вот что|насчет|вместо|либо|только если|может быть|знаешь|допустим|представь|я|мы|ты бы|ты мне|я тебе|я тебе дам|я дам|заплачу|добавлю|предложить|нанять|спросить|чтобы ты|так вот|а если мы|в мою|в нашу|свою|одну вещь|еще кое что|дело в том)$')
_QUESTION=re.compile(r'^(?:(?:а|ну) )?(?:как|когда|зачем|кто|что|где|почему|сколько|какой|какая|какие|куда|откуда|ты знаешь|ты слышишь)\b')
def _words(text):
    return ' '.join(text.lower().replace('ё','е').split())

def strip_controls(text):
    # Only remove a deliberate prefix or a final cue in a dictated turn.
    words=text.split()
    w=_words(text)
    lead=_DICTATE.match(w)
    if lead:
        words=words[len(lead.group().split()):]
        done=_DONE.search(_words(' '.join(words)))
        if done:words=words[:-len(done.group().split())]
    else:
        pre=re.match(r'^(?:дай (?:мне )?подумать|так секунду|сейчас сформулирую)(?: |$)',w)
        if pre:words=words[len(pre.group().split()):]
    return spelling(' '.join(words))

def wait_chunks(text,normal):
    # Each frame is 100 ms. Allow a deliberate long turn without slowing combat.
    w=_words(text)
    if _DICTATE.match(w):return 5 if _DONE.search(w) else 60
    if _THINK.search(w):return 45
    if _QUICK.fullmatch(w):return 5 if normal<=7 else 8
    if not w:return max(normal,10)
    if _PENDING.search(w):return 18 if normal<=5 else 24 if normal<=7 else 32
    if normal!=7:return normal
    if _QUESTION.search(w):return 7
    if re.search(r'(?:^| )(?:септимов|монет|золотых|пожалуйста|со мной|в банду|ко мне|за мной|в гильдию|за проход|за молчание)$',w):return 7
    if re.fullmatch(r'(?:меня зовут|я пришел|я пришла|у меня|я из) [^ ]+(?: [^ ]+)?',w):return 14
    return 10

class Stream:
    def __init__(self,model):
        self.model=model
        self.state=np.zeros((1,219729),dtype=np.float16)
        self.pending=bytearray()
        self.prev=34
        self.chars=[]
        self.prior=np.zeros(32,dtype=np.float32)

    def _infer(self,block):
        assert len(block)==CHUNK*4
        pcm=np.frombuffer(block,dtype='<i2').astype(np.float32)
        joined=np.concatenate((self.prior,pcm))
        self.prior=joined[-32:]
        down=np.convolve(joined,_fir,'valid')[::2]
        signal=np.clip(np.rint(down),-32768,32767).astype(np.int32).reshape(1,CHUNK,1)
        scores,self.state=self.model.run(None,{'signal':signal,'state':self.state})
        for label in scores[0].argmax(axis=-1):
            if label!=self.prev and 0<=label<len(VOCAB):
                self.chars.append(VOCAB[label])
            self.prev=label

    def feed(self,pcm):
        self.pending.extend(pcm)
        while len(self.pending)>=CHUNK*4:
            self._infer(self.pending[:CHUNK*4])
            del self.pending[:CHUNK*4]

    def pause_chunks(self,normal):
        return wait_chunks(''.join(self.chars),normal)

    def preview(self):
        # T-one delays a few phonemes. Flush a copy so a resumed sentence
        # can continue with the original acoustic state, without inserted padding.
        import copy
        probe=copy.copy(self)
        probe.pending=self.pending.copy()
        probe.chars=self.chars.copy()
        return probe.finish()

    def finish(self):
        # Flush the model's look-ahead so the last consonant is retained.
        self.feed(bytes((-len(self.pending))%(CHUNK*4)+2*CHUNK*4))
        return spelling(' '.join(''.join(self.chars).split()))

def open_stream():
    try:
        model=network()
        if model is not None:return Stream(model)
    except Exception as e:print('[RU ASR] T-one unavailable:',type(e).__name__)
    return None

def warmup():
    try:
        stream=open_stream()
        if stream is None:return False
        stream.feed(bytes(CHUNK*4))
        stream.finish()
        print('T-one Russian streaming ready.',flush=True)
        return True
    except Exception as e:
        print('[RU ASR] Fallback to Whisper:',type(e).__name__)
        return False

def recognize_file(path):
    stream=open_stream()
    if stream is None:raise RuntimeError('No T-one model')
    with wave.open(str(path),'rb') as f:
        assert f.getnchannels()==1 and f.getsampwidth()==2
        data=np.frombuffer(f.readframes(f.getnframes()),dtype='<i2')
        if f.getframerate()!=16000:
            n=round(len(data)*16000/f.getframerate())
            data=np.interp(np.arange(n)*f.getframerate()/16000,np.arange(len(data)),data).astype('<i2')
        stream.feed(data.tobytes())
        return stream.finish()

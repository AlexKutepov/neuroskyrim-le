"""Short-lived reactions for Skyrim LE. No model-supplied commands, amounts or actor IDs."""
import re
import hashlib
import time
from contextlib import closing
from skyrim_ru_scene import ref

def fold(text):
    return ' '.join(re.findall('[а-яa-z0-9]+',str(text or '').lower().replace('ё','е')))

SLUR = r'(?:дура[кч]\w*|идиот\w*|скотина|мразь|ублюд\w*|сука|тварь|тупиц\w*|придур\w*|кретин\w*|безмозгл\w*|тупой|тупая|сволоч\w*|ничтожество|чмо|урод\w*|мудак\w*|говнюк\w*|дебил\w*|трус\w*|пидор\w*|шлюх\w*|сосунок|слабак\w*|лох|гнида|долбоеб\w*|хренов\w*|падла|зассанец)'
INSULT = re.compile(r'(?:^| )(?:ты (?:просто |такой |такая |жалкий |тот еще |вонючая |редкостная |редкостный )?'+SLUR+r'|пош(?:ел|ла) (?:ты )?(?:на хуй|нахуй|к черту)|заткнись(?: ты)?|ты меня бесишь|я тебя презираю|ну и рожа у тебя|давай подеремся|слабо ударить|что кишка тонка|ну ударь меня|попробуй ударь|что зассал|твоя мать '+SLUR+r')(?: |$)')
THREAT = re.compile(r'(?:^| )(?:я )?(?:сейчас |щас |здесь |вот )?(?:тебя (?:сейчас |щас )?(?:убью|зарежу|прикончу|разорву|порву|размажу|прибью|уничтожу|покалечу)|(?:убью|прикончу|зарежу|прибью|порву) тебя|тебе конец|сдохни|пора тебе умереть|сейчас получишь|за это (?:ты )?умрешь|защищайся|доставай меч)(?: |$)')
PEACE = re.compile(r'\b(?:прости|извини|виноват|погорячился|погорячилась|прошу прощения|без обид|давай помиримся|мирись|мир|миром|сдаюсь|не хотел обидеть|не хотела обидеть)\b')
REFUSAL = re.compile(r'\b(?:не (?:поверю|доверяю|согласен|согласна|остановлюсь|уберу|буду слушать|пощажу)|никакого (?:мира|перемирия)|поздно|умри|сдохни|не будет (?:мира|перемирия)|пощады не будет|не дождешься|крови хочу)\b')
REPORT = re.compile(r'\b(?:сказал[аи]?|сказать|повтори|цитирую|если|например|говорил[аи]?|обозвал[аи]?|назвал[аи]?|будто|якобы|шучу|пошутил[а]?|пошутить|фраз[ау]|слово|не говори|не называй|как будто|не убью|не зарежу|не трону|что значит|ты думаешь)\b')
def offense(text):
    t=fold(text)
    if not t or REPORT.search(t) or re.search('[«»"]',str(text)):return 0
    if THREAT.search(t):return 3
    if PEACE.search(t):return -3
    if INSULT.search(t) or re.fullmatch(r'(?:(?:эй|ах|ну и|ах ты|да ты) )?'+SLUR,t):return 1
    return 0

def _meter(db,world,key,increment=0,write=False):
    """Per-save, per-reference. One point fades every two minutes."""
    try:
        now=int(time.time())
        with closing(db(world)) as c,c:
            c.execute('CREATE TABLE IF NOT EXISTS ru_temper(pair TEXT PRIMARY KEY, heat INTEGER, tick INTEGER)')
            row=c.execute('SELECT heat,tick FROM ru_temper WHERE pair=?',(key,)).fetchone()
            old=max(0,row[0]-max(0,now-row[1])//120) if row else 0
            value=min(4,max(0,old+increment))
            if write and increment:
                c.execute('INSERT OR REPLACE INTO ru_temper VALUES (?,?,?)',(key,value,now))
                if now%16==0:c.execute('DELETE FROM ru_temper WHERE tick<?',(now-600,))
            return value
    except Exception as exc:
        print('[RU temper] state unavailable',type(exc).__name__)
        return 0

def _nag(db,world,actor,token,write=False):
    try:
        now=int(time.time())
        with closing(db(world)) as c,c:
            c.execute('CREATE TABLE IF NOT EXISTS ru_nag(actor TEXT PRIMARY KEY, token TEXT, times INTEGER, tick INTEGER)')
            row=c.execute('SELECT token,times,tick FROM ru_nag WHERE actor=?',(actor,)).fetchone()
            n=1+row[1] if row and row[0]==token and now-75<=row[2]<=now else 1
            if write:
                c.execute('INSERT OR REPLACE INTO ru_nag VALUES(?,?,?,?)',(actor,token,n,now))
                if now%16==0:c.execute('DELETE FROM ru_nag WHERE tick<?',(now-120,))
            return n
    except Exception:return 0

def plan(db,world,data,words):
    a=data.get('target_data') or {}
    actor=ref(data)
    if not actor or actor!=ref(a) or data.get('deal_result'):return {},''
    raw=offense(words)
    direct=not data.get('ambient_speech')
    policy=str(data.get('ru_parley') or '')
    allowed=bool(data.get('ru_can_react')) and direct
    combat=bool(a.get('in_combat') or data.get('in_combat') or policy)
    key='p:'+actor
    delta=raw if allowed else 0
    phrase=fold(words)
    digest=hashlib.sha256(phrase.encode()).hexdigest()[:20] if allowed else ''
    nag=0
    if allowed and not combat and not delta and len(phrase)>=10 and not REPORT.search(phrase) and not re.search(
            r'\b(?:помоги|спасибо|задание|квест|скажи|пожалуйста|слышишь|привет|просьба|сколько|где|покажи|обмен|оружие|стой|подожди|микрофон|проверка)\b',phrase):
        nag=_nag(db,world,actor,digest)
    heat=_meter(db,world,key,delta) if allowed else 0
    hard=bool(a.get('is_vampire') or a.get('is_draugr') or float(a.get('disposition') or 50)<40 or
              re.search('бандит|разбойник|наемник|воин|bandit|warrior',fold(a.get('class'))+' '+fold(a.get('name'))))
    threshold=2 if hard else 3
    notes=[]
    if a.get('is_draugr'):
        notes.append('Ты разумный драугр, древний нордский страж погребальных залов. Говори на русском сурово и скупо, помни клятву и гробницу. Можешь торговаться за покой мёртвых. Без рычания и ремарок.')
    elif a.get('is_vampire'):
        notes.append('Ты вампир. Учитывай опасность, голод и выгоду, можешь дать путнику уйти. Не раскрывай свою природу без причины.')
    hostile=bool(allowed and delta>0 and heat>=threshold and not a.get('in_combat'))
    if nag>=3:
        notes.append('Путник повторяет одно и то же уже '+str(nag)+' раз. Если тебе надоело, предупреди его. Если ты уже предупреждал и действительно готов драться, скажи об этом прямо. Можешь отшутиться.')
    if policy in ('pause','peace'):
        if hostile:
            notes.append('Игрок сорвал передышку угрозой. Коротко ответь и готовься драться.')
        elif policy=='peace':
            notes.append('Вы уже договорились о временном мире. Поддержи разговор. Если на тебя снова нападут, можешь дать отпор.')
        elif heat>=2 and delta>=0:
            notes.append('Ты помнишь недавнее унижение. Откажись от мира, пока не извинился. Коротко потребуй извинения.')
        elif data.get('ru_armed'):
            notes.append('Ты на мгновение замешкался. Потребуй сначала убрать оружие. Путник успеет это сделать. Ты вправе отказаться от передышки, если это против твоих интересов.')
        else:
            notes.append('Путник убрал оружие, ты услышал просьбу об остановке боя. Скажи, согласен ли дать ему уйти. Если отказываешься, скажи прямо «никакого мира» или «не остановлюсь».')
    elif combat:
        notes.append('Бой продолжается. Не объявляй перемирие. Брось одну фразу до 8 слов, без тегов.')
    elif hostile:
        notes.append('Терпение лопнуло. Коротко ответь обидчику перед дракой. Не описывай последствия.')
    elif delta>0:
        notes.append('Это оскорбление задело тебя. Предупреди, что ещё одна выходка кончится плохо. Пока не нападай.')
    elif delta<0:notes.append('Игрок пытается сгладить ссору. Учитывай извинение.')
    elif heat:notes.append('Недавняя грубость ещё не забыта, ты настороже.')
    if allowed and not combat and not hostile:
        notes.append('Если свидетель сам начал ссору, можешь ответить именно ему. Учитывай услышанное и собственные обиды. Не провоцируй драки без повода.')
    if policy or hostile:notes.append('Одно короткое предложение, без тегов, ремарок и других действий.')
    return dict(actor=actor,key=key,digest=digest,nag=nag,delta=delta,heat=heat,hostile=hostile,policy=policy,allowed=allowed,combat=combat),'\n'.join(notes)

def feud(db,world,lines):
    # A duel requires two actual speakers, each directly antagonising the other.
    people={}
    for line in lines:
        if not isinstance(line,dict) or not line.get('text'):continue
        who=ref({'instance_id':line.get('speaker_id')})
        if not who:return {}
        people.setdefault(who,[]).append(line['text'])
    if len(people)!=2:return {}
    left,right=people
    key='f:'+':'.join(sorted(people))
    x,y=[offense(' '.join(t)) for t in people.values()]
    if x<0 or y<0:
        _meter(db,world,key,-4,True)
        return {}
    if min(x,y)<=0:return {}
    heat=_meter(db,world,key,2 if max(x,y)>=3 else 1,True)
    if heat<2:return {}
    attacker=left if x>y else right
    return {'kind':'rival','actor':attacker,'other':right if attacker==left else left}

def finish(db,world,turn,reply,aside):
    if not turn or not reply:return {}
    actor=turn['actor']
    if turn['delta']:_meter(db,world,turn['key'],turn['delta'],True)
    if turn['digest']:_nag(db,world,actor,turn['digest'],True)
    if turn['nag']>=4 and offense(reply)>=3:
        return {'kind':'challenge','actor':actor}
    if turn['hostile']:return {'kind':'challenge','actor':actor}
    if turn['policy']=='pause' and turn['allowed']:
        no=turn['heat']>=2 or REFUSAL.search(fold(reply)) or offense(reply)>=3
        return {'kind':'refuse' if no else 'yield','actor':actor}
    if not turn['combat'] and not turn['delta'] and aside and aside.get('invited_companion'):
        return feud(db,world,[{'speaker_id':actor,'text':reply},aside])
    return {}

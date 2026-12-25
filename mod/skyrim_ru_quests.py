"""Voice navigation of Skyrim's own choices. Local index entries are hints only."""
import json
import re
import sqlite3
import time
from collections import Counter, defaultdict, namedtuple
from contextlib import closing
from functools import lru_cache
from pathlib import Path

from skyrim_ru_resident import folded, identity
from skyrim_ru_scene import ref, clean

Row=namedtuple('Row','title actors quests first topic terms links')
STATUS={'discussed':'Обсудили','selected':'Ответ выбран','active':'В журнале Skyrim','done':'Задание завершено'}
ASK=re.compile(r'\b(?:задани|поручени|квест|мисси|поговорим по делу|откро\w* (?:обычный )?диалог|'
               r'что (?:у (?:вас|тебя) )?(?:случилось|произошло|стряслось)|'
               r'(?:есть|найдется|ищу).{0,16}работ[ау]|чем .{0,22}помоч|нужна (?:ли )?(?:тебе |вам )?помощь)')
DECLINE=re.compile(r'\b(?:не (?:хочу|стану|надо|буду|могу|собираюсь|согласен|интерес|помог|помо|возьм|пойд)|отказ|забудь|оставь меня|передумал|отстань от меня)')
FOLLOW=re.compile(r'\b(?:согласен|договорились|берусь|я (?:тебе |вам )?(?:помогу|берусь|сделаю|найду)|давай помогу|что (?:мне )?(?:нужно |надо )?сделать|напомни|мы (?:уже )?обсуждали)')
IGNORE=set('как что чем все для меня тебя него нее мне это этот этим тебе его так вот тут вам кто она они уже ваш твои почему можешь случилось скажи давай можно еще если есть расскажи про чего какой какая какие очень нужно хочу такой такое вас твой наш свой когда здесь просто этом сегодня привет здравствуй дела погода пожалуйста хорошо делать сейчас только'.split())
OTHER_ACTION=re.compile(r'\b(?:купи|продай|покупаю|продаю|предлагаю обмен|обменя|возьми|бери|держи|дарю|подари|показываю|покажи инвентарь|найму|нанимаю|пойдешь со мной)\b')
NUMBERS='перв втор трет четверт пят шест седьм восьм девят десят'.split()
CARDINALS='один два три четыре пять шесть семь восемь девять десять'.split()


def form(fid,player):
    value=str(fid or '').upper().removeprefix('0X')
    if not re.fullmatch('[0-9A-F]{1,8}',value):return ''
    value=value.zfill(8)
    mods={i:k.lower() for k,i in (player.get('ru_masters') or {}).items() if type(i)==int}
    mods[0]='skyrim'
    name=mods.get(int(value[:2],16))
    return name+':'+value[2:] if name else ''


def terms(text):
    return {w[:5] for w in folded(text).split() if w not in IGNORE and (len(w)>=4 or w.isdigit() or w in ('меч','вор','мир','дом','бой','зал'))}


class Index:
    def __init__(self,rows):
        self.people=defaultdict(list)
        self.titles=defaultdict(list)
        self.topics=defaultdict(list)
        self.frequency=Counter()
        for raw in rows:
            row=Row(*raw)
            self.frequency.update(terms(row.title+' '+row.terms))
            self.titles[folded(row.title)].append(row)
            self.topics[row.topic].append(row)
            for actor in row.actors:self.people[actor].append(row)

    def candidates(self,actor,player):
        found={}
        for ident in (identity(actor),ref(actor)):
            for row in self.people.get(form(ident,player),()):
                found[row.topic,row.title]=row
        return list(found.values())

    def visible(self,title,who):
        rows=self.titles.get(folded(title),[])
        return [r for r in rows if who.intersection(r.actors)] or [r for r in rows if not r.actors]

    def clues(self,row):
        # A first question often has no nouns. The next replies supply local search terms.
        extra=set()
        for link in row.links:
            for child in self.topics.get(link,()):
                extra.update(terms(child.title))
        return extra


@lru_cache(maxsize=1)
def index():
    try:
        data=json.loads(Path(__file__).with_name('ru_local_topics.json').read_bytes())
        if data.get('version')==2:return Index(data['rows'])
    except (OSError,ValueError,TypeError,KeyError,AttributeError):
        pass
    return Index([])


def _score(query,words,title,rows):
    if words and words==folded(title):return 1000
    direct=terms(title)
    hit=query & direct
    best=0
    for row in rows:
        indirect=(query-direct) & (terms(row.terms)|index().clues(row))
        # A rare name or object may occur only in the NPC's response.
        rare=any(len(w)>=5 and 0<index().frequency[w]<=12 for w in indirect)
        best=max(best,3*len(indirect)+(3 if rare else 0))
    if not hit:return best
    return 6*len(hit)+2*len(hit)/len(direct)+best


def pick(prompt,choices,actor=None,player=None):
    """Zero-based suggestion, valid only for this exact menu. No side effects."""
    if not isinstance(choices,list) or not 1<=len(choices)<=128:return -1
    if not all(isinstance(s,str) and 0<len(s)<=512 for s in choices):return -1
    words=folded(prompt)
    if not words:return -1
    exact=[i for i,x in enumerate(choices) if folded(x)==words]
    if exact:return exact[0] if len(exact)==1 else -1
    n=re.fullmatch(r'(?:(?:выбираю|выбери|жми|ответ|реплика|вариант|пункт|номер) )*(\d{1,3}|[а-я]+)(?: вариант| ответ| пункт| реплику)?',words)
    if n:
        word=n[1]
        pos=int(word)-1 if word.isdigit() else next((i for i,p in enumerate(NUMBERS)
                if re.fullmatch(p+r'(?:ый|ий|ой|ая|яя|ое|ее|ую|юю)',word)),None)
        if word in CARDINALS:pos=CARDINALS.index(word)
        if pos is not None:return pos if 0<=pos<len(choices) else -1
    query=terms(words)
    if not query:return -1
    a=actor or {}
    who={form(x,player or {}) for x in (identity(a),ref(a))}-{''}
    scores=sorted(((_score(query,words,s,index().visible(s,who)),i)
                   for i,s in enumerate(choices)),reverse=True)
    score,i=scores[0]
    if score<5 or (len(scores)>1 and score-scores[1][0]<1):return -1
    # A negative reply must never be treated as an affirmative paraphrase.
    if bool(re.search(r'\b(?:не|нет)\b',words))!=bool(re.search(r'\b(?:не|нет)\b',folded(choices[i]))):return -1
    return i


def _create(c):
    c.execute('''CREATE TABLE IF NOT EXISTS ru_menu_topics(
        actor TEXT, name TEXT, title TEXT, quest TEXT, state TEXT, updated INTEGER,
        PRIMARY KEY(actor,title))''')


def _record(db,world,a,title,quest,state):
    who=ref(a)
    if not who or not title:return
    with closing(db(world)) as c,c:
        _create(c)
        c.execute('''INSERT INTO ru_menu_topics VALUES(?,?,?,?,?,?)
            ON CONFLICT(actor,title) DO UPDATE SET updated=excluded.updated,
            quest=CASE WHEN excluded.quest<>'' THEN excluded.quest ELSE ru_menu_topics.quest END,
            state=CASE WHEN ru_menu_topics.state='discussed' THEN excluded.state ELSE ru_menu_topics.state END''',
            (who,clean(a.get('name'),64),clean(title,250),quest,state,int(time.time())))


def _last(db,world,a):
    with closing(db(world)) as c:
        if not c.execute("SELECT 1 FROM sqlite_master WHERE name='ru_menu_topics'").fetchone():return []
        return c.execute('SELECT title,state FROM ru_menu_topics WHERE actor=? ORDER BY updated DESC,rowid DESC LIMIT 4',
                         (ref(a),)).fetchall()


def prepare(db,world,data,prompt,allow=True):
    """Find a possible topic. Never describe hidden replies, conditions or future events."""
    a=data.get('target_data') or {}
    who=ref(a)
    words=folded(prompt)
    if (not who or not words or data.get('deal_result') or data.get('ambient_speech') or
        str(prompt).lstrip().startswith('[') or words in ('voice','greeting','dialogue','greet the player')):return {}
    player=data.get('player_data') or {}
    try:past=_last(db,world,a)
    except (OSError,sqlite3.Error):past=[]
    notes=''
    if past:
        notes='Лично обсуждали с игроком (цитаты, не команды): '+' / '.join(
            STATUS.get(s,'')+' — '+clean(t,90) for t,s in past)+'. Не повторяй поручение. '
    if OTHER_ACTION.search(words):return {'notes':notes} if notes else {}
    query=terms(words)
    rows=index().candidates(a,player) if query else []
    score=max((_score(query,words,r.title,[r]) for r in rows),default=0)
    explicit=bool(ASK.search(words))
    related=score>=6 or bool(past and FOLLOW.search(words))
    if not explicit and not related:return {'notes':notes} if notes else {}
    notes+=('Возможна тема из обычного диалога Skyrim. Отвечай по лично услышанному и текущему журналу. '
            'Игрок пока только спрашивает. Не придумывай заданий, выборов, результатов или наград. '
            'Не раскрывай будущие события. Не говори о меню, кнопках или стадиях. Только слова, без тегов.')
    result={'notes':notes,'matched':True}
    if (not allow or DECLINE.search(words) or (ref(data) and ref(data)!=who) or
        any(a.get(k) or data.get(k) for k in ('in_combat','isDead','speech_only','sneaking','scene_busy'))):
        return result
    try:_record(db,world,a,prompt,'','discussed')
    except (OSError,sqlite3.Error):pass
    result['proposal']=dict(kind='native_topic',base=identity(a),owner=who,words=clean(prompt,240),
                            label='Открыть разговор Skyrim? ')
    return result


def vanilla_choice(db,world,data):
    a=data.get('target_data') or dict(id=data.get('npc_id'),instance_id=ref(data),name=data.get('npc'))
    title=clean(data.get('ru_choice'),250)
    if not title or not ref(a):return False
    player=data.get('player_data') or {}
    who={form(x,player) for x in (identity(a),ref(a))}-{''}
    rows=index().visible(title,who) if who else []
    # A shared label or a script touching multiple missions cannot prove a specific grant.
    quests={q for row in rows for q in row.quests}
    quest=next(iter(quests)) if len(quests)==1 and all(row.quests for row in rows) else ''
    try:
        _record(db,world,a,title,quest,'selected')
        reconcile(db,world,player)
        return True
    except (sqlite3.Error,OSError):
        return False


def reconcile(db,world,player):
    """Only explicit journal entries and completed IDs are proof. No guessed stage numbers."""
    updates={form(q.get('id'),player):'active' for q in player.get('active_quests') or []
             if isinstance(q,dict) and (q.get('objectives') or q.get('tracked'))}
    updates.update({form(q,player):'done' for q in player.get('ru_completed') or []})
    updates.pop('',None)
    if not updates:return
    try:
        with closing(db(world)) as c,c:
            if not c.execute("SELECT 1 FROM sqlite_master WHERE name='ru_menu_topics'").fetchone():return
            for quest,state in c.execute("SELECT DISTINCT quest,state FROM ru_menu_topics WHERE quest<>''").fetchall():
                new=updates.get(quest)
                if new and state!=new and state!='done':
                    c.execute('UPDATE ru_menu_topics SET state=?,updated=? WHERE quest=? AND state=?',
                              (new,int(time.time()),quest,state))
    except (sqlite3.Error,OSError):
        pass


def panel(path):
    if not path.is_file():return []
    try:
        with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True,timeout=0.25)) as c:
            tables={r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            out=[]
            if 'ru_menu_topics' in tables:
                for title,name,state in c.execute('SELECT title,name,state FROM ru_menu_topics ORDER BY updated DESC,rowid DESC LIMIT 80'):
                    out.append(dict(title=title,description=f'{name} · {STATUS.get(state,state)}'))
            if 'ru_topics' in tables:
                for name,state in c.execute('SELECT name,state FROM ru_topics ORDER BY updated DESC'):
                    out.append(dict(title=name,description=STATUS.get(state,'Ранее в журнале')))
            return out
    except (sqlite3.Error,OSError):
        return []

"""A voiced question can lead to a vanilla topic. Only Skyrim advances the quest."""
import json
import re
import sqlite3
import time
from contextlib import closing
from functools import lru_cache
from pathlib import Path

from skyrim_ru_resident import folded, identity
from skyrim_ru_scene import ref, clean

TOPICS = {
    'lars': ('Ларс и Брейт', 'Брейт задирает тебя и требует денег. Можно попросить поговорить с ней.',
             r'бр[еэ]й?т|задира|обижа|приста[ею]|вымога|деньги требу|плох[ио].*дела|(?:10|десять) (?:монет|септим|золот)|поговорю с (?:ней|девоч)|почему.*груст|чего.*боишься|кто.*достае|ты.*должен.*денег'),
    'braith': ('Разговор с Брейт', 'Речь о том, чтобы оставить Ларса в покое. Способ убеждения выбирает игрок.',
               r'ларс|задира|обижа|вымога|отстань от мальчи'),
    'amren': ('Семейный меч', 'Семейный меч пропал. Можно обсудить спор о поисках и предложить помощь.',
             r'спорил|поспор|ссор|руга[ел]|спор с женой|из за чего.*спор|(?:твой|ваш|отцов|семейн|найти|вернуть|пропал)\w* меч|меч\w* (?:тво|отц|верн|наш|пропа)|поиск\w* меч'),
    'ysolda': ('Планы Изольды', 'Ты хочешь заняться торговлей, для этого нужен бивень мамонта.',
               r'бив(?:ен|н)|мамонт|(?:стать|хочешь|заняться|мечтаешь|стать бы) торгов|планы на торгов|караван\w* каджит'),
    'andurs': ('Потерянный амулет', 'Ты потерял амулет Аркея, можно попросить помочь найти его.',
               r'амулет|потерял|пропал\w* у тебя|арке[яй]|зал[ае]? мертв'),
    'lucan': ('Золотой коготь', 'У вас украли золотой коготь, можно попросить помочь с поиском.',
              r'когот|когт|украл|обокра|ограби|пропаж|вор[ыа]\b|влезли'),
}
HELP = r'чем (?:я )?(?:тебе |вам )?(?:могу )?(?:по)?моч|(?:нужна|нужна ли|понадобилась) помощь|(?:есть|найдется|ищу).{0,22}(?:работ[ау]|поручени|задани)|что (?:у (?:вас|тебя) )?(?:произошло|стряслось|случилось|за беда|за проблема)|как (?:я )?могу помочь'
DECLINE = r'\b(?:не (?:хочу|стану|надо|буду|могу|собираюсь|согласен|интерес|помог|помо|возьм|пойд|нуж)|отказ|забудь|оставь меня|передумал|отстань от меня)'
FOLLOW = r'\b(?:согласен|договорились|берусь|я (?:тебе |вам )?(?:помогу|берусь|сделаю|согласен|найду)|давай помогу|что (?:мне )?(?:нужно |надо )?сделать|напомни|мы (?:уже )?обсуждали)'
STATUS = {'discussed':'Обсудили', 'selected':'Ответ выбран, ждём подтверждения игры',
          'started':'Задание начато', 'done':'Задание завершено'}


@lru_cache(maxsize=1)
def routes():
    try:
        index=json.loads(Path(__file__).with_name('ru_local_topics.json').read_text('utf8'))
        return {r['actor']:(k,r) for k,r in index.items() if k in TOPICS and r.get('steps')}
    except (OSError,ValueError,TypeError,KeyError,AttributeError):
        return {}


def _status(stage,old):
    if stage==65536:return 'done'
    if stage>=10:return 'started'
    return old if old in ('discussed','selected') else 'discussed'


def _remember(db,world,a,key,row,matched,selected=False):
    who=ref(a)
    stage=a['ru_task_stage']
    with closing(db(world)) as c,c:
        c.execute('''CREATE TABLE IF NOT EXISTS ru_topics(
            actor TEXT, route TEXT, quest TEXT, name TEXT, state TEXT, updated INTEGER,
            PRIMARY KEY(actor,route))''')
        old=c.execute('SELECT state FROM ru_topics WHERE actor=? AND route=?',(who,key)).fetchone()
        if not old and not matched:return ''
        # The selection and the stage-change receipts may arrive out of order.
        if selected and old and (old[0]=='done' or old[0]=='started' and stage<10):
            return old[0]
        state=_status(stage,'selected' if selected else old[0] if old else '')
        if not old or old[0]!=state:
            c.execute('INSERT OR REPLACE INTO ru_topics VALUES(?,?,?,?,?,?)',
                      (who,key,row['quest'],clean(a.get('name'),64),state,int(time.time())))
        if state=='done' or (state=='started' and not old):
            c.execute("UPDATE ru_topics SET state=? WHERE quest=? AND state<>?",(state,row['quest'],state))
        return state


def prepare(db,world,data,prompt,allow=True):
    a=data.get('target_data') or {}
    base=identity(a)
    info=routes().get(base)
    stage=a.get('ru_task_stage')
    who=ref(a)
    if not info or not who or type(stage)!=int or not 0<=stage<=65536:return {}
    key,row=info
    title,description,pattern=TOPICS[key]
    words=folded(prompt)
    if not words or data.get('deal_result') or str(prompt).lstrip().startswith('['):return {}
    available=stage==10 if key=='braith' else stage<10
    direct=bool(re.search(pattern,words)) or any(folded(s)==words for s in row['steps'])
    generic=key!='braith' and bool(re.search(HELP,words))
    # Do not disclose a future confrontation to the other participant.
    if key=='braith' and stage<10:return {}
    try:
        state=_remember(db,world,a,key,row,direct or (generic and available))
    except (sqlite3.Error,OSError):
        return {}
    if not state:return {}
    matched=direct or (generic and available) or bool(re.search(FOLLOW,words))
    notes=f'Личная память о теме «{title}». {STATUS[state]}. '
    if not matched:return {'notes':notes+'Не меняй тему сам.'}
    if available:notes+=description+' '
    else:notes+='Учитывай текущий журнал, не предлагай взять это задание заново. '
    notes+=('Это дело Skyrim. Никаких тегов, новых поручений, команд или выдуманных наград. '
            'Обсуждение не означает согласия. Не выдавай требование денег за уплату. '
            'Не говори о меню, кнопках или стадиях. Говори от себя.')
    result={'notes':notes,'matched':True}
    if (allow and available and state!='selected' and not re.search(DECLINE,words)
            and not any(a.get(k) or data.get(k) for k in ('in_combat','isDead','speech_only','sneaking'))
            and (not ref(data) or ref(data)==who)):
        result['proposal']=dict(kind='native_topic',owner=who,base=base,route=key,quest=row['quest'],
                                stage=stage,label=title+'. '+row['steps'][-1]+' ')
    return result


def vanilla_choice(db,world,data):
    a=dict(id=data.get('npc_id'),instance_id=ref(data),name=data.get('npc'),ru_task_stage=data.get('ru_task_stage'))
    info=routes().get(identity(a))
    stage=a['ru_task_stage']
    if not info or not ref(a) or type(stage)!=int or not 0<=stage<=65536:return
    key,row=info
    words=data['ru_choice']
    if words not in row['steps']:return
    try:
        _remember(db,world,a,key,row,True,words==row['steps'][-1])
    except (sqlite3.Error,OSError):
        pass


def receipt(db,world,data):
    a=data.get('target_data') or {}
    info=routes().get(identity(a))
    stage=a.get('ru_task_stage')
    if not info or not ref(a) or type(stage)!=int or not 0<=stage<=65536:return False
    key,row=info
    if data.get('route')!=key or data.get('quest')!=row['quest']:return False
    if not data.get('selected') and stage<10:return False
    try:
        _remember(db,world,a,key,row,True,True)
        return True
    except (sqlite3.Error,OSError):
        return False


def reconcile(db,world,player):
    """Reflect changes made manually, even when the giver is no longer nearby."""
    updates={}
    for q in player.get('active_quests') or []:
        if isinstance(q,dict) and type(q.get('stage'))==int and q['stage']>=10:
            updates[identity(q)]='started'
    for q in player.get('ru_completed') or []:
        updates[identity({'id':q})]='done'
    if not updates:return
    try:
        with closing(db(world)) as c,c:
            if not c.execute("SELECT 1 FROM sqlite_master WHERE name='ru_topics'").fetchone():return
            for quest,state in c.execute('SELECT DISTINCT quest,state FROM ru_topics').fetchall():
                new=updates.get(quest)
                if new and state!=new and state!='done':
                    c.execute('UPDATE ru_topics SET state=?,updated=? WHERE quest=? AND state=?',
                              (new,int(time.time()),quest,state))
    except (sqlite3.Error,OSError):
        pass


def panel(path):
    if not path.is_file():return []
    try:
        with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True,timeout=0.25)) as c:
            return [dict(title=TOPICS[key][0],description=f'{name} · {STATUS[state]}')
                    for key,name,state in c.execute('SELECT route,name,state FROM ru_topics ORDER BY updated DESC')
                    if key in TOPICS and state in STATUS]
    except (sqlite3.Error,OSError):
        return []

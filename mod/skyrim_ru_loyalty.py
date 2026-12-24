"""Personal goodwill in this game's memory DB. Only a native transfer receipt can award a gift."""
from contextlib import closing
import re
from skyrim_ru_scene import ref,clean
from skyrim_ru_resident import identity,cast

def _schema(c):
    c.execute('''CREATE TABLE IF NOT EXISTS ru_goodwill(
        actor TEXT PRIMARY KEY, base TEXT NOT NULL, gifts INTEGER NOT NULL,
        credit INTEGER NOT NULL, hurt INTEGER NOT NULL, last_item TEXT NOT NULL,
        last_count INTEGER NOT NULL, label TEXT NOT NULL, first_gift TEXT NOT NULL)''')
    c.execute('CREATE TABLE IF NOT EXISTS ru_gift_receipt(token TEXT PRIMARY KEY)')

def _row(c,who,base):
    row=c.execute('SELECT gifts,credit,hurt,last_item,last_count,label,first_gift FROM ru_goodwill WHERE actor=? AND base=?',(who,base)).fetchone()
    return row or (0,0,0,'',0,'','')

def _write(c,who,base,fields):
    c.execute('INSERT OR REPLACE INTO ru_goodwill VALUES (?,?,?,?,?,?,?,?,?)',(who,base,*fields))

def _tone(base):
    t=(cast().get(base) or {}).get('temper') or []
    if len(t)<4:return 'ordinary'
    if t[3]==3:return 'principled'
    if t[3]==0:return 'pragmatic'
    return 'ordinary'

def _gift_name(item,n,label):
    if item=='0000000F':
        end='ов' if 11<=n%100<=14 else ('' if n%10==1 else ('а' if n%10 in (2,3,4) else 'ов'))
        return str(n)+' септим'+end
    return '«'+label+'»'+(' × '+str(n) if n>1 else '')

def accept(db,world,note):
    if not isinstance(note,dict) or not world or world in ('default','helgen_mic'):return False
    who=ref(note)
    base=identity(note)
    token=note.get('token')
    item=note.get('item')
    n=note.get('count')
    gold=item=='0000000F'
    label=clean(note.get('name'),72)
    if (not who or not base or base=='00000000' or not isinstance(token,str) or
        not re.fullmatch(who+r'_\d{1,20}_\d{1,20}',token) or not isinstance(item,str) or
        not re.fullmatch('[A-F0-9]{8}',item) or item=='00000000' or (not gold and not label) or
        type(n) is not int or not 1<=n<=(99999 if gold else 100)):return False
    try:
        with closing(db(world)) as c,c:
            _schema(c)
            if not c.execute('INSERT OR IGNORE INTO ru_gift_receipt VALUES (?)',(token,)).rowcount:return False
            count,points,hurt,last,qty,_,first=_row(c,who,base)
            # Even a small present matters. Larger sums have diminishing returns.
            # Repeated identical donations remain memorable without farming trust.
            value=1 if gold and n<10 else 2
            tone=_tone(base)
            if gold and tone=='pragmatic' and n>=10:value=3
            if gold and tone=='principled':value=1
            if count:value=min(1,value)
            if last==item and (not gold or n<=qty):value=0
            name=_gift_name(item,n,label)
            _write(c,who,base,(count+1,min(5,points+value),hurt,item,n,label,first or name))
        return True
    except Exception as exc:
        print('[RU goodwill] receipt unavailable',type(exc).__name__)
        return False

def response_to(words,data,turn):
    """Guards and followers may resent abuse even where starting combat is forbidden."""
    if data.get('ambient_speech') or data.get('deal_result') or not turn.get('actor'):return 0
    from skyrim_ru_temper import offense
    delta=offense(words)
    if delta<0 and not re.search(r'\b(?:прости\w*|извини\w*|прошу прощения|погорячил\w*|виноват\w*|не хотел\w* обидеть)\b',words,re.I):return 0
    return delta

def conduct(db,world,data,turn,delta):
    """Use the existing direct insult/threat detector. An apology can repair harm only."""
    a=data.get('target_data') or {}
    who=ref(a)
    base=identity(a)
    if (not delta or not who or not base or ref(data)!=who or turn.get('actor')!=who or
        data.get('ambient_speech') or data.get('deal_result')):return
    try:
        with closing(db(world)) as c,c:
            _schema(c)
            c.execute('INSERT OR IGNORE INTO ru_goodwill VALUES (?,?,0,0,0,?,0,?,?)',(who,base,'','',''))
            count,points,hurt,item,n,label,first=_row(c,who,base)
            hurt=min(7,max(0,hurt+(min(delta,3) if delta>0 else -1)))
            _write(c,who,base,(count,points,hurt,item,n,label,first))
    except Exception as exc:print('[RU goodwill] conduct unavailable',type(exc).__name__)

def perspective(db,world,a):
    who=ref(a)
    base=identity(a)
    if not who or not base:return 0,''
    try:
        with closing(db(world)) as c,c:
            if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='ru_goodwill'").fetchone():return 0,''
            count,points,hurt,item,n,label,first=_row(c,who,base)
    except Exception as exc:
        print('[RU goodwill] recall unavailable',type(exc).__name__)
        return 0,''
    if not (count or hurt):return 0,''
    trust=points-hurt
    lines=[]
    if count:
        name=_gift_name(item,n,label)
        lines.append('Личная память. Ты уже принял в подарок от игрока '+name+'. Передача подтверждена, всё у тебя. Не требуй передать это ещё раз.')
        if count>1 and first!=name:lines.append('Первым подарком было '+first+'.')
        if count>1:lines.append('Подношения повторялись. Не позволяй купить твоё послушание.')
        if a.get('hold_guard'):lines.append('На службе отличай благодарность от подкупа. Служебный долг остаётся.')
        elif _tone(base)=='principled':lines.append('Цени жест, но не поступайся принципами ради монет.')
        elif _tone(base)=='pragmatic':lines.append('Щедрость для тебя весомый довод помочь, риск оцени сам.')
    if hurt:lines.append('Ты помнишь грубость игрока. Доверие пошатнулось.')
    if trust>0:
        lines.append(('Доверяешь ему заметно больше.' if trust>=3 else 'Ты к нему немного теплее.')+' Охотнее поделись советом, окажи посильную услугу или предложи честные условия.')
    elif trust<0:lines.append('Держись настороже. Для рискованной просьбы потребуй вескую причину.')
    else:lines.append('Благодарность не перевесила обиду.')
    lines.append('Покажи отношение манерой ответа. Не вспоминай подарок вслух каждый раз. Согласие и решения остаются твоими.')
    return trust,' '.join(lines)

def story_context(data,words):
    """Small, read-only view. No QUEST tags, no journal writes and no future stages."""
    from skyrim_ru_journal import decode,key,words as lex
    player=data.get('player_data') or {}
    a=data.get('target_data') or {}
    mods,rows,_=decode(player)
    actor={key(x,mods) for x in (ref(a),identity(a)) if x}-{''}
    ask=lex(words)
    name=lex(a.get('name',''))
    selected=[]
    for row in rows:
        topic=lex(row['title']+' '+' '.join(row['targets']))
        role=bool(actor.intersection(row['actors']) or name&topic)
        relevance=len(ask&topic)
        if not (role or relevance or row['tracked']):continue
        detail=role or bool(a.get('isTeammate') or data.get('story_companion'))
        line='«'+row['title']+'»'
        if detail and row['targets']:line+=' — сейчас '+' / '.join(row['targets'][:2])
        if detail and row['note']:line+=' — по последней записи '+row['note'][:190]
        if not detail:line+=' (знаешь только то, что видно или сказано вслух)'
        selected.append((int(role)*50+min(5,relevance)*9+int(row['tracked'])*6,line))
    return ' '.join(text for _,text in sorted(selected,reverse=True)[:2])

def story_line(text):
    # Even a malformed answer cannot issue a command. Deflect a plain spoken
    # promise to leave the scene, change a quest or start a separate deal.
    line=text.lower().replace('ё','е')
    if re.search(r'\b(?:не (?:пойду|уйду|могу|буду|дам|возьму|бр[оа]шу|отдам|покину)|никуда не|не сейчас|некогда)\b',line):return text
    if re.search(r'\b(?:я с тобой|иду за тобой|пойду (?:за тобой|с тобой)|бросаю пост|покидаю пост|ухожу с поста|я твой спутник|я в (?:банде|отряде)|вступаю в|(?:я )?отдаю|перевожу тебе|(?:беру|даю) тебе|сделка заключена|задание (?:завершено|выполнено|закрыто)|квест|стадия задания|штраф снят|принимаю (?:золото|подарок))\b',line):
        return 'Сейчас важнее то, что происходит здесь.'
    return text

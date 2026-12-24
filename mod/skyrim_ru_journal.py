"""Live LE journal -> role-specific dialogue and evidence for linked local errands."""
from __future__ import annotations
from contextlib import closing
from functools import lru_cache
import json,re,struct,threading
from pathlib import Path
from skyrim_ru_scene import ref,clean

HOME=Path(__file__).parent
_BOOK=HOME/'skyrim_ru_journal_index.json'
STRINGS=HOME/'Data/Strings'
OFFICIAL=('Skyrim','Update','Dawnguard','HearthFires','Dragonborn')
FOCUS=re.compile(r'задани|поручен|текущ|куда (?:идти|пойд|теперь)|что (?:нам |мне )?(?:делать|дальше|осталось)|квест|цель|задач|дело|работ|закончил|награ[дт]|выполнил|отмечен|поход|идём|разобрал|помог|помощ|сопровод|идти со мной',re.I)
def words(text):
    return {w[:5] for w in re.findall('[а-яё]{4,}',str(text).casefold().replace('ё','е')) if w not in ('пойти','поговорить','нужно','надо','снова','помоги','теперь','идти','найти','стражник','этого','чтобы','тебя','быть','задание','дальше','квест')}
def safe(s,n=180):
    line=re.sub(r'<[^>]*>','…',str(s or ''))
    line=clean(line,n)
    return line if re.search('[а-яёa-z]',line,re.I) else ''
@lru_cache(maxsize=1)
def book():
    try:return json.loads(_BOOK.read_text(encoding="utf-8"))
    except (OSError,ValueError):return {}
@lru_cache(maxsize=10)
def table(mod,ext):
    if mod not in OFFICIAL:return {},b''
    try:
        data=(STRINGS/(mod+'_Russian.'+ext)).read_bytes()
        count,size=struct.unpack_from('<II',data)
        end=8+8*count
        if end+size!=len(data):return {},b''
        return dict(struct.iter_unpack('<II',data[8:end])),data[end:]
    except (OSError,struct.error):return {},b''
def warm():
    def cache():
        book()
        for mod in OFFICIAL:
            for ext in ('STRINGS','DLSTRINGS'):table(mod,ext)
    threading.Thread(target=cache,daemon=True,name='ru-journal').start()
@lru_cache(maxsize=2400)
def local(mod,idx,n=90):
    offsets,raw=table(mod,'STRINGS' if n==90 else 'DLSTRINGS')
    if idx not in offsets:return ''
    start=offsets[idx]+(0 if n==90 else 4)
    if start>=len(raw):return ''
    piece=raw[start:start+1600].split(b'\0',1)[0]
    return safe(piece.decode('cp1251','replace'),n)
def key(fid,mods):
    form=str(fid or '').casefold().removeprefix('0x')
    if not re.fullmatch('[a-f0-9]{1,8}',form):return ''
    form=form.zfill(8)
    mod=mods.get(int(form[:2],16))
    return mod+':'+form[2:].upper() if mod else ''
def decode(player):
    mods={num:mod.lower() for mod,num in (player.get('ru_masters') or {}).items() if mod in OFFICIAL and type(num) is int and 0<=num<=254}
    mods[0]='skyrim'
    finished={key(f,mods) for f in player.get('ru_completed',[]) if f}
    finished.discard('')
    rows=[]
    for q in (player.get('active_quests') or [])[:160]:
        if not isinstance(q,dict):continue
        ident=key(q.get('id'),mods)
        if ident and ident in finished:continue
        mod,tid,index,refs=book().get(ident,['',0,{},[]])
        stage=str(q.get('stage') or '0')
        caption=local(mod,tid) if mod else ''
        title=caption or safe(q.get('title') or q.get('name'),90)
        if not title:continue
        targets=[safe(x.get('text') if isinstance(x,dict) else x,130) for x in (q.get('objectives') or []) if not isinstance(x,dict) or (x.get('displayed',True) and not x.get('completed') and not x.get('failed'))]
        targets=[x for x in targets if x and '…' not in x][:3]
        note=local(mod,index[stage],340) if stage in index else ''
        # Alternative branches and unresolved alias/condition text cannot be used as evidence.
        if '…' in note:note=''
        rows.append(dict(id=ident,stage=stage,title=title,tracked=bool(q.get('tracked')),targets=targets,note=note,actors=refs))
    return mods,rows,finished
def history(db,world,rows,done,owner,giver):
    updates={}
    errands=[]
    with closing(db(world)) as c,c:
        c.execute('CREATE TABLE IF NOT EXISTS ru_journal_seen (qid TEXT PRIMARY KEY, phase TEXT NOT NULL, changed INTEGER NOT NULL)')
        old={k:(p,i) for k,p,i in c.execute('SELECT qid,phase,changed FROM ru_journal_seen')}
        stamp=1+max([i for _,i in old.values()]+[0])
        for r in rows:
            k=r['id']
            if not k:continue
            val=r['stage']+'|'+' '.join(r['targets'])
            if k not in old or old[k][0]!=val:
                updates[k]=(val,stamp if k in old else 0)
                if k in old:r['updated']=True
        for k in done:
            if k in old and old[k][0]!='done':updates[k]=('done',stamp)
        if updates:
            c.executemany('INSERT OR REPLACE INTO ru_journal_seen(qid,phase,changed) VALUES (?,?,?)',
                          [(k,p,i) for k,(p,i) in updates.items()])
        old.update(updates)
        for k,t,objective,status,who,meta in c.execute(
            "SELECT quest_id,title,description,status,giver_npc_id,player_involvement FROM custom_quests ORDER BY created_at DESC LIMIT 200"):
            if not t:continue
            bind={}
            if str(meta).startswith('RUQ:'):
                try:bind=json.loads(meta[4:])
                except ValueError:continue
            same=bool(owner and owner==bind['owner']) if bind.get('owner') else bool(giver and str(who)==str(giver))
            errands.append(dict(qid=k,title=t,task=objective,status=status,same=same,link=bind.get('quest','')))
    return old,errands
def describe(db,world,data,prompt,giver='',cast=()):
    try:return _describe(db,world,data,prompt,giver,cast)
    except Exception as e:
        print('[RU journal] unavailable:',type(e).__name__,flush=True)
        return '',{}
def _describe(db,world,data,prompt,giver,cast):
    player=data.get('player_data') or {}
    target=data.get('target_data') or {}
    owner=ref(data) or ref(target)
    mods,rows,done=decode(player)
    old,tasks=history(db,world,rows,done,owner,giver)
    actors=[x for x in cast if isinstance(x,dict)] if cast else [target]
    aliases={key(fid,mods) for a in actors for fid in (a.get('id'),a.get('instance_id'),a.get('refId')) if fid}
    if not cast:aliases.update([key(data.get('npc_id'),mods),key(owner,mods)])
    aliases.discard('')
    companion=bool(target.get('isTeammate') or target.get('travel')=='with')
    query=words(prompt)
    where=words(player.get('cell'))
    identity=words(' '.join(str(a.get('name','')) for a in actors))
    inquiry=bool(FOCUS.search(str(prompt)))
    open_jobs=[t for t in tasks if t['same'] and t['status'] in ('offered','active','accepted','in_progress')]
    linked={t['link'] for t in open_jobs if t['link']}
    state={'owner':owner,'active':{},'completed':done,'tasks':tasks,'titles':{r['title'].casefold() for r in rows}}
    ranked=[]
    for r in rows:
        label=words(r['title'])
        topic=label|words(r['note']+' '+' '.join(r['targets']))
        direct=bool(query&topic)
        participates=bool(aliases.intersection(r['actors']) or identity&topic)
        local_area=bool(where&topic)
        agenda=r['id'] in linked
        if cast and not (participates and (direct or local_area)):continue
        if not (direct or agenda or participates or companion or (inquiry and (r['tracked'] or local_area))):continue
        if not (direct or agenda or participates or r['tracked'] or local_area or (companion and inquiry)):continue
        score=100*agenda+70*len(query&label)+20*len(query&topic)+45*r['tracked']+33*participates+8*local_area+10*bool(r.get('updated'))
        detail=bool(not cast and (companion or participates or direct or agenda))
        item='«'+r['title']+'»'
        if r['tracked']:item+=' (отмечено игроком)'
        if r.get('updated'):item+=' (обновилось)'
        if participates:item+=' (ты связан с делом, учитывай свою роль)'
        if detail and r['targets']:item+=' — текущая цель: '+' / '.join(r['targets'])
        if detail and r['note']:item+=' — запись игрока: '+r['note']
        if not detail and not cast:item+=' — частных подробностей ты не знаешь'
        ranked.append((score,item,r['id']))
    notes=[]
    for idx,(_,line,k) in enumerate(sorted(ranked,reverse=True)[:1 if cast else 3],1):
        slot='Q'+str(idx)
        if k and k in book() and not cast:state['active'][slot]=k
        notes.append((slot+' ' if slot in state['active'] else '')+line)
    after=[]
    for k in done:
        record=book().get(k)
        if not record:continue
        mod,tid,_,refs=record
        relation=bool(aliases.intersection(refs))
        recent=old.get(k,('',0))[1]
        if not (k in linked or query or relation or (companion and recent)):continue
        title=local(mod,tid)
        if not title:continue
        hit=bool(query&words(title))
        if not (k in linked or (relation and (recent or hit or inquiry)) or (companion and (hit or recent)) or (hit and not cast)):continue
        if cast and not relation:continue
        after.append((int(k in linked)*100+int(hit)*50+int(relation)*5,recent,title))
    for _,_,name in sorted(after,reverse=True)[:2]:
        notes.append('Завершено в Skyrim: «'+name+'». Не предлагай заново, итог развилки неизвестен без свидетельств.')
        state['titles'].add(name.casefold())
    if not cast:
        for t in open_jobs[:4]:
            desc='Твоё поручение «'+safe(t['title'],80)+'»: '+safe(t['task'],150)
            if t['link']:
                if t['link'] in done:desc+=' — Skyrim подтвердил выполнение. При сдаче прими отчёт.'
                else:desc+=' — завершение в Skyrim не подтверждено. Не засчитывай со слов.'
            notes.append(desc)
        for t in [x for x in tasks if x['same'] and x['status']=='completed'][:2]:
            notes.append('Ты уже принял работу «'+safe(t['title'],80)+'». Не выдавай её заново.')
    if not notes:return '',state
    lead=('Факты на данный ход важнее старых пересказов. Важны для решений, цены, доверия, помощи и выбора пути. '
          'Реагируй по роли. Спутник знает общую цель, посторонний знает только публичное, собственный опыт и услышанное. '
          'Дневник игрока — контекст для отыгрыша, не твои личные знания. Не читай его вслух. Не раскрывай будущие события. '
          'Не называй коды Q, стадии или механику. Не утверждай, что изменил ход сюжета. '
          'Если просят направление, назови только ближайшую подтверждённую цель. Если дело завершено и новой цели нет, не придумывай следующий шаг или сдачу. Личный совет обозначь как догадку, давай лишь по просьбе.')
    if not cast and state['active']:
        lead+=' Если по договорённости поручаешь довести текущее дело Skyrim до конца, добавь его код в конце тега, например [QUEST: Доклад разведчика|Закончи дело и доложи мне|Q1]. Только для завершения всего указанного дела.'
    if open_jobs:
        lead+=' При доказанной сдаче своего поручения добавь [QUEST_COMPLETE: точное название].'
    return lead+'\n'+'\n'.join(notes),state

def validate(actions,state):
    out=[]
    for a in actions:
        kind=a.get('action')
        if kind not in ('organic_quest','complete_quest'):out.append(a);continue
        if not state or not state.get('owner'):continue
        title=safe(a.get('title'),80)
        if not title or title.casefold() in state['titles']:continue
        same=[t for t in state['tasks'] if t['title'].strip().casefold()==title.casefold() and t['same']]
        if kind=='organic_quest':
            if same:continue
            goal,_,code=str(a.get('objective','')).partition('|')
            code=code.strip().upper()
            link=state['active'].get(code,'')
            if not goal.strip() or (code and not link):continue
            out.append(dict(a,title=title,objective=goal.strip(),ru_bind='RUQ:'+json.dumps({'owner':state['owner'],'quest':link},separators=(',',':'))))
        else:
            if len(same)!=1:continue
            t=same[0]
            if t['status'] not in ('offered','active','accepted','in_progress'):continue
            if t['link'] and t['link'] not in state['completed']:continue
            out.append(dict(a,title=t['title'],ru_qid=t['qid']))
    return out

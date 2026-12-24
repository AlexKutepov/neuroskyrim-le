"""Skyrim LE dialogue offers. The model picks visible slots, never console commands."""
from __future__ import annotations

import re
import skyrim_ru_resident as resident
from sentient_core.actions import is_protected_quest_item
from skyrim_ru_scene import ref, clean

TAG = re.compile(r'\[\s*PACT\s*:\s*([^\[\]\r\n]{1,60})\]',re.I)
GOLD = "0000000F"
def form(item):
    key = str(item.get('formId', '')).upper().removeprefix('0X')
    return key.zfill(8) if re.fullmatch('[0-9A-F]{1,8}', key) else ''

def catalog(actor, side, words):
    safe = {}
    terms = [w[:4] for w in re.findall('[а-яё]{4,}', words.casefold())]
    for obj in actor.get('inventory') or []:
        if not isinstance(obj,dict):continue
        fid = form(obj)
        if not fid or fid=='00000000' or obj.get('equipped') or obj.get('tradeable') is not True:continue
        if obj.get('quest') or obj.get('questItem') or obj.get('stolen'):continue
        if is_protected_quest_item(str(obj.get('id') or '')) or is_protected_quest_item(fid):continue
        count=obj.get('count')
        if type(count)!=int or not 1<=count<=2147483647:continue
        name='золото' if fid==GOLD else clean(obj.get('name'),40)
        if not name or fid in safe:continue
        safe[fid]={'id':fid,'count':count,'name':name}
    gold=safe.pop(GOLD,None)
    slots={side+'0':gold} if gold else {}
    ordered=sorted(safe.values(),key=lambda i:-sum(t in i['name'].casefold() for t in terms))
    for j,obj in enumerate(ordered[:22],1):slots[side+str(j)]=obj
    return slots

def context(data, words):
    target=data.get('target_data') or {}
    player=data.get('player_data') or {}
    owner=ref(target)
    result=clean(data.get('deal_result'),200)
    if result:
        return {},'Достоверный итог из игры: '+result+'. Учти его в памяти, коротко отреагируй. Никаких новых действий или тегов.'
    if (not owner or owner!=ref(data) or data.get('in_combat') or target.get('isDead')
            or target.get('entityType')=='creature' or not target.get('pact_ready')):
        return {},'Сейчас сделки и смена спутника недоступны. Не обещай передачу вещей или следование.'
    if data.get('_contract'):
        import skyrim_ru_contracts
        return skyrim_ru_contracts.terms(data,catalog(player,'P',words))
    from skyrim_ru_intrigue import terms as office_terms
    office=office_terms(data,words)
    if office is not None:return office
    slots={**catalog(target,'N',words),**catalog(player,'P',words)}
    from skyrim_ru_company import terms
    special=terms(data,words)
    if special is not None:return special
    if target.get('travel')=='full' and resident.personal_offer(words):
        return {},'У игрока уже трое личных спутников. Предложи сначала отпустить кого-нибудь из них. Деньги не бери. Никаких тегов.'
    if target.get('ru_daedra') or target.get('ru_contract')=='daedra':slots={}
    contract=resident.contract(target)
    role='with' if contract=='with' else ('free' if contract and resident.recruit(words) else 'blocked')
    if contract=='watch':
        role='free' if data.get('_watch_allowed')==owner and not data.get('ambient_speech') else 'blocked'
    room=resident.lodging(words)
    guide=resident.can_guide(target,words)
    if room:
        rule=('На просьбу показать комнату можешь предложить лично проводить гостя до кровати. В случае согласия добавь в самый конец [PACT: SHOWROOM]. Это только осмотр, бесплатно. Сначала игрок подтверждает.' if guide else 'Сейчас показ комнаты недоступен. Не обещай куда-то вести или указывать дорогу наугад.')
        rule+=' Сдача комнаты и оплата идут только через обычный разговор с хозяином таверны. Никаких денег, обещаний аренды, других тегов или похода на чердак.'
        return dict(owner=owner,slots={},role='blocked',room=True,guide=guide,words=words),rule
    guard=bool(target.get('hold_guard'))
    fine=target.get('hold_bounty',0)
    if type(fine)!=int or not guard or not 0<fine<=1000000:fine=0
    bribe_min=max(1,(fine+3)//4) if fine else 0
    def describe(side):
        return ', '.join(f"{k} {v['name']} ×{v['count']}" for k,v in slots.items() if k.startswith(side)) or 'ничего'
    parts=[
      'Условия сделки на этот ход. Выбирай по характеру, прежним поступкам игрока, доверию, свидетелям, долгу и выгоде. Обычный подарок без условий, честная оплата и помощь знакомому — хорошие причины согласиться. При сомнениях предложи конкретную цену или условие. До подтверждения передачи скажи, что готов принять или отдать, не изображай, будто вещь уже передана. Не раздавай последнее незнакомцам. Честный страж может отказаться от взятки.',
      'Только при согласии на конкретное предложение или собственном конкретном предложении добавь ОДИН точный тег [PACT: ...] после слов и до ASIDE. Вслух назови цену и предмет. Это предложение до подтверждения игроком, не утверждай, что что-то уже передано. В вопросе о прошлом, при отрицании или отказе тег запрещён.',
      'Используй только слоты этого хода. Не используй GIVE_ITEM, REQUEST_ITEM, PARDON, AI, CRIME, DISP, FACTION. Буква означает ВЛАДЕЛЬЦА. N отдаёшь ты, P отдаёт игрок. После слота количество цифрами. Например [PACT: N0 5] ты предлагаешь 5 монет, [PACT: P0 10] ты принимаешь 10, [PACT: N1 1 P0 3] ты продаёшь вещь за три. При покупке или оплате обязательно укажи обе стороны. Если нужного нет, откажись или предложи другое.',
      'Твоё, можно отдать: '+describe('N')+'. У игрока, можно принять: '+describe('P')+'.',
    ]
    if role=='free':
        parts.append('Игрок может взять до трёх личных спутников. Есть свободное место. Согласие идти с ним не означает вступления в банду.')
        if contract=='watch':
            parts.append('Ты рядовой стражник. Реши, стоит ли сопровождать просителя ради безопасности людей. Если согласен, прямо скажи, что идёшь с ним, и добавь [PACT: JOIN]. Только бесплатно. Иначе назови причину и не добавляй тег.')
        elif contract=='hire':
            parts.append('Ты наёмник. Можешь предложить наём за 500 монет, только [PACT: JOIN 500]. Если денег нет, откажи.')
        else:
            parts.append('Ты знаешь игрока и имеешь право пойти с ним. Решай сам. Только при согласии идти вместе добавь [PACT: JOIN], бесплатно.')
    elif role=='with':
        if resident.dismissal(words):
            parts.append('Игрок отпускает именно тебя. При согласии прекратить сопровождение добавь [PACT: LEAVE]. Остальные спутники и отношения не меняются.')
        else:parts.append('Ты уже сопровождаешь игрока. Повторный найм и увольнение не предлагай.')
    else:
        parts.append('Сейчас вступление в отряд недоступно, не обещай идти следом.')
    if fine:
        parts.append(f'Ты стражник. В твоём владении штраф {fine}. Для взятки за снятие этого штрафа используй только [PACT: BRIBE сумма], сумма цифрами от {bribe_min} до {fine}. Если не согласен, откажись. Не принимай взятку как подарок.')
    else:
        parts.append('Подкуп ради снятия штрафа недоступен. Не бери за это деньги и не обещай снять штраф.')
    if resident.guarded(words):
        parts.append('Согласие на обмен, подарок или найм требует точного тега PACT в этом же ответе. Если не подходит ни один слот, скажи почему отказываешься. Никаких обещаний отдать позже. После подтверждения придёт результат из игры.')
    return dict(owner=owner,slots=slots,role=role,contract=contract,fine=fine,minimum=bribe_min,guard=guard,words=words),'\n'.join(parts)

def parse(state, text):
    tags=TAG.findall(text)
    speech=TAG.sub('',text).strip()
    if not state or not speech:return speech,None
    if state.get('op'):
        import skyrim_ru_contracts
        return skyrim_ru_contracts.parse(state,speech,tags)
    if state.get('office'):
        from skyrim_ru_intrigue import parse as parse_office
        return parse_office(state,speech,tags)
    if state.get('company'):
        from skyrim_ru_company import parse as parse_social
        return parse_social(state,speech,tags)
    if state.get('room'):
        yes=not re.search(r'\b(?:не|нет|некогда|потом|нельзя|занят|откажусь|отстань|сначала заплати|золота|монет|септим)\b',speech,re.I)
        tagged=len(tags)==1 and tags[0].strip().upper()=='SHOWROOM'
        plain=not tags and re.search(r'\b(?:покажу|провожу|проведу|за мной|ид[её]м|пойд[её]м)\b',speech,re.I)
        if state.get('guide') and yes and (tagged or plain):
            return speech,dict(owner=state['owner'],kind='guide')
        return speech,None
    if len(tags)!=1:return speech,None
    args=tags[0].upper().split()
    if not args:return speech,None
    proposal={'owner':state['owner'],'kind':'trade'}
    slots=state['slots']
    def add(key,qty):
        obj=slots.get(key)
        if not obj or not re.fullmatch(r'[1-9][0-9]{0,5}',qty):return False
        n=int(qty)
        side=key[0]
        if side in proposal or n>obj['count'] or n>(99999 if obj['id']==GOLD else 100):return False
        proposal[side]={'id':obj['id'],'count':n}
        return True
    if state['role']=='with' and resident.dismissal(state.get('words','')) and args!=['LEAVE']:return speech,None
    if state['role']=='free' and resident.personal_offer(state.get('words','')) and args[0]!='JOIN':return speech,None
    if state.get('contract')=='watch' and state['role']=='free' and args!=['JOIN']:return speech,None
    if args[0]=='JOIN':
        if state['role']!='free' or len(args)>2:return speech,None
        if state.get('contract')=='watch':
            w=speech.casefold().replace('ё','е')
            if ('?' in w or re.search(r'\b(?:не|нет|если|отказ\w*|потом|но|вместо|завтра|вряд|за сотн\w*|золот\w*|плат\w*|монет\w*|септим\w*|передум\w*)\b',w)
                or not re.search(r'\b(?:иду|идем|пойду|пойдем|пошли|веди|провожу|сопровожу|я с тобой|я с вами|согласен|согласна|выступаем)\b',w)):
                return speech,None
            proposal['watch_ok']=True
        elif state.get('contract')=='hire':
            if args!=['JOIN','500'] or not add('P0','500'):return speech,None
        elif state.get('contract') not in ('ally','daedra') or args!=['JOIN']:return speech,None
        proposal['kind']='join'
    elif args==['LEAVE']:
        if state['role']!='with' or not resident.dismissal(state.get('words','')):return speech,None
        proposal['kind']='leave'
    elif args[0]=='BRIBE':
        if not state['fine'] or len(args)!=2 or not add('P0',args[1]):return speech,None
        if not state['minimum']<=proposal['P']['count']<=state['fine']:return speech,None
        proposal.update(kind='bribe',fine=state['fine'])
    elif len(args) in (2,4):
        for k,n in zip(args[::2],args[1::2]):
            if not add(k,n):return speech,None
        if proposal.get('N',{}).get('id')==proposal.get('P',{}).get('id'):return speech,None
        if 'P' in proposal and re.search(r'взятк|подкуп|штраф|закро[йе]\w* глаза|откуп|розыск|замн[её]м',state['words']+' '+speech,re.I):
            return speech,None
    else:return speech,None
    return speech,proposal

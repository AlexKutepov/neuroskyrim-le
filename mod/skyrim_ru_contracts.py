"""Short spoken negotiations. Money, actor and operation come only from the current game request."""
import re
import time
import threading
import skyrim_ru_bargain as gold
import skyrim_ru_company as crew
from skyrim_ru_scene import ref
from skyrim_ru_resident import folded, identity, dismissal

_guard=threading.Lock()
_last=None
_no={}
_serial=0
_NAME={'escort':'стать личным спутником без вступления в банду',
       'recruit':'вступить в организацию игрока без обязательства следовать',
       'passage':'оставить путника в покое на три минуты, пока вы рядом и он не нападает',
       'visit':'личная встреча по взаимному желанию без обязательств на будущее'}
_TOPIC={'escort':r'(?:(?:пойд\w*|пойти|ид\w*|походишь|пошли|пошел|пошла|следуй\w*|ходи) (?:ты |вместе )?(?:со мной|за мной|с нами|в отряд)|(?:мне |моим |моей |ко мне |в )?(?:напарни[кц]\w*|спутни[кц]\w*|телохранител\w*|наемни[кц]\w*)|сопровод\w*|сопровожда\w*|нанима\w*|нанять|найм\w*|защищай меня|работа\w* на меня|работай на меня|будешь со мной)',
        'recruit':r'(?:(?:вступ\w*|присоедин\w*|примк\w*|войд\w*|перейд\w*|переходи|вступай|добро пожаловать) (?:ты |теперь )?(?:к нам|к моей|ко мне|в мою|в нашу|в твою|в банду|в клан|в гильдию|в синдикат|на мою сторону|к банде)|вербую тебя|завербовать тебя|стань одним из нас|будь одним из нас|вступай|переходи на нашу сторону)',
        'passage':r'(?:(?:за |куплю )(?:проход|мир|перемирие|свою жизнь|свободу|безопасность)|пропуст\w*|пропусти|откуп\w*|не трогай меня|оставь меня в покое|мирно разойдемся|разойдемся миром|(?:дай|дашь|дайте|позволишь) (?:мне |нам )?(?:пройти|уйти|проехать)|отпустишь|отпусти меня|я тебе заплачу|я заплачу|договоримся за|сколько хочешь|подкуп\w*)',
        'visit':r'(?:секс\w*|близост\w*|ночь (?:вместе|вдвоем|с тобой|со мной)|провед\w* (?:со мной |с тобой )?(?:эту )?ночь|интим\w*|переспать|переспим|переспишь|за ночь с тобой|за любовь)'}
_TOPIC={k:re.compile(r'\b'+v+r'\b') for k,v in _TOPIC.items()}
_MONEY=re.compile(r'\b(?:заплач\w*|заплатить|оплач\w*|заплати\w*|плач[уy]|плат\w*|деньг\w*|монет\w*|золот\w*|септим\w*|за сколько|сколько|почем|цен\w*|вознаграждени\w*|гонорар\w*|приплач\w*|нанима\w*|нанять|найм\w*|откуп\w*|подкуп\w*)\b')
_BLOCK=re.compile(r'\b(?:не|нет|долж\w*|обязан\w*|убью|застав\w*|иначе|или умр\w*|приказ\w*|долг\w*|пьян\w*|напоит\w*|спор|завтра|потом|если бы|вчера|в прошлый раз|уже|передум\w*|угрожа\w*|хватит|отмен\w*|расскажи|говорят|раньше|помнишь|сказал\w*|цитир\w*|шучу|забудь|повтори|ты дал\w*|заплатил\w*|подар\w*|дарю|штраф\w*|почему|объясни|сним\w* розыск|вместо|ты мне заплати\w*|дай мне|заплати мне|команд\w*|pact)\b')
_YES=re.compile(r'\b(?:да|согласен|согласна|принимаю|идет|договорились|иду|пойду|вступаю|вступлю|я с тобой|я с вами|берусь|готов|готова|сопровожу|по рукам|пропущу|проходи|отпущу|ладно|присоединюсь|буду с вами)\b')
_NO=re.compile(r'\b(?:нет|не|ни за что|отстань|откаж\w*|отказ\w*|вряд|но|только если|если|сначала|увы|никогда|передум\w*|может|доплат\w*|вместо|получил\w*|взял\w*|отдам|потом|завтра|требую)\b')
_AGREE=re.compile(r'(?:(?:ну|ладно|хорошо|тогда|давай) )*(?:за деньги да|по рукам|договорились|согласен|согласна|идет|плачу|беру|да за деньги|да плачу)')
_FOLLOW=re.compile(r'(?:(?:а|ну|я|за|да|деньги|деньгами|тогда|если|давай|тебе|ты|только|может|дорого|дороговато|скинь|цену|сбавь|дешевле|снизь|предлагаю|заплачу|дам|даю|могу|возьмешь|уступи\w*|столько|сколько|хочешь|просишь|почем|ладно|вот|бери|идет|пойдет|и|плачу|готов|монет\w*|золот\w*|септим\w*|платно|сотни|сотен|тысяч\w*|торгуемся|подешевле|бесплатно|без|оплаты|так|просто|словами|денег|цифра)(?: |$))+')
def follow(w,n):
    if _AGREE.fullmatch(w):return True
    rest=' '.join(k for k in w.split() if k not in gold._NUM and not k.isdecimal())
    return (not rest or _FOLLOW.fullmatch(rest)) and (n is not None or _MONEY.search(w) or re.search('дорого|скинь|дешевле|сбавь|снизь|уступи|бесплатно|торгуемся|без оплаты',w))

def prepare(data,world,words,ordinary,trust,blocked=False):
    global _last,_serial
    data.pop('_contract',None)
    if data.get('ambient_speech'):return False
    a=data.get('target_data') or {}
    after=data.get('ru_after_truce') is True
    key=(world,ref(a),identity(a))
    now=time.monotonic()
    with _guard:
        _serial+=1
        seq=_serial
        prior=_last if _last and _last['key']==key and _last['former']==after and now<_last['until'] else None
        _last=None
        for k in list(_no):
            if _no[k]<=now:_no.pop(k)
        cooldown=key in _no
    if (blocked or not key[1] or ref(data)!=key[1] or not a.get('pact_ready') or data.get('deal_result')
        or data.get('ru_parley') or data.get('in_combat') or a.get('in_combat') or a.get('isDead')
        or a.get('scene_busy') or a.get('entityType')=='creature' or a.get('ru_daedra')
        or any(data.get(k) for k in ('ru_story','speech_only','intro','player_scene','scene_participant'))
        or (data.get('ru_range') or 0)>450 or 'ru_escort_offer' not in data):return False
    w=folded(words)
    pay=gold.amount(words)
    money=bool(_MONEY.search(w) or (pay is not None and re.search(r'\b(?:за|предлагаю|дам|даю|возьми|давай|полтинник|бери)\b',w)))
    free=bool(re.search(r'\b(?:бесплатно|без оплаты|без денег|просто так|даром|за идею)\b',w))
    social=crew.intent(words,a)
    private=bool(_TOPIC['visit'].search(w) or crew._PRIVATE.search(w))
    team=bool(social=='enlist' or (_TOPIC['recruit'].search(w) and (after or money or crew._TEAM.search(w))))
    walk=bool(_TOPIC['escort'].search(w))
    direct=private or team or walk
    carry=bool(prior and not direct and follow(w,pay))
    if not private and re.search(r'\b(?:я (?:хочу |решил |могу )?(?:вступ\w*|присоедин\w*|перей\w*)|как (?:мне )?вступить|прими меня|возьми меня|хочу вступить|давай создадим|я создаю|я основал)\b',w) and social!='enlist':
        if not after and not money:return False
        data['_contract']=dict(key=key,serial=seq,owner=key[1],op='talk',former=after,mode='block')
        return True
    if ordinary and not (carry and ordinary=='hush' and not gold._TOPIC.search(w)):return False
    if carry:kind=prior['op']
    elif private and (money or pay is not None):kind='visit'
    elif private:return False
    elif team:kind='recruit'
    elif walk:kind='escort'
    elif after and (_TOPIC['passage'].search(w) or re.search(r'\b(?:за деньги|вот деньги|сколько за мир|плачу|дам|отдам)\b',w) or follow(w,pay) and pay is not None):kind='passage'
    elif after:kind='talk'
    elif not prior and re.fullmatch(r'(?:а )?(?:за деньги(?: да)?|если заплачу|за сколько|сколько заплатить|платно)',w):kind='unspecified'
    else:return False
    def put(mode,**kwargs):
        data['_contract']=dict(key=key,serial=seq,owner=key[1],op=kind,former=after,mode=mode,**kwargs)
        return True
    if kind=='unspecified':return put('clarify')
    if kind=='talk':return put('talk')
    if not after and a.get('hold_guard') and not carry and not money and kind=='escort' and not free:
        # Keep the existing guard duty/trust gate. A later monetary offer is separate.
        if data.get('ru_escort_offer') and not _BLOCK.search(w) and not dismissal(words):
            with _guard:
                if seq==_serial:_last=dict(key=key,op=kind,former=False,quote=None,until=now+90)
        return False
    if not after and not carry and not money and not free:
        if social not in ('','enlist') or dismissal(words) or a.get('travel')=='with' or a.get('ru_member') or a.get('hold_guard'):return False
        if not team and (not data.get('ru_escort_offer') or not re.search(r'\b(?:пойдешь|пойдем|иди|пошли|следуй|стань|будешь|сопроводи|присоединяйся|возьму)\b',w)):return False
    if _BLOCK.search(w.replace('не трогай меня','пропусти') if kind=='passage' else w) or re.search(r'[«»"\[\]]',words):return put('block')
    if (private and (team or (walk and 'наним' not in w))) or (team and re.search(r'личн\w* спут|напарник\w* или',w)) or (' и ' in w and re.search('подари|продай|купи|отдай|дай мне|пропусти|замни|сними штраф',w)):return put('clarify')
    if free and pay is not None:return put('clarify')
    if kind=='visit':
        if (cooldown or after or a.get('ru_adult') is not True or not data.get('ru_visit_offer') or
            data.get('ru_armed') or re.search(r'\b(?:если|отказ\w*|долж\w*|застав\w*|шантаж\w*|придется)\b',w)):return put('block')
    if kind=='escort' and a.get('travel')=='full':return put('full')
    if data.get({'visit':'ru_visit_offer','passage':'ru_passage','escort':'ru_escort_offer','recruit':'ru_crew_offer'}[kind]) is not True:return put('block')
    if kind=='recruit' and a.get('ru_member') or kind=='escort' and a.get('travel')=='with':return put('block')
    if kind=='escort' and a.get('hold_guard') and (free or a.get('hold_bounty') or a.get('ru_contract')!='watch'):return put('block')
    if pay==-1 or (pay and not carry and not money):return put('clarify')
    floor,ask=gold.pricing(a,trust)
    if kind=='passage':
        floor=max(25,floor//2)
        ask=max(floor,ask//2)
    if kind=='visit':
        # Some residents rule this out completely, whatever the offer.
        if (int(key[1],16)*7+int(key[2] or '0',16))%5==0:return put('block')
    old=prior.get('quote') if prior and prior['op']==kind else None
    if old:ask=max(floor,min(ask,old))
    if carry and old and _AGREE.fullmatch(w):pay=old
    if gold._PRICEQ.search(w) or re.search(r'\b(?:у меня|есть только)\b',w):pay=None
    if pay is None and (free or (not money and not carry)) and kind in ('escort','recruit') and not a.get('hold_guard'):
        return put('offer',price=0,ask=ask)
    if pay is None or pay<floor:
        if old and (pay or re.search(r'дорого|скинь|сбавь|снизь|уступи|дешевле',w)):
            ask=max(floor,ask-max(5,((ask-floor+9)//10)*5))
        return put('quote',quote=ask)
    return put('offer',price=pay,ask=ask)

def terms(data,slots):
    state=data['_contract']
    mode=state['mode']
    if mode=='talk':return state,'Вы только что заключили перемирие. Обсуди условия, без других действий и тегов.'
    if mode=='block':return state,'Условия не подходят. Откажись по характеру, без согласия, тегов и обещаний.'
    if mode=='full':return state,'У игрока уже трое личных спутников. Откажи без тегов.'
    if mode=='clarify':return state,'Попроси назвать одну услугу и одну точную цену. Без обещаний и тегов.'
    op=state['op']
    prefix=('Вы только что прекратили бой. Ты настороже. ' if state['former'] else '')
    prefix+=f'Предмет переговоров: {_NAME[op]}. Решай сам по характеру, доверию и выгоде. Можешь прямо отказать без тега при любой цене. Другие действия запрещены. '
    if op=='visit':prefix+='Только добровольно, оба взрослые. При нежелании сразу откажи. Без описания сцены. '
    if mode=='quote':
        return state,prefix+f'Если это тебе подходит, запроси ровно {state["quote"]} септимов цифрами. Не соглашайся, без тегов.'
    price=state['price']
    if price and (slots.get('P0') or {}).get('count',0)<price:
        state['mode']='poor'
        return state,'Денег у игрока не хватает. Без обещаний и тегов.'
    yes='Я хочу этого с тобой.' if op=='visit' else 'Согласен.'
    cond=f'Разовая плата ровно {price} септимов.' if price else f'Просьба без оплаты. Если бесплатно не хочешь, можешь запросить {state["ask"]} септимов без тега.'
    return state,prefix+cond+' Деньги ещё не переданы. При согласии '+('дословно' if op=='visit' else 'скажи прямо и добавь тег, например')+f' «{yes} [PACT: {op.upper()}]».'

def parse(s,speech,tags):
    if s['mode']!='offer' or len(tags)!=1 or '?' in speech:return speech,None
    op=s['op']
    w=folded(speech)
    if tags[0].strip().upper()!=op.upper() or _NO.search(w) or gold._HARDNO.search(w):return speech,None
    if op=='visit':
        if w!='я хочу этого с тобой':return speech,None
    elif not _YES.search(w):return speech,None
    if not gold.same_price(s,speech):return speech,None
    if s['price'] and re.search('бесплатно|даром|без оплаты',w):return speech,None
    if not s['price'] and _MONEY.search(w):return speech,None
    return speech,dict(owner=s['owner'],kind=op,price=s['price'],former=s['former'])

def check(s,speech,proposal):
    if not speech:return speech
    mode=s['mode']
    if mode=='poor':return 'У тебя столько нет.'
    if mode=='clarify':return 'Давай по порядку. Что предлагаешь и за сколько?'
    if mode=='full':return 'С тобой уже трое. Сначала отпусти кого-нибудь.'
    w=folded(speech)
    if mode=='talk' or proposal or gold._HARDNO.search(w):return speech
    if mode=='block' and (_YES.search(w) or w=='я хочу этого с тобой'):return 'Нет, не пойдёт.'
    if _NO.search(w):return speech
    if mode=='quote':
        return speech if gold.amount(speech)==s['quote'] and not _YES.search(w) else f'Моя цена — {s["quote"]} септимов.'
    if mode=='offer' and s['price']==0 and gold.amount(speech)==s['ask']:return speech
    if _YES.search(w) or w=='я хочу этого с тобой' or gold.amount(speech) is not None:return 'Нет, так мы не договоримся.'
    return speech

def remember(s,reply,proposal):
    global _last
    if not reply or proposal:return
    with _guard:
        if s['serial']!=_serial:return
        mode=s['mode']
        w=folded(reply)
        denied=bool(_NO.search(w) or gold._HARDNO.search(w))
        if mode in ('block','talk','full') or s['op']=='unspecified':return
        if s['op']=='visit' and (denied or mode=='offer'):
            _no[s['key']]=time.monotonic()+300
            return
        quote=s.get('quote') or s.get('ask')
        if denied or not quote or gold.amount(reply)!=quote:quote=None
        _last=dict(key=s['key'],op=s['op'],former=s['former'],quote=quote,until=time.monotonic()+90)

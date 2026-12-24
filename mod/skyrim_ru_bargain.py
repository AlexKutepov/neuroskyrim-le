"""Guard-specific bids. Neither the model nor a previous speaker supplies a payment."""
import re
import threading
import time
from skyrim_ru_resident import folded,identity,cast
from skyrim_ru_scene import ref

_FLOORS=(50,75,100,150,200,250,350,500)
_ASKS=(75,100,150,200,275,325,450,500)
_LIVE=90.0
_lock=threading.Lock()
_quote=None

def pricing(actor,trust):
    # Stable differences even between two guards using the exact same actor base.
    who=int(ref(actor) or '0',16)
    base=identity(actor)
    tier=((who*5)^(who>>4)^(int(base or '0',16)>>11))%len(_FLOORS)
    mood=cast().get(base,{}).get('temper') or []
    if len(mood)>3 and mood[3]==3:tier+=1
    tier+=2 if trust<0 else (-2 if trust>=3 else -1 if trust>0 else 0)
    tier=max(0,min(tier,len(_FLOORS)-1))
    return _FLOORS[tier],_ASKS[tier]

_ONES='ноль один два три четыре пять шесть семь восемь девять десять одиннадцать двенадцать тринадцать четырнадцать пятнадцать шестнадцать семнадцать восемнадцать девятнадцать'
_NUM={k:i for i,k in enumerate(_ONES.split())}
_NUM.update({k:i*10 for i,k in enumerate('двадцать тридцать сорок пятьдесят шестьдесят семьдесят восемьдесят девяносто'.split(),2)})
_NUM.update({k:i*100 for i,k in enumerate('сто двести триста четыреста пятьсот шестьсот семьсот восемьсот девятьсот'.split(),1)})
_NUM.update({'одну':1,'одна':1,'две':2,'полтинник':50,'полсотни':50,'сотню':100,'сотня':100,'пятидесяти':50,'пятисот':500})
_CASH=r'(?:септим\w*|золот(?:о|а|ых|ыми|ой|ые|ом)?|монет\w*|денег)'
_BAD=re.compile(r'(?:\d\s*[.,:/–—-]\s*\d|(?:^|\s)[−-]\s*\d|\d+\s*(?:к\b|тыс\b|млн\b)|\d+[а-яa-z]+(?!\w))',re.I)
def amount(text):
    """Return None for no bid, -1 for ambiguous or unsafe, otherwise integer gold."""
    if _BAD.search(text):return -1
    words=folded(text).split()
    if any(w in ('минус','половина','полторы','полтора','либо','или','вместо','дробь','миллион','миллиона') for w in words):return -1
    hits=[];i=0
    while i<len(words):
        t=words[i];i+=1
        if t.isdecimal():
            if len(t)>4 or t.startswith('0'):return -1
            n=int(t)
        elif t in _NUM:n=_NUM[t]
        elif t in ('тысяча','тысячу'):n=1000
        else:continue
        if i<len(words) and words[i] in ('сутки','суток','день','дня','час','часа','часов','раз','раза'):
            if n==1 and words[i] in ('сутки','день'):continue
            if n==24 and words[i]=='часа':continue
            return -1
        if i<len(words) and words[i] in ('сотен','сотни','тысячи','тысяч','тысячу','тысяча'):
            if not 1<=n<=9:return -1
            n*=100 if words[i].startswith('сот') else 1000
            i+=1
        if not t.isdecimal():
            for unit in (100,10,1):
                if i>=len(words):break
                part=_NUM.get(words[i],0)
                if n>=10*unit and n%(10*unit)==0 and unit<=part<10*unit:
                    n+=part;i+=1
                elif unit==10 and n>=100 and n%100==0 and 10<=part<20:
                    n+=part;i+=1
        hits.append(n)
    if not hits:return None
    return hits[0] if len(hits)==1 and 1<=hits[0]<=9999 else -1

_TOPIC=re.compile(r'\b(?:за (?:твое |твое полное )?(?:молчание|тишину)|цена (?:твоего )?молчания|будешь молчать|за молчок|промолчишь|промолчи|помалкивай|закро(?:й|ешь|ете) глаза|прикро(?:й|ешь) (?:меня|нас|груз|производство)|смотри в другую сторону|между нами|чтобы ты ничего не видел|за то что ты ничего не видел|не (?:донесешь|доноси|стучи|стучал|выдавай|сдавай|сдал|докладывай|замечал|заметил|видел|рассказывал))\b')
_CANCEL=re.compile(r'\b(?:нет|передумал\w*|забудь|хватит|отмен\w*|вчера|в прошлый раз|если бы|допустим|расскажи|подар\w*|дарю|штраф\w*|розыск\w*|пропуск\w*|подорожн\w*|скум\w*|нанима\w*|купить|прода\w*|почему|ты сказал|он сказал|он дал|мне дали|говорят|шучу|заплатил\w*|уже дал|не буду|не дам|не собираюсь|не хочу|не плачу|не заплачу|не готов)\b')
_PRICEQ=re.compile(r'\b(?:сколько|почем|какая цена|назови цену|во что обойдется|чего хочешь|какая у тебя цена|твоя цена)\b')
_HAGGLE=re.compile(r'\b(?:дорого|дороговато|скинь|сбрось|снизь|уступи\w*|торгуемся|подешевле|дешевле|сбавь|скидк\w*|многовато|по рукам|согласен|согласна|договорились|идет|вот тебе|даю|предлагаю|заплачу|плачу|дам|давай|бери|а за|сойдет|хватит|возьмешь)\b')
_HARDNO=re.compile(r'\b(?:не продаюсь|непокуп\w*|отказываюсь|не возьму|не беру|не соглашусь|отстань|проваливай|никогда|не подкупишь|не торгую|не стану|не купишь|честь дороже|не продается|не продаю)\b')
def _key(data,world):
    a=data.get('target_data') or {}
    return (world,ref(a),identity(a))

def prepare(data,world,words,ordinary,trust):
    """A number alone is meaningful only in the same short, direct conversation."""
    global _quote
    data.pop('_bargain',None)
    a=data.get('target_data') or {}
    if data.get('ambient_speech'):return ordinary
    key=_key(data,world)
    with _lock:
        prior=_quote[1] if _quote and _quote[0]==key and time.monotonic()<_quote[2] else None
        _quote=None
    if (data.get('deal_result') or data.get('in_combat') or a.get('in_combat') or not key[1] or
        ref(data)!=key[1] or not a.get('hold_guard') or ordinary not in ('','hush')):return ordinary
    w=folded(words)
    explicit=ordinary=='hush' or _TOPIC.search(w)
    if re.search(r'[«»"\[\]]',words) or _CANCEL.search(w):
        if explicit and not re.search('штраф|розыск|подорожн|пропуск',w):
            data['_bargain']={'stop':True}
            return 'hush'
        return ordinary
    n=amount(words)
    if not explicit:
        proposed=bool(re.search(r'\b(?:договоримся за|договориться за|предлагаю взятку|предлагаю тебе взятку)\b',w) and n is not None)
        if not proposed:
            if prior is None:return ordinary
            if n is not None:
                # Do not reinterpret unrelated quantities as a follow-up payment.
                filler=r'(?:а|ну|за|давай|могу|тебе|лишь|только|ладно|тогда|максимум|согласен|согласна|больше|на|нет|дорого|дороговато|по|рукам|идет|дам|даю|предлагаю|возьми|заплачу|плачу|бери|сойдет|хватит|да|вот|готов|возьмешь|сотен|сотни|тысяч\w*|'+_CASH+r')'
                if any(not (t.isdecimal() or t in _NUM or re.fullmatch(filler,t)) for t in w.split()):return ordinary
            elif len(w.split())>7 or not re.fullmatch(r'(?:(?:ну|ладно|а|ты|немного|чуть|еще|давай|тогда|может|для меня|цену|мне|сколько|столько|и|пожалуйста|хорошо|сделай|дорого|дороговато|скинь|сбрось|снизь|уступи\w*|торгуемся|подешевле|дешевле|сбавь|скидк\w*|многовато|по рукам|согласен|согласна|договорились|идет|плачу|какая цена|хочешь|возьмешь)(?: |$))+',w):return ordinary
    floor,ask=pricing(a,trust)
    if prior:ask=max(floor,min(prior,ask))
    if n is None and prior and re.fullmatch(r'(?:ладно |хорошо |ну )?(?:по рукам|согласен|согласна|договорились|идет|плачу|давай по рукам)',w):
        n=prior
    if _PRICEQ.search(w) or re.search(r'\b(?:у меня|есть только)\b',w):n=None
    if prior and ((n is not None and 0<n<floor) or (n is None and _HAGGLE.search(w))):
        ask=max(floor,ask-max(10,((ask-floor+9)//10)*5))
    data['_bargain']=dict(key=key,bid=n,floor=floor,ask=ask)
    return 'hush'

def terms(data,words,inventory):
    a=data['target_data']
    b=data.get('_bargain')
    if not b:
        low,ask=pricing(a,0)
        b=dict(bid=amount(words),floor=low,ask=ask,key=None)
    if b.get('stop'):return {'office':'discussion'},'Это не предложение оплаты. Никаких сделок и обещаний.'
    n=b['bid']
    intro='Обсуждают только твоё личное молчание о подпольных заказах на одни сутки. Остальные стражники свободны. Штрафы сохраняются. '
    if n==-1:
        return {'office':'clarify','key':b['key']},'Неясная сумма. Попроси назвать одну точную цену в септимах, без согласия и тегов.'
    if n is None or n<b['floor']:
        ask=b['ask']
        label='Назови цену.' if n is None else 'Предложили мало, поторгуйся.'
        return dict(office='quote',quote=ask,key=b['key']),intro+label+f' Твоя встречная цена ровно {ask} септимов. Назови её цифрами, без других сумм, согласия и тегов. Если против подкупа, прямо откажись.'
    if not inventory(data.get('player_data') or {},a['ru_office']['index'],15,n):
        return {'office':'poor'},'Для предложенной суммы не хватает монет. Откажись без тегов.'
    return dict(office='hush',price=n,owner=ref(a)),intro+f'Игрок предлагает ровно {n} септимов. По цене тебя устраивает. По характеру можно отказаться. При согласии ответь «Согласен, за {n} буду молчать. [PACT: HUSH]» или равнозначно. Не меняй сумму, не говори что получил деньги. При отказе никаких тегов.'

def assent(speech):
    # A promise not to report the player is not the same as declining the bribe.
    w=folded(speech)
    w=re.sub(r'\bне (?:скажу|расскажу|донесу|доложу|выдам|замечу|заметил|видел|слышал|сдам|пророню)\b','молчу',w)
    return w

def same_price(state,speech):
    return (amount(speech) in (None,state['price']) and not _HARDNO.search(folded(speech)) and
            not re.search(r'\b(?:но|однако|заплати еще|доплат\w*|получил\w*|взял\w*|отдам|передумал\w*)\b',folded(speech)))

def check(state,reply,proposal):
    if not reply:return reply
    kind=state['office']
    if kind=='clarify':return 'Назови одну сумму. Сколько предлагаешь за молчание?'
    if kind=='poor':return 'Столько у тебя нет. С чем пришёл?'
    if kind=='quote':
        if _HARDNO.search(folded(reply)):return reply
        q=state['quote']
        if amount(reply)!=q or re.search(r'\b(?:согласен|согласна|беру|договорились|получил|по рукам)\b',folded(reply)):
            return f'За сутки тишины попрошу {q} септимов.'
    if kind=='hush' and not proposal and not _HARDNO.search(folded(reply)):
        w=assent(reply)
        if not same_price(state,reply) or (not re.search(r'\b(?:не|нет|отказ\w*|вряд|против)\b',w) and re.search(r'\b(?:согласен|согласна|беру|договорились|молчу|промолчу|по рукам)\b',w)):
            return 'О цене мы ещё не договорились.'
    return reply

def remember(state,reply):
    global _quote
    key=state.get('key')
    if not key or not reply or _HARDNO.search(folded(reply)):return
    if state.get('office') not in ('quote','clarify'):return
    with _lock:_quote=(key,state.get('quote',0),time.monotonic()+_LIVE)

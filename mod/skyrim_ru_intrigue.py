"""RUIntrigue. The player selects a single operation. Only the game confirms it."""
import re
import skyrim_ru_bargain as bargain
from skyrim_ru_resident import folded
from skyrim_ru_scene import ref

ORDERS={
    'guild':'Учредить гильдию «Семь печатей» и выдать устав. Состав и база сохранятся.',
    'syndicate':'Учредить синдикат «Семь печатей» и выдать его книгу. Состав и база сохранятся.',
    'hush':'Лично не доносить о подпольных заказах сутки за согласованную цену. За других не ручайся. Старые штрафы останутся.',
    'writ':'Сомнительный пропуск Семи печатей при принятии останется у тебя. Лично пропускаешь подпольные заказы шесть часов. Это не приказ ярла.',
    'inspect':'Взять на себя надзор за подкупом стражи в организации, сменив прежнего ревизора.',
    'audit':'Раскрыть все действующие договоры организации со стражей. Прикрытие исчезнет, игрок получит показания.',
    'papers':'Изготовить один поддельный пропуск за 50 септимов.',
    'moon':'Заказать три бутылки скумы «Лунный след» за 90 септимов.',
    'mead':'Заказать три бутылки мёда «Жар очага» за 45 септимов.',
    'sellmoon':'Пустить через сеть три бутылки «Лунного следа», выручка 135 септимов. Одна партия за игровые сутки.',
    'sellmead':'Продать через сеть три бутылки «Жара очага», выручка 60 септимов. Одна партия за игровые сутки.'}
COST={'writ':(0x802,1),'papers':(15,50),'moon':(15,90),'mead':(15,45),'sellmoon':(0x805,3),'sellmead':(0x804,3)}
ILLEGAL={'moon','sellmoon','papers'}
BLOCK=re.compile(r'\b(?:не|нет|забудь|отмена|передумал|раньше|когда нибудь|допустим|если бы|вчера|в прошлый раз|почему|объясни|сколько стоит|расскажи|помнишь|слышал|как сделать|как|зачем|когда|где|кто|правда ли|возможно ли|что будет|можно ли|как ты относишься)\b')
ASSENT=re.compile(r'\b(?:да|соглас\w*|решено|договорились|по рукам|берусь|сделаю|идет|заметано|беру|принимаю|принимаем|оснуем|учредим|создадим|продам|сбуду|приму|проведу|проверю|выполню|оформлю|приготовлю|сварю|изготовлю|организую|промолчу|прикрою|пропущу|буду молчать|я за|ладно|хорошо)\b')
DENY=re.compile(r'\b(?:нет|не|ни за что|никогда|отказ\w*|отстань|отвали|передум\w*|если|возможно|позже|сначала|подумаю|сомневаюсь|попробуй|вряд|против|нехват\w*|разве|мало|дороже)\b')
# The two legal charters share the same members. Recognize speech about
# founding separately from inviting an NPC and joining an existing faction.
_GUILD=r'гильди(?:ю|я)'
_MOB=(r'(?:мафи(?:ю|я)|картель|синдикат|опг|организованн\w* преступн\w* группировк[уа]|'
      r'(?:мафиозн\w*|мафиозск\w*|криминальн\w*|бандитск\w*|преступн\w*|гангстерск\w*|воровск\w*) '
      r'(?:клан|семь[яю]|группировк[уа]|союз|импери[юя]|организаци[юя]|сеть|братство|банд[уа]|синдикат)|'
      r'(?:клан|семь[яю]|банд[уа]) (?:мафии|мафиози|гангстеров|бандитов))')
_TARGET=re.compile(r'\b(?:(?P<guild>'+_GUILD+r')|(?P<syndicate>'+_MOB+r'))\b')
_BUILD=(r'(?:оснуем|осную|основыва(?:ю|ем|й)|оснуй|основать|организ(?:уй|ую|уем|овать)|'
        r'созда(?:ю|ем|дим|м|й|ть|вать)|учре(?:дим|жу|ждаю|ждаем|ди|дить)|'
        r'зарегистриру(?:й|ем|ю)|оформи(?:м|ть)?|откро(?:й|ю|ем)|открыва(?:ем|ю)|открыть|'
        r'сдела(?:й|ем|ю|ть)|дела(?:ем|ю)|собер(?:у|ем|и)|собира(?:ем|ю|й)|собрать|'
        r'замут(?:им|ить|и)|сколот(?:им|ить|и)|основывать|формиру(?:ем|ю|й)|'
        r'буд(?:у|ем) (?:делать|строить|создавать|собирать|основывать|организовывать)|'
        r'давай(?:те)? (?:делать|создавать|строить|собирать)|заведем|замучу|сформируем|сформирую|запускаем|запущу|запустим|открываем)')
_MODS=(r'(?:сво[йюяе]|собственн\w*|наш[уаи]?|нов\w*|перв\w*|еще|одну|один|местн\w*|'
       r'тайн\w*|мощн\w*|независим\w*|настоящ\w*|здесь|тут|теперь|вместе|с тобой|'
       r'давай|сейчас|незаконн\w*|воровск\w*|цел\w*|крупн\w*|втор\w*|небольш\w*|с нуля)')
_LEAD=re.compile(r'\b(?:'+_BUILD+r'|у нас будет|пусть у нас будет|у меня будет|теперь у нас|отныне мы|мы теперь|задумал|задумали)(?: '+_MODS+r'){0,6}$')
_AFTER=re.compile(r'^(?:мы |я |давай |теперь |вместе |с тобой |воров |давайте ){0,4}'+_BUILD+r'\b')
_STORY=re.compile(r'\b(?:если|пока|раньше|когда|можно ли|надо ли|стоит ли|думаешь|знаешь|ты бы|ты хочешь|вы хотите|кто|он|она|они|другой|другие|'
                  r'говорит|говорят|говорил\w*|сказа\w*|слыш\w*|спросил\w*|собирался|собиралась|придумал историю|расскажи|рассказывал\w*|'
                  r'может быть|представь|что думаешь|что будет|что скажешь про|обсуди\w*|шучу|шутка|'
                  r'мечтаю|потом|однажды|попозже|в будущем|вчера|завтра|во сне|бы|вряд ли|ли|отмен\w*|не надо)\b')
_INVITE=re.compile(r'\b(?:вступай(?:те)?|вступишь|вступите|вступи|приглашаю тебя|присоединяйся|присоединись|примкни|входи|пойдешь к нам|хочешь вступить|зову тебя|иди к нам|ты с нами)\b')
_EXISTING=re.compile(r'\b(?:вступаю|вступаем|вступим|вступлю|вступил\w*|вступить|поступить|вступать|примкнуть|войти|попасть|присоединиться|присоединюсь|присоединился|прими меня|возьми меня|примите меня|запиши меня|возьмите меня)\b')
_ORG=re.compile(r'\b(?:гильди\w*|мафи\w*|синдикат\w*|опг|картел\w*|клан\w*|братств\w*|группировк\w*|банд[ауеы])\b')

def discussion(text):
    """Do not reverse the direction when the player asks to join someone else."""
    w=folded(text)
    if not _ORG.search(w):return False
    if (_STORY.search(w) or BLOCK.search(w)) and (re.search(r'\b'+_BUILD+r'\b',w) or _INVITE.search(w)):return True
    if _INVITE.search(w) and not re.search(r'\b(?:я хочу вступить|я вступаю|мы вступаем|прими меня|не вступай|не зову|не приглашаю|он сказал|спросил|вчера|в прошлый раз)\b',w):
        return False
    if _EXISTING.search(w) or re.search(r'\b(?:не вступай|я вступлю|он сказал|вчера|не приглашаю|в прошлый раз)\b',w):return True
    if re.search(r'\b(?:гильди\w* воров|темн\w* братств\w*)\b',w) and not re.search(r'\b(?:нов\w*|сво[йюяе]|нашу|мою)\b',w):
        if not re.search(r'\b'+_BUILD+r'\b',w):return True
    return bool(re.search(r'\b'+_BUILD+r'\b',w) and
                (BLOCK.search(w) or _STORY.search(w) or re.search(r'[«»"\[\]]',text)))

def founding(w):
    if _STORY.search(w) or _EXISTING.search(w):return ''
    targets=list(_TARGET.finditer(w))
    if not targets:return ''
    options=set()
    for m in targets:
        left=w[:m.start()].strip()
        right=w[m.end():].strip()
        if _LEAD.search(left) or _AFTER.match(right):
            options.add(m.lastgroup)
    if not options:return ''
    if len(options)>1 or (len(targets)>1 and re.search(r'\b(?:или|либо|и|вместо)\b',w)):return 'multiple'
    return options.pop()


def intent(text):
    # A quoted name following a naming clause is a label, not a quoted command.
    text=re.sub(r'\b(?:назов[её]м (?:е[её] |его )?|под названием )[«"][а-яёa-z0-9 -]{1,38}[»"][.!? ]*$','',text,flags=re.I)
    w=folded(text)
    w=re.sub(r'\bчтобы (?:ты )?не (?:донес\w*|донос\w*|выдал\w*|замечал\w*|сообщал\w*|рассказал\w*|видел\w*)\b','за молчание',w)
    if BLOCK.search(w) or re.search(r'[«»"\[\]]',text):return ''
    hits=[]
    action=founding(w)
    if action:hits.append(action)
    if re.search(r'\b(?:назначаю|стань|будешь|берешь|возьми на себя|поручаю)\b',w) and re.search(r'ревизор|инспектор|надзор',w):hits.append('inspect')
    if re.search(r'\b(?:проведи|начни|проверь|раскрой|разоблачи|выведи на чистую воду|устроим|устрой)\b',w) and re.search(r'страж|договор\w* со страж|подкуп|взяточник',w) and not re.search(r'пропуск',w):hits.append('audit')
    if re.search(r'\b(?:за молчание|плата за тишину|плачу за тишину|замни дело на сутки|прикрой (?:меня|нас|груз|производство)|закрой глаза|закроешь глаза|молчи о наших|будешь молчать|заплачу (?:тебе )?чтобы (?:ты )?молчал\w*|за (?:твое )?молчание)\b',w) and not re.search(r'штраф|розыск|награда за|пропуск|подорожн',w):hits.append('hush')
    if re.search(r'пропуск|подорожн',w):
        if re.search(r'\b(?:прими|забери|пропусти|пропустишь|проведи груз|отдаю|предъявляю для провоза)\b',w):hits.append('writ')
        elif re.search(r'\b(?:подделай|сделай|достань|изготовь|оформи|заказываю|закажи|состряпай|напечатай|сфабрикуй)\b',w):hits.append('papers')
    if re.search(r'поддельн\w* документ|подделай документ|фальшив\w* документ',w) and re.search(r'подделай|сделай|изготовь|оформи|закажи|заказываю',w):hits.append('papers')
    sell=re.search(r'\b(?:сбудем|сбыть|сбывай|сбудь|продай партию|продай через|реализуй|продадим партию|отправь на сбыт|сдай партию|запусти сбыт)\b',w)
    make=re.search(r'\b(?:свари|приготовь|заказываю|закажи|сделай|произведи|сварим|сварить|изготовь|запусти|организуй|наладь|начни|давай варить|открой|запустим|наладим)\b',w)
    if sell or make:
        if re.search(r'\b(?:скум\w*|лунн\w* след\w*)\b',w):hits.append('sellmoon' if sell else 'moon')
        if re.search(r'\b(?:мед|меда|медовух\w*|жар\w* очага)\b',w):hits.append('sellmead' if sell else 'mead')
    return hits[0] if len(hits)==1 else ('multiple' if hits else '')

def info(a):
    x=a.get('ru_office')
    return x if isinstance(x,dict) and type(x.get('index')) is int and 0<x['index']<255 else {}

def standing(a):
    x=info(a)
    if not x:return ''
    if a.get('hold_guard'):
        return ('У тебя личное соглашение о молчании с игроком. Не доноси о его подпольных заказах. Остальные стражники свободны в решениях.' if x.get('covered') else
                'Договора о молчании у тебя с игроком нет. Даже если другой стражник куплен, ты решаешь за себя.')
    if not a.get('ru_member'):return ''
    if not x.get('mode'):return 'Ваш отряд ещё не зарегистрирован. Вместе с игроком можете учредить гильдию или синдикат.'
    group='гильдии' if x.get('mode')==1 else 'синдикате'
    line='Ты в '+group+' «Семь печатей». '+('Штаб может принять заказы.' if a.get('ru_base') else 'Пока нет штаба для заказов.')
    if x.get('inspect'):line+=' Ты ревизор. Действующих договоров со стражей — '+str(x.get('count',0))+'. Можешь раскрыть их и передать показания.'
    return line

def inventory(player,slot,local,amount):
    code='0000000F' if local==15 else f'{slot:02X}{local:06X}'
    for section in ('inventory','ru_bag'):
        for item in player.get(section,[]):
            if not isinstance(item,dict) or str(item.get('formId','')).upper().removeprefix('0X').zfill(8)!=code:continue
            n=item.get('count',1)
            if type(n) is int and n>=amount:return True
            if section=='ru_bag' and 'count' not in item:return True # Exact stack is checked again by the game.
    return False

def reason(data,op):
    a=data.get('target_data') or {}
    x=info(a)
    if op=='multiple':return 'Уточни, какое одно дело обсудить первым.'
    if not x:return 'Контора ещё не открылась.'
    if (op not in ORDERS or data.get('ambient_speech') or data.get('player_scene') or data.get('intro')
        or data.get('scene_participant') or data.get('deal_result') or data.get('in_combat') or a.get('in_combat') or
        a.get('isDead') or not ref(a) or ref(data)!=ref(a) or a.get('pact_ready') is not True):
        return 'Сейчас неподходящее время.'
    if data.get('ru_range',a.get('distance',0))>450:return 'Нужно подойти ближе.'
    if op in ('hush','writ'):
        if not a.get('hold_guard') or a.get('ru_contract')!='watch' or a.get('isTeammate'):return 'Это дело обсуждают с рядовым стражником на службе.'
        if x.get('covered'):return 'Ты уже дал слово. Второй раз плату не принимай.'
        if a.get('hold_bounty')!=0:return 'Сначала нужно уладить существующий розыск.'
        if x.get('count',0)>=3:return 'Уже действуют три договора.'
    else:
        if not a.get('ru_member'):return 'Сначала пригласи собеседника в свой отряд или гильдию.'
        if op in ('guild','syndicate'):
            if x.get('mode'):return 'Общее дело уже учреждено. Вторая организация недоступна.'
        else:
            if x.get('mode') not in (1,2):return 'Сначала нужно учредить гильдию или синдикат с участником группы.'
            if op=='inspect' and x.get('inspect'):return 'Ты уже ревизор.'
            if op=='audit':
                if not x.get('inspect'):return 'Проверку ведёт назначенный ревизор.'
                if not x.get('count'):return 'Сейчас действующих договоров со стражей нет.'
            if op in COST and not a.get('ru_base'):return 'Сначала нужно назначить штаб отряда.'
    if op in COST:
        item,n=COST[op]
        if not inventory(data.get('player_data') or {},x['index'],item,n):
            return 'Нужно '+str(n)+' септимов.' if item==15 else ('Пропуск Семи печатей не предъявлен.' if item==0x802 else 'Понадобятся три бутылки именно из нашей партии.')
    return ''

def terms(data,words):
    op='hush' if data.get('_bargain') else intent(words)
    if not op:
        if discussion(words):
            return {'office':'discussion'},'Это разговор о чужой организации, вступлении самого игрока или его замыслах. Не вербуй собеседника и не обещай вступления. Только слова, без команд. Уточни намерение, если оно неясно.'
        return None
    if op in ('guild','syndicate') and not (data.get('target_data') or {}).get('ru_member') and _INVITE.search(folded(words)):
        from skyrim_ru_company import terms as invite
        first=invite(data,'Вступай в мою гильдию')
        if first:
            state,note=first
            return state,note+' Обсуди только личное вступление. Учреждение общего дела можно будет обсудить отдельно после вступления.'

    blocked=reason(data,op)
    if blocked:return {'office':'blocked'},'Откажи по причине. '+blocked+' Только слова, никаких команд или обещаний.'
    if op=='hush':return bargain.terms(data,words,inventory)
    rule=ORDERS[op]
    if op in ('guild','syndicate'):
        rule+=' Это собственная организация игрока. Учти предложенное им занятие и характер объединения. Не приписывай ему полномочия существующих фракций Скайрима.'
        if re.search(r'\b(?:воров|воровск\w*|вориш\w*)\b',folded(words)):
            rule+=' Это новая воровская гильдия игрока, независимая от Гильдии воров Рифтена. Отреагируй на замысел по своим убеждениям.'
    if op in ILLEGAL:rule+=' Если неподкупленный страж увидит, игрок рискует штрафом 40.'
    if op in ('hush','writ'):rule+=' Честный стражник может отказать. Учитывай доверие, риск и свои принципы. Остальных стражников не покупаешь.'
    return dict(office=op,owner=ref(data)),('Обсуждается только одно предложение. '+rule+
        ' Решай по характеру. При согласии ответь одной фразой от первого лица, начни с «Согласен» или «Согласна» и закончи [PACT: '+op.upper()+
        ']. При отказе скажи причину без тега. Никаких обещаний о результате. Исполнение ещё не подтверждено.')

def parse(state,speech,tags):
    op=state.get('office')
    w=bargain.assent(speech) if op=='hush' else folded(speech)
    if (op not in ORDERS or not state.get('owner') or len(tags)!=1 or tags[0].strip().upper()!=op.upper() or
        '?' in speech or DENY.search(w) or not (ASSENT.search(w) or (op=='hush' and 'молчу' in w.split()))):return speech,None
    if op=='hush':
        if type(state.get('price')) is not int or not 1<=state['price']<=9999 or not bargain.same_price(state,speech):return speech,None
        return speech,dict(owner=state['owner'],kind='hush',price=state['price'])
    return speech,dict(owner=state['owner'],kind=op)

def check(state,reply,proposal):
    if state.get('office') in ('quote','clarify','poor','hush'):
        return bargain.check(state,reply,proposal)
    if proposal or not reply or state.get('office')=='discussion':return reply
    if ASSENT.search(folded(reply)) and not DENY.search(folded(reply)):
        return 'Сначала нужно договориться об условиях.'
    return reply

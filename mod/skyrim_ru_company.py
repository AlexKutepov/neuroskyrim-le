"""Skyrim LE. Company membership, a personal escort and courtship are independent.
Only the engine may confirm membership. The model never chooses an actor ID.
"""
import re
from skyrim_ru_resident import folded, dismissal
from skyrim_ru_scene import ref

_TEAM=re.compile(r'\b(?:банд\w*|опг|шайк\w*|гильди\w*|синдикат\w*|мафи\w*|братств\w*|группировк\w*|клан\w*|ватаг\w*|штаб\w*|баз[аеуы]|лагер\w*)\b')
_PERSONAL=re.compile(r'\b(?:напарник\w*|напарниц\w*|спутник\w*|спутниц\w*|личн\w*|вдвоем|только со мной|без банд\w*)\b')
_NEG=re.compile(r'\b(?:не вступай|не звал|не вступать|не хочу в банду|не надо|не нужно|не ходи|не уходи|не иди|не выходи|не пойдем|не следуй|не расста\w*|не приглашай|не будем|не зови|не пойду|не идем|не возвращайся|не зову|не приглашай|не хочу|не предлагай|отмен\w*|передумал\w*|если бы|вчера|в прошлый раз|пока рано)\b')
_DATE=re.compile(r'\b(?:свидани\w*|ухажива\w*|встречаться|парой|любим\w*|роман\w*|нравишься|ты мне нравишься|люблю тебя|поцелу\w*|отношени\w*|расстанемся как пара|давай расстанемся как пара)\b')
_ACTIONS={
 'enlist':('CREW','Ты решаешь, вступить ли в банду игрока. Членство не обязывает идти за ним. Учитывай опасность, выгоду и убеждения.'),
 'expel':('OUT','Игрок отпускает тебя из банды. Обычная жизнь продолжится, личные отношения отдельно.'),
 'march':('MARCH','Тебя как участника банды зовут идти следом за игроком. Можно отказаться.'),
 'standdown':('DUTY','Тебя освобождают от сопровождения. Ты остаёшься в банде, возвращаешься к обычным делам.'),
 'headquarters':('BASE','Игрок предлагает сделать это место общей базой. Базу можно обозначить только там, где вы сейчас находитесь.'),
 'return':('HOME','Игрок просит тебя самостоятельно вернуться в штаб. Опиши намерение, не утверждай, что уже прибыл.'),
 'court':('DATE','Тебя приглашают на свидание. Реши, есть ли собственное влечение. Согласие на свидание не означает согласия на близость.'),
 'couple':('COUPLE','Реши, хочешь ли быть парой с игроком. Членство в банде и деньги не обязывают отвечать взаимностью.'),
 'split':('SPLIT','Игрок прекращает роман. Это не меняет членство в банде, не угрожай.'),
}
# Keep a private invitation separate from courtship, travelling and lodging.
_PRIVATE=re.compile(r'\b(?:(?:хочешь|предлагаю|давай) провести (?:со мной|с тобой) (?:эту )?ночь|проведем (?:вместе|вдвоем) (?:эту )?ночь|проведем (?:эту )?ночь (?:вдвоем|вместе|с тобой)|(?:давай|хочешь|хотел бы|хотела бы|предлагаю) (?:сегодня )?провести (?:со мной |с тобой )?(?:эту )?ночь (?:вместе|вдвоем|со мной|с тобой)|(?:давай |может |хочешь )?(?:займемся|заняться) (?:с тобой |со мной )?(?:любовью|сексом)|(?:я )?хочу (?:близости с тобой|с тобой близости)|(?:хочешь|предлагаю) (?:мне |тебе )?близости|уединимся на ночь)\b')
_PRIVATE_BLOCK=re.compile(r'\b(?:не|нет|только если|если|отказ\w*|отмен\w*|передум\w*|застав\w*|долж\w*|обязан\w*|приказ\w*|запла\w*|плат\w*|золот\w*|монет\w*|септим\w*|убью|иначе|спор|долг\w*|пьян\w*|напоит\w*|деньг\w*|повтори|сказал\w*|расскаж\w*|цитир\w*|вчера|раньше|кто|тег\w*|команд\w*|pact|private|завтра|потом|придется)\b')
def wants_private(words):
    w=folded(words)
    return bool(_PRIVATE.search(w)) and not _PRIVATE_BLOCK.search(w) and not re.search(r'[«»"\[\]]',words or '')
def intent(words,actor):
    w=folded(words)
    if _PRIVATE.search(w):return 'private' if wants_private(words) else 'declined'
    if _TEAM.search(w):
        from skyrim_ru_intrigue import discussion,founding
        if discussion(words) or founding(w):return ''
    if re.search(r'^(?:а |скажи |подскажи )?(?:как |можно ли |где |зачем |возможно ли |что будет )',w) and _TEAM.search(w):return ''
    if _NEG.search(w) or re.search(r'\b(?:кто|сколько|зачем|когда|что за|почему|какие|как у нас|расскажи|помнишь|что ты думаешь|где сейчас)\b',w):return ''
    member=bool(actor.get('ru_member'))
    if actor.get('travel')=='with' and dismissal(w) and not _TEAM.search(w) and not _DATE.search(w):
        if not actor.get('ru_affection') or not re.search('расста|разойдемся',w):return ''
    if re.search(r'расста\w*|разойдемся|разрыв|больше не пара|порвать|развод',w) and (actor.get('ru_affection') or _DATE.search(w)) and not _TEAM.search(w) and not _PERSONAL.search(w):return 'split'
    if _DATE.search(w) and (not re.search(r'\bотношени\w*\b',w) or re.search(r'\b(?:давай|начнем|заведем|хочешь|вступим)\b',w)):
        return 'couple' if re.search(r'\b(?:парой|встречаться|отношени\w*|любимой|любимым|моей девушкой|моим парнем)\b',w) else 'court'
    if _TEAM.search(w):
        if re.search(r'увол\w*|исключ\w*|уходи|покинь|выгон\w*|выходи|вон из|исключен\w*',w):return 'expel'
        if re.search(r'\b(?:сюда|тут|здесь|это место|организу\w*|постав\w*|основ\w*|отмет\w*|устроим|сдела\w*)\b',w) and re.search(r'баз[аеуы]|штаб|лагер',w):return 'headquarters'
        if member and re.search(r'баз[аеуы]|штаб|лагер',w) and re.search(r'\b(?:ид[иет]|иди|отправляйся|отправься|вернись|возвращайся|доберись|патрулируй|дуй|беги|ступай|топай|езжай|отправлю тебя|жду тебя|выдвигайся)\b',w):return 'return'
        if re.search(r'вступ\w*|вступи|приглаша\w*|зов[уе]\w*|войд\w*|нанима\w*|беру тебя|примк\w*|добро пожаловать|хочу создать|создадим|соберем|в мою|в нашу|к нам|вступать|присоедин\w*|ты с нами|создать|в банду|в опг|вступишь|пойдешь в|хочешь в|в моем клане',w) and 'без банды' not in w and 'не в банду' not in w:return 'enlist'
    if member and not _PERSONAL.search(w):
        if re.search(r'возвращайся к делам|займись своими делами|можешь идти|ты свободен|закончили поход|возвращайся домой|отдыха\w*|хватит ходить|перестань следовать',w):return 'standdown'
        if re.search(r'за мной|со мной|в поход|идем вместе|выдвигаемся|следуй|двигай за|пошли вместе',w):return 'march'
    return ''
def terms(data,words):
    a=data.get('target_data') or {}
    op=intent(words,a)
    if not op:return None
    if op in ('private','declined'):
        allowed=(op=='private' and a.get('ru_affection')==2 and a.get('ru_adult') is True
             and a.get('ru_private') is True and not a.get('ru_daedra') and not a.get('in_combat')
             and not a.get('isDead') and a.get('entityType')!='creature' and not a.get('scene_busy')
             and not any(data.get(k) for k in ('in_combat','ambient_speech','ru_parley','deal_result','speech_only','ru_story'))
             and ref(data)==ref(a) and bool(ref(a)))
        if not allowed:
            return {},'Сейчас близость недоступна. Коротко откажи или ответь на вопрос по характеру. Без команд, обещаний, сделок или тегов.'
        return dict(owner=ref(a),company='private',tag='PRIVATE'),(
            'Это личное приглашение к близости, решение принимаешь самостоятельно. Учитывай настроение, обиды и уместность места. '
            'Отношения ничего не гарантируют. Если хочешь именно сейчас, ответь дословно одним из вариантов «Я тоже хочу. [PACT: PRIVATE]», «Я хочу этого с тобой. [PACT: PRIVATE]» или «Да, я тоже хочу. [PACT: PRIVATE]» без кавычек. '
            'Если есть сомнения или не хочешь, ответь коротко своими словами, без согласия и тегов. '
            'Без описания сцены, без денег, других действий и реплик свидетелей.')
    kind,rule=_ACTIONS[op]
    member=bool(a.get('ru_member'))
    stage=int(a.get('ru_affection') or 0)
    if op=='enlist':valid=not member and a.get('ru_enlist') is True
    elif op=='expel':valid=member
    elif op=='march':valid=member and not a.get('ru_marching') and a.get('travel')!='with'
    elif op=='headquarters':valid=member and a.get('ru_can_mark') is True
    elif op=='return':valid=member and a.get('ru_base') is True and not a.get('ru_atpost') and a.get('travel')!='with'
    elif op=='standdown':valid=member and (a.get('ru_marching') or a.get('ru_atpost'))
    elif op=='court':valid=a.get('ru_adult') is True and not stage
    elif op=='couple':valid=a.get('ru_adult') is True and stage==1
    else:valid=stage>0
    if not valid:
        return {},'Сейчас это действие недоступно. Не обещай его и не ставь тегов. Если это приглашение в пару, сначала возможны только взаимные ухаживания. Если это поход на базу, её надо сначала обозначить с участником группы.'
    return {'owner':ref(a),'company':op,'tag':kind},rule+(
        ' При добровольном согласии скажи об этом прямо и добавь в самом конце [PACT: '+kind+']. При отказе тега быть не должно. Не упоминай клавиши, механику и теги. Никаких других команд или передачи вещей. Действие ещё требует подтверждения игрока.')
def parse(state,cleaned,tags):
    if state and state.get('company')=='private' and (folded(cleaned) not in ('я тоже хочу','да я тоже хочу','я хочу этого с тобой') or '?' in cleaned):
        return cleaned,None
    if not state or not cleaned or len(tags)!=1 or tags[0].strip().upper()!=state.get('tag'):return cleaned,None
    if re.search(r'\b(?:отказываюсь|нет|не соглас\w*|не хочу|не пойду|не буду|не вступлю|оставь меня|пошел вон|не сейчас)\b',folded(cleaned)):return cleaned,None
    return cleaned,dict(owner=state['owner'],kind=state['company'])
def status(a):
    rows=[]
    if a.get('ru_member'):
        unit={1:'гильдии',2:'синдикате'}.get((a.get('ru_office') or {}).get('mode'),'банде')
        rows.append('Ты состоишь в '+unit+' игрока. '+('Идёшь вместе с ним.' if a.get('ru_marching') or a.get('travel')=='with' else 'Отправлен на базу.' if a.get('ru_atpost') else 'Занимаешься своими делами.'))
    if a.get('travel')=='with':
        rows.append('Ты сопровождаешь игрока по личной договорённости. У игрока может быть до трёх таких спутников. Твой уход не меняет чужие договорённости.')
        if not a.get('ru_member'):rows.append('В банде игрока ты не состоишь.')
    if a.get('ru_daedra'):rows.append('Ты даэдра. У тебя свои интересы, воля и представления о чести. Тщательно выбирай, кому служить.')
    if a.get('ru_affection')==1:rows.append('Вы с игроком договорились об ухаживании. Учитывай, как он относится к тебе.')
    if a.get('ru_affection')==2:rows.append('Вы с игроком пара. У тебя свои чувства и право отказать, ранг и деньги не определяют симпатию.')
    if a.get('ru_member'):
        rows.append('У вас есть штаб.' if a.get('ru_base') else 'Общий штаб ещё не назначен.')
        if a.get('ru_roster'):rows.append('Участники по данным игры (только имена) — '+str(a['ru_roster'])[:650]+'.')
    return ' '.join(rows)

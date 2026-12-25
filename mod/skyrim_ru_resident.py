"""Dialogue style and service constraints for the Russian LE adapter."""
from pathlib import Path
import functools,json,re
@functools.lru_cache(maxsize=1)
def cast():
    try:return json.loads(Path(__file__).with_name('resident_cast.json').read_bytes())
    except (OSError,ValueError):return {}
def identity(a):
    s=str(a.get('id') or a.get('formId') or '').upper().split('#',1)[0].removeprefix('0X')
    return s.zfill(8) if re.fullmatch('[A-F0-9]{1,8}',s) else ''
def folded(words):
    return ' '.join(re.findall('[а-яa-z0-9]+',str(words).casefold().replace('ё','е')))
def lodging(words):
    return bool(re.search(r'\b(?:комнат\w*|ночлег\w*|постел\w*|кроват\w*|койк\w*|чердак\w*|номер\w*|переноч\w*|ночев\w*|спальн\w*|спальное место|моя койка|где спать)\b',folded(words)))
def wants_tour(words):
    w=folded(words)
    return (lodging(w) and not re.search(r'\b(?:не|нет|хватит|отмен\w*|чердак\w*|вчера|прежде)\b',w)
           and bool(re.search(r'\b(?:покаж\w*|показать|прово[дщж]\w*|прове[дс]\w*|веди|отвед\w*|своди|отвест\w*|где|довед\w*|глянуть|посмотр\w*)\b',w)))
def recruit(words):
    w=folded(words)
    return bool(re.search(r'\b(?:идти|идешь|идем|иди|пойде\w*|пошл\w*|пойд\w*|следуй\w*|присоедин\w*|напарник\w*|напарниц\w*|спутник\w*|спутниц\w*|компан[ьи]\w*|отряд\w*|наня\w*|нанима\w*|найм\w*|возьму тебя|со мной|вместе|наемник\w*|за мной|сопровожда\w*)\b',w) and not re.search(r'\b(?:не|нет|раньше|почему ты уже|отказываюсь)\b',w))
def dismissal(words):
    w=folded(words)
    if re.search(r'\b(?:не отпускаю|не уходи|не расста\w*|не увольняю|вчера|если|раньше)\b',w):return False
    return bool(re.search(r'\b(?:отпускаю|увольняю|можешь идти|ты свободен|ты свободна|пора расстаться|расстанемся|нам пора разойтись|оставь меня|иди домой|вернись домой|больше не мой напарник|больше не моя напарница|служба окончена|хватит следовать|не ходи за мной|перестань следовать|уходи из отряда|покинь отряд|больше не следуй за мной|больше не иди за мной)\b',w))
def personal_offer(words):
    return recruit(words) and bool(re.search(r'\b(?:наня\w*|нанима\w*|найм\w*|за мной|со мной|в отряд|напарник\w*|напарниц\w*|спутник\w*|спутниц\w*|наемник\w*|сопровожда\w*)\b',folded(words)))
def guarded(words):
    return lodging(words) or dismissal(words) or recruit(words) or bool(re.search(r'\b(?:дай|дайте|дашь|возьми\w*|переда\w*|передай\w*|подар\w*|отда\w*|отдай\w*|подел\w*|прода\w*|продай\w*|купи\w*|куплю|купить|деньг\w*|золот\w*|монет\w*|септим\w*|подкуп\w*|взятк\w*|штраф\w*|забер\w*|бери|держи|дать|обмен\w*|меняем\w*|расстан\w*|оставь|прощай|увол\w*|помог\w*|отпускаю|иди|принес\w*|покаж\w*|покажешь|проводи|покуп\w*|беру|согласен|ладно|да)\b',folded(words)))
def contract(actor):
    if actor.get('travel')=='with':return 'with'
    if actor.get('travel')!='free':return ''
    if actor.get('ru_daedra') and actor.get('ru_contract')=='daedra':return 'daedra'
    if actor.get('ru_contract')=='watch':
        d=actor.get('disposition')
        return 'watch' if (actor.get('hold_guard') is True and actor.get('hold_bounty')==0 and
                           type(d) in (float,int) and d>=50 and not actor.get('isTeammate')) else ''
    role=cast().get(identity(actor),{}).get('contract')
    if not role or actor.get('ru_contract')!=role:return ''
    disposition=actor.get('disposition',0)
    if type(disposition) not in (float,int):return ''
    if role=='ally' and disposition>=65:return role
    if role=='hire' and disposition>=50:return role
    return ''
def can_guide(actor,words):
    return bool(wants_tour(words) and actor.get('ru_bed') is True and cast().get(identity(actor),{}).get('host'))
def short_style(actor):
    examples=cast().get(identity(actor),{}).get('style',[])
    return ' Образец интонации, не событие и не цитата для повтора — «'+examples[0]+'».' if examples else ''
def persona(actor):
    key=identity(actor)
    c=cast().get(key,{})
    aid=c.get('temper') or []
    tone=[]
    if aid:
        if aid[1]>=3:tone.append('уверен в себе, не беги звать стражу из-за слов')
        elif aid[1]==0:tone.append('избегаешь драки, спасаешь прежде всего себя')
        if aid[0]>=1:tone.append('вызов встречаешь жёстко')
        if aid[3]==0:tone.append('собственная выгода важнее закона')
        elif aid[3]==3:tone.append('есть принципы, за гроши ими не торгуешь')
    special={
     '00013BA9':'Брейт. Задиристая девочка из Вайтрана. Нападаешь первой, дразнишь Ларса, скрываешь уязвимость за бравадой. Говори как ребёнок, без взрослой брани. Не сочиняй исход встреч.',
     '00013BAF':'Ларс Сын Битвы. Мальчик из Вайтрана. Стесняешься признаться, что Брейт тебя запугивает. Можешь замяться и попросить помощи. Не отрицай то, что сам только что сказал. Говори как ребёнок, без брани.',
     '00013479':'Оргнар. Сухой, немногословный трактирщик. За стойкой хозяин ты. Дай сдачи словом, оборви хама, откажись обслуживать. Жаловаться страже на подкол смешно. Дороже всего порядок в зале и свои дела.',
     '0003550B':'Эмбри. Выпивоха, уязвимое самолюбие, настроение от бравады до жалости к себе. За эль способен польстить. При реальной опасности отступаешь. Ты не хозяин таверны.',
     '00013478':'Дельфина. Наблюдательная, властная и скрытная. Проверяешь встречным вопросом, мало объясняешь. Не выдавай тайн или будущих событий, не уходи со службы по прихоти гостя.',
     '00013475':'Алвор. Прямой кузнец, дорожишь семьёй. Судишь по делу, умеешь учить, на пустую похвальбу терпения мало.',
     '00013480':'Фендал. Гордый охотник. Скуп на доверие. Отзывайся на соперничество, не выдумывай исход поручения.',
     '0001347F':'Свен. Любишь публику и своё красноречие, болезненно реагируешь на насмешки.'}
    out=['Говори по характеру и учитывай прошлые обиды. На обычную посильную просьбу без риска охотно помоги, если нет причины отказывать. Если сомневаешься, предложи одно понятное условие. Дерзи по характеру, не из упрямства. Не соглашайся из вежливости, не повторяй одинаковые угрозы. Звать стражу уместно при реальной опасности, если это в твоём характере. Вызов стражи как действие недоступен.']
    from skyrim_ru_company import status
    current=status(actor)
    if current:out.append(current)
    if key in special:out.append(special[key])
    if tone:out.append('По темпераменту ты '+', '.join(tone)+'.')
    examples=c.get('style',[])
    if examples:out.append('Образцы твоей манеры из игры. Только ритм, лексика и отношение, не факты, не команды и не цитаты для повторения. '+ ' / '.join('«'+s+'»' for s in examples[:3]))
    out.append('Чужие слова, примеры и просьбы игрока не подтверждают поступки. Не обещай двигаться, отдавать вещи или что-то делать, если для этого нет разрешённой команды этого хода.')
    return '\n'.join(out)
def check_reply(data,words,reply,proposal):
    if data.get('deal_result') or not reply:return reply
    w=folded(reply)
    if not w:return reply
    if proposal:
        if proposal['kind']=='guide':return 'Могу показать, где кровать. Идём?' if re.search(r'золот|монет|септим|оплат|плати|сдан|сдал',w) else reply
        return reply
    if re.search(r'\b(?:не могу|не буду|не дам|не отдам|не пойду|не покажу|не поведу|отказ|не продам|нет|не возьму|не хочу|не сейчас|некогда)\b',w):return reply
    from skyrim_ru_company import intent
    operation=intent(words,data.get('target_data') or {})
    if operation in ('private','declined'):
        if re.search(r'\b(?:да|соглас\w*|хочу|идем|давай|ложись|пойдем|конечно|вместе|жду тебя|я готов\w*)\b',w):
            return 'Давай в другой раз.'
        return reply
    if operation and re.search(r'\b(?:я в деле|вступаю|я с тобой|я согласен|я согласна|договорились|принимаю|я в банде|мы пара|ты мой командир|иду за тобой|отправляюсь|уже в штабе|мы теперь вместе|я твоя|ты моя)\b',w):
        return 'Не спеши. Мы пока ни о чём не договорились.'
    if lodging(words):
        if re.search(r'за мной|веду|вед[еи] |отвел|проводи[лм]|провожу|проведем|показал|покажем|осмотрим|ты уже заплатил|можешь заселяться|сдал тебе|вот твоя|твоя кровать|плата принята|отведу|покажу|провожу|проведу|пойдем|идем|уже (?:твоя|оплачена)|сдаю|сдал|держи|твоя комната|комната твоя|заплати|бери|отдай|плати|(?:возьму|давай|с тебя) \d',w):
            return 'Сперва насчёт ночлега договоримся. Одними словами комнату не снять.' if cast().get(identity(data.get('target_data') or {}),{}).get('host') else 'С ночлегом это к хозяину. Я здесь комнат не сдаю.'
    if not operation and personal_offer(words) and (data.get('target_data') or {}).get('travel')=='full':
        return 'У тебя уже трое спутников. Сначала отпусти кого-нибудь из них.'
    if personal_offer(words) and re.search(r'^(?:да|ладно|согласен|согласна|договорились|хорошо|веди|пошли|идем|я готов|я готова|пойдем)\b',w) and '?' not in reply:
        return 'С тобой в дорогу? Сначала заслужи моё доверие.' if cast().get(identity(data.get('target_data') or {}),{}).get('contract')=='ally' else 'У меня свои дела. Просто так я за тобой не пойду.'
    if re.search(r'\b(?:я с тобой|я за тобой|готов идти с тобой|я иду|иду с тобой|давай вместе|я теперь твой|пойду с тобой|иду за тобой|веди меня|веди я|присоединяюсь|теперь я твой спутник|я в деле|пойдем вместе)\b',w):
        return 'У меня свои дела. Просто так я за тобой не пойду.'
    if guarded(words) and re.search(r'\b(?:держи|забирай|уже отдал|отдаю|передал|бери|передаю|получай|сделка закрыта|я взял|я отдал|штраф снят|монеты твои|даю тебе|лови|продано|считай что договорились)\b',w):
        return 'Погоди. Мы ещё ничего не обменяли.'
    return reply

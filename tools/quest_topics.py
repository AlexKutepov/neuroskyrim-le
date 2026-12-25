"""Read the player's actual translated topic choices. No quest data ships with the mod."""
import json
from index_game import groups
from scene_index import localized, number, topics

# Actor base, quest form, first question, voluntary acceptance, reviewed INFO script.
# No fragment execution here. The game itself owns every condition and side effect.
CHAINS = {
    'lars':   (0x13BAF,0x934F9,0x934E1,0xD3DDE,b'TIF__000D3DE0'),
    'braith': (0x13BA9,0x934F9,0x934F1,0,None),
    'amren':  (0x13BAA,0x7105B,0xE1FD5,0xE1FD4,b'TIF__000E1FD7'),
    'ysolda': (0x13BAB,0xCA439,0xCA433,0xCA432,b'TIF__00079ADC'),
    'andurs': (0x13BA8,0x94E3C,0x94E32,0xD3D5D,b'TIF__000D3D60'),
    'lucan':  (0x1347A,0x39645,0x39621,0x5D46F,b'TIF__0008AFA1'),
}


def build_routes(game,dest):
    data=game/'Data'
    esm=data/'Skyrim.esm'
    labels=localized(data/'Strings/Skyrim_Russian.STRINGS')
    relevant={x for _,_,first,last,_ in CHAINS.values() for x in (first,last) if x}
    titles={tid:labels.get(number(dict(fields).get(b'FULL',b'')),'')
            for _,tid,fields in groups(esm,[b'DIAL']) if tid in relevant}
    rows={}
    for tid,fields in topics(esm):
        if tid not in titles:continue
        mapping=dict(fields)
        ask=labels.get(number(mapping.get(b'RNAM',b''))) or titles[tid]
        if not ask or len(ask)>120 or any(x in ask for x in '<>[]'):continue
        actors={number(v[12:16]) for k,v in fields if k==b'CTDA' and len(v)>=24
                and int.from_bytes(v[8:10],'little')==72 and not v[0]&0xf0
                and v[4:8]==b'\0\0\x80?' and not number(v[20:24])}
        links={number(v) for k,v in fields if k==b'TCLT'}
        rows.setdefault(tid,[]).append((actors,ask,links,mapping.get(b'VMAD',b'')))
    result={}
    for key,(actor,quest,first,last,fragment) in CHAINS.items():
        opening={ask for speakers,ask,links,_ in rows.get(first,[])
                 if speakers=={actor} and (not last or last in links)}
        accept={ask for speakers,ask,_,vm in rows.get(last,[]) if speakers=={actor} and fragment in vm}
        if len(opening)!=1 or (last and len(accept)!=1):
            print('No unambiguous local dialogue for',key)
            continue
        result[key]=dict(actor=f'{actor:08X}',quest=f'{quest:08X}',steps=[opening.pop(),*accept])
    dest.mkdir(exist_ok=True,parents=True)
    (dest/'ru_local_topics.json').write_text(json.dumps(result,ensure_ascii=False),encoding='utf8')
    print('Local quest dialogue paths:',len(result))

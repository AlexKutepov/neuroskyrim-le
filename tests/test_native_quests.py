"""Synthetic game records only. No fixed quest IDs or installed assets required."""
import json
import sqlite3
import struct
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'mod'),str(ROOT/'tools')]
import skyrim_ru_profiles as profiles
import skyrim_ru_quests as q
import quest_topics as builder

ACTOR=dict(id='06000111',instance_id='FF000110',name='Кузнец',distance=75)
PLAYER=dict(ru_masters={'Dragonborn':6})
TITLE='Кто украл слитки?'
ANSWER='Я разыщу пропавшее серебро.'
ROWS=[
    [TITLE,['dragonborn:000111'],['dragonborn:000333'],True,'dragonborn:000222','шахтер руда',['dragonborn:000223']],
    [ANSWER,['dragonborn:000111'],['dragonborn:000333'],False,'dragonborn:000223','',[]],
]


class QuestTest(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.db=lambda world:sqlite3.connect(self.root/world)
        mock=patch.object(q,'index',return_value=q.Index(ROWS))
        mock.start()
        self.addCleanup(mock.stop)
        self.data=dict(target_data=ACTOR,instance_id=ACTOR['instance_id'],player_data=PLAYER)

    def say(self,phrase,world='test',allow=True):
        return q.prepare(self.db,world,self.data,phrase,allow)

    def test_auto_index_and_alias(self):
        game=self.root/'Data'
        game.mkdir()
        (game/'Dragonborn.esm').touch()
        n=lambda x:struct.pack('<I',x)
        condition=bytes(4)+struct.pack('<fII',1.0,566,7)+bytes(12)
        records=[(b'TES4',0,[(b'MAST',b'Skyrim.esm\0')]),
                 (b'QUST',0x01000333,[(b'ALST',n(7)),(b'ALUA',n(0x01000111)),(b'QOBJ',b'')]),
                 (b'DIAL',0x01000222,[(b'QNAM',n(0x01000333)),(b'FULL',n(1))])]
        replies=[(0x01000222,0x01000088,[(b'CTDA',condition),(b'NAM1',n(2)),(b'TCLT',n(0x01000223))])]
        with patch.object(builder,'groups',return_value=records),patch.object(builder,'topics',return_value=replies),\
             patch.object(builder,'localized',return_value={1:TITLE,2:'Шахтёры!'}):
            builder.build_routes(self.root,self.root)
        obj=json.loads((self.root/'ru_local_topics.json').read_bytes())
        self.assertEqual(obj['version'],2)
        self.assertEqual(obj['rows'],[[*ROWS[0][:5],'шахтер',ROWS[0][-1]]])

    def test_menu_only_mod_or_story_without_index(self):
        self.data['target_data']=dict(ACTOR,id='3F001234')
        self.assertIn('proposal',self.say('Какое у тебя задание?'))
        items=['Отказываюсь.','Проведи меня к башне.','Другой путь.']
        self.assertEqual(q.pick('проведи меня к башне',items),1)
        self.assertEqual(q.pick('Второй вариант',items),1)
        self.assertEqual(q.pick('Ответ номер три',items),2)
        self.assertEqual(q.pick('1',items),0)
        self.assertEqual(q.pick('шестой',items),-1)
        self.assertEqual(q.pick('Проведи меня к башне',items[:1]),-1)
        self.assertEqual(q.pick('Проведи меня к башне',items[1:2]*2),-1)
        self.assertEqual(q.pick('Не пойду в башню',['Пойду в башню']),-1)
        self.assertEqual(q.pick('серебро',['Серебро здесь','Серебро там']),-1)
        self.assertEqual(q.pick('',['да']),-1)
        self.assertTrue(q.vanilla_choice(self.db,'test',dict(self.data,ru_choice=items[0])))
        self.assertIn('Ответ выбран',str(q.panel(self.root/'test')))

    def test_confirmation_and_journal(self):
        self.assertIn('proposal',self.say('Куда ушли шахтёры?'))
        result=self.say('Где пропавшее серебро?')
        self.assertEqual(result['proposal']['owner'],ACTOR['instance_id'])
        self.assertNotIn(TITLE,str(result))
        self.assertNotIn(ANSWER,str(result))
        self.assertIn('Обсудили',str(q.panel(self.root/'test')))
        self.assertEqual(q.pick('Где пропавшее серебро?', ['Продолжай',TITLE],ACTOR,PLAYER),1)
        ack=dict(self.data,ru_choice=ANSWER)
        self.assertTrue(q.vanilla_choice(self.db,'test',ack))
        self.assertIn('Ответ выбран',str(q.panel(self.root/'test')))
        journal=dict(PLAYER,active_quests=[dict(id='06000333',stage=2,objectives=['Найти серебро'])])
        q.reconcile(self.db,'test',journal)
        q.vanilla_choice(self.db,'test',ack)
        self.assertIn('В журнале Skyrim',str(q.panel(self.root/'test')))
        self.assertIn(ANSWER,self.say('Напомни, что я пообещал?')['notes'])
        q.reconcile(self.db,'test',dict(PLAYER,ru_completed=['06000333']))
        q.reconcile(self.db,'test',journal)
        self.assertIn('Задание завершено',str(q.panel(self.root/'test')))
        self.assertEqual(q.panel(self.root/'another'),[])

    def test_no_automatic_side_effects(self):
        for words in ['Нет, не буду брать задание','Привет, как дела?','Купи у меня слитки','Держи серебро']:
            self.assertNotIn('proposal',self.say(words))
        self.assertNotIn('proposal',self.say(TITLE,allow=False))
        self.data.update(in_combat=True)
        self.assertNotIn('proposal',self.say(TITLE))
        self.data.update(in_combat=False,instance_id='00012345')
        self.assertNotIn('proposal',self.say(TITLE))

    def test_vanilla_menu_choice_keeps_speaker_roles(self):
        a=self.data['target_data']
        data=dict(npc_id=a['id'],instance_id=a['instance_id'],npc=a['name'],
                  ru_choice=ANSWER,reply='Тогда жду тебя.',player_data=PLAYER)
        profiles.native(self.db,'test',data)
        q.vanilla_choice(self.db,'test',data)
        self.assertIn('Игрок — '+ANSWER+'\nТы — Тогда жду тебя.',profiles.context(self.db,'test',a))
        self.assertIn('Ответ выбран',str(q.panel(self.root/'test')))

    def test_older_witnessed_exchange(self):
        a=self.data['target_data']
        b=dict(id='00013BA9',instance_id='0001A66B',name='Брейт',distance=80)
        for person,line in [(b,'Отдай десять септимов.'),(a,'Обещаю принести завтра.')]+[
                (a,'Новая реплика номер '+str(i)) for i in range(24)]:
            profiles.native(self.db,'test',dict(npc_id=person['id'],instance_id=person['instance_id'],
                            npc=person['name'],reply=line,nearby_entities=[a,b]))
        recall=lambda who:profiles.context(self.db,'test',who,'Ты отдал 10 септимов?')
        self.assertIn('Обещаю принести завтра',recall(a))
        self.assertIn('Брейт — Отдай',recall(a))
        self.assertIn('номер 23',recall(a))
        self.assertNotIn('септимов',recall(dict(a,instance_id='00022222')))

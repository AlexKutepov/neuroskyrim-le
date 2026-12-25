"""Voice to actual game topics. Uses synthetic labels, no ESM or save required."""
import sqlite3
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'mod'),str(ROOT/'tools')]
import skyrim_ru_profiles as profiles
import skyrim_ru_quests as q
from quest_topics import CHAINS

INDEX={f'{actor:08X}':(key,dict(quest=f'{quest:08X}',steps=['Вопрос','Выбор'] if last else ['Вопрос']))
       for key,(actor,quest,_,last,_) in CHAINS.items()}


class QuestTest(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.db=lambda world:sqlite3.connect(self.root/world)
        mock=patch.object(q,'routes',return_value=INDEX)
        mock.start()
        self.addCleanup(mock.stop)
        self.data=self.person('lars',0)

    def person(self,key,stage):
        base=f'{CHAINS[key][0]:08X}'
        actor=dict(id=base,instance_id='0001A68C',name='Житель',ru_task_stage=stage,distance=75)
        return dict(target_data=actor,instance_id=actor['instance_id'])

    def say(self,phrase,world='test',allow=True):
        return q.prepare(self.db,world,self.data,phrase,allow)

    def test_questions(self):
        for key,text in [('lars','У тебя вымогают десять септимов?'),
                         ('braith','Перестань обижать Ларса'),
                         ('amren','О чём вы спорили с женой?'),
                         ('ysolda','Ты хочешь стать торговкой?'),
                         ('andurs','Куда пропал твой амулет?'),
                         ('lucan','Вас что, ограбили?')]:
            with self.subTest(key=key):
                self.data=self.person(key,10 if key=='braith' else 0)
                proposal=self.say(text)['proposal']
                self.assertEqual((proposal['kind'],proposal['route']),('native_topic',key))
                self.assertEqual(proposal['owner'],self.data['instance_id'])
                self.assertNotIn('steps',proposal)

    def test_confirm_separately_and_reconcile(self):
        self.assertIn('proposal',self.say('Что у тебя случилось?'))
        self.assertIn('Обсудили',str(q.panel(self.root/'test')))
        self.assertIn('proposal',self.say('Давай помогу'))
        ack=dict(self.data,quest='000934F9',route='lars',selected=True)
        self.assertFalse(q.receipt(self.db,'test',dict(ack,quest='00000000')))
        self.assertTrue(q.receipt(self.db,'test',ack))
        self.assertIn('Ответ выбран',str(q.panel(self.root/'test')))
        self.assertNotIn('proposal',self.say('Я поговорю с ней'))
        q.reconcile(self.db,'test',dict(active_quests=[dict(id='000934F9',stage=10)]))
        q.receipt(self.db,'test',ack)
        self.assertIn('Задание начато',str(q.panel(self.root/'test')))
        self.data['target_data']['ru_task_stage']=10
        self.assertNotIn('proposal',self.say('Что там с Брейт?'))
        q.reconcile(self.db,'test',dict(ru_completed=['000934F9']))
        self.assertIn('Задание завершено',str(q.panel(self.root/'test')))
        self.assertNotIn('proposal',self.say('Давай помогу','another'))
        self.assertEqual(q.panel(self.root/'another'),[])

    def test_no_consent_or_unknown_engine_state(self):
        for stage in [-1,10,200,65536,None,True]:
            self.data=self.person('lars',stage)
            self.assertNotIn('proposal',self.say('Брейт тебя обижает?'))
        self.data=self.person('braith',0)
        self.assertFalse(self.say('Где Ларс?'))
        self.data=self.person('lars',0)
        for words in ['Нет, не буду говорить с Брейт','Привет','Пойдёшь со мной за деньги?']:
            self.assertNotIn('proposal',self.say(words))
        self.assertNotIn('proposal',self.say('Брейт?',allow=False))
        self.data.update(in_combat=True)
        self.assertNotIn('proposal',self.say('Брейт?'))
        self.data.update(in_combat=False,instance_id='00012345')
        self.assertNotIn('proposal',self.say('Брейт?'))

    def test_vanilla_menu_choice_keeps_speaker_roles(self):
        a=self.data['target_data']
        data=dict(npc_id=a['id'],instance_id=a['instance_id'],npc=a['name'],
                  ru_choice='Выбор',reply='Тогда жду тебя.',ru_task_stage=0)
        profiles.native(self.db,'test',data)
        q.vanilla_choice(self.db,'test',data)
        self.assertIn('Игрок — Выбор\nТы — Тогда жду тебя.',profiles.context(self.db,'test',a))
        self.assertIn('Ответ выбран',str(q.panel(self.root/'test')))
        self.assertNotIn('proposal',self.say('Я поговорю с ней'))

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

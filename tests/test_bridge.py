"""Offline playback of overlapping conversations. No subprocess, network or credentials."""
from pathlib import Path
import sys,threading,queue,json,io,tempfile,types,unittest
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'launcher'))
import dialogue_bridge as br

class Transport:
    def __init__(self):
        self.stdin=self;self.stdout=self
        self.out=queue.Queue();self.pending=None;self.started=threading.Event()
        self.t=0;self.threads=[];self.sent=[]
    def __iter__(self):return self
    def __next__(self):
        msg=self.out.get()
        if msg is None:raise StopIteration
        return json.dumps(msg).encode()
    def flush(self):pass
    def wait(self,n):return 0
    def close(self):self.out.put(None)
    def finish(self,tid,name):
        self.out.put(dict(method='item/agentMessage/delta',params=dict(threadId=tid,turnId='a',delta=name)))
        self.out.put(dict(method='turn/completed',params=dict(threadId=tid,turn=dict(id='a',status='completed'))))
    def write(self,raw):
        m=json.loads(raw)
        if 'id' not in m:return
        op=m['method'];p=m['params'];data={}
        if op=='thread/start':
            self.t+=1;data=dict(thread=dict(id='r'+str(self.t)))
        if op=='turn/start':
            tid=p['threadId']
            data={'turn':{'id':'a'}}
            self.sent.append(tid)
            if 'savejob' in str(p):
                self.pending=tid
                self.started.set()
            else:
                self.threads.append(tid)
        self.out.put({'id':m['id'],'result':data})
        if op=='turn/start' and 'savejob' not in str(p):self.finish(tid,'npc')

class BridgeTest(unittest.TestCase):
    def test_speech_can_finish_while_background_save_waits(self):
        def post(room,words,stream):
            req=object.__new__(br.Handler)
            req.server=types.SimpleNamespace(bridge=service)
            req.connection=types.SimpleNamespace(settimeout=lambda n:None)
            raw=json.dumps(dict(model=service.model,messages=[{'role':'user','content':words}],stream=stream)).encode()
            req.headers={'Content-Length':str(len(raw)),'X-Dialogue-Id':room,'Authorization':'Bearer '+service.secret}
            req.rfile=io.BytesIO(raw);req.wfile=io.BytesIO()
            req.send_response=lambda n:None
            req.send_header=lambda *a:None
            req.end_headers=lambda:None
            req.path='/v1/chat/completions'
            req.do_POST()
            result[words]=req.wfile.getvalue()
        with tempfile.TemporaryDirectory() as path:
            path=Path(path)
            (path/'.env').write_text('LOCAL_LLM_MODEL=offline-model\n', encoding='utf-8')
            path=path/'SentientRU'
            path.mkdir()
            trans=Transport()
            with patch.object(br,'find_codex',return_value='offline'),patch.object(br.sp,'Popen',return_value=trans):
                service=br.Dialogue(path,path)
                self.assertEqual(service.model,'offline-model')
                service.client=br.Codex(path)
                self.addCleanup(service.close)
                # Reproduce a live summary holding the bridge, with one direct turn arriving meanwhile.
                result={}
                bg=threading.Thread(target=post,args=('','savejob',False),daemon=True);bg.start()
                self.assertTrue(trans.started.wait(2))

                fg=threading.Thread(target=post,args=('abc123','speech',True),daemon=True);fg.start()
                fg.join(2)
                fast=not fg.is_alive()

                trans.finish(trans.pending,'memory')
                bg.join(1);fg.join(1)

                self.assertTrue(fast and not bg.is_alive() and not fg.is_alive(),result.keys())
                self.assertTrue(b'npc' in result['speech'] and b'memory' not in result['speech'] and b'memory' in result['savejob'])
                for i in range(10):post('abc123',str(i),bool(i%2))
                self.assertTrue(len(set(trans.threads[:8]))==1 and trans.threads[8]!=trans.threads[7])
                self.assertTrue(len(service.rooms)==1 and len(trans.sent)==12)

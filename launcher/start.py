"""Local Skyrim LE launcher. Sentient by Booska9185 / BooskTheBold, noncommercial share-alike.
https://github.com/Booska9185/Sentient-Skyrim-LE
"""
import sys,os,subprocess,shutil,time,json,urllib.request,winreg,contextlib,socket,traceback,uuid,ctypes
from pathlib import Path
BASE=Path(__file__).resolve().parent
GAME=BASE.parent
PARTS=BASE/'components'
def check_layout():
    for path in (GAME/'TESV.exe',GAME/'skse_loader.exe',BASE/'SkyrimLEAIChat.dll',
                 PARTS/'whisper/ggml-small-q5_1.bin',PARTS/'whisper/Release/whisper-server.exe'):
        if not path.is_file():raise RuntimeError('Missing / Не найден файл — '+str(path))
    if (GAME/'Data/RUPrivate.esp').exists() and not (GAME/'Data/SexLab.esm').exists():
        raise RuntimeError('RUPrivate.esp requires SexLab LE. Remove the optional plugin or install the dependency.')
LOGS=BASE/'logs'
DLL=Path(os.environ['WINDIR'])/'SysWOW64'
LOCAL='http://127.0.0.1:11439'
WPORT=18087
client=urllib.request.build_opener(urllib.request.ProxyHandler({}))
def http(url,payload=None,timeout=45):
    req=urllib.request.Request(url, data=json.dumps(payload).encode() if payload is not None else None,headers={'Content-Type':'application/json'})
    with client.open(req,timeout=timeout) as r:
        return r.read()
def running(name):
    listing=subprocess.check_output(['tasklist','/FI','IMAGENAME eq '+name,'/FO','CSV','/NH'],creationflags=subprocess.CREATE_NO_WINDOW)
    return (b'"'+name.lower().encode()+b'"') in listing.lower()
def logged_in():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,r'Software\Valve\Steam\ActiveProcess') as key:
            return bool(winreg.QueryValueEx(key,'ActiveUser')[0])
    except OSError:
        return False
def wait_for(check,seconds,fail,delay=.5,proc=None):
    until=time.monotonic()+seconds
    while time.monotonic()<until:
        if proc and proc.poll() is not None: raise RuntimeError(fail+' (код '+str(proc.returncode)+')')
        try:
            if check():return
        except (OSError,ValueError):pass
        time.sleep(delay)
    raise RuntimeError(fail)
def first_run_ready(ini,dll):
    # The Steam LE redistributable contains XAudio2_6 (Feb 2010).
    # Check only the three DLLs the executable imports directly.
    return ini.is_file() and all((dll/f).is_file() for f in ('d3dx9_42.dll','X3DAudio1_7.dll','xinput1_3.dll'))
def game_setup():
    check_layout()
    if running('TESV.exe'):raise RuntimeError('Сначала закрой уже запущенную Skyrim.')
    if not running('steam.exe') or not logged_in():
        print('Войди в Steam в открывшемся окне. Ожидаю вход...',flush=True)
        os.startfile('steam://open/main')
        wait_for(logged_in,600,'Вход в Steam не подтверждён. Войди в аккаунт с классической Skyrim.',2)
    ini=Path.home()/'Documents/My Games/Skyrim/SkyrimPrefs.ini'
    def ready():
        return first_run_ready(ini,DLL)
    if not ready() or running('SkyrimLauncher.exe'):
        print('Первый запуск Steam. Дождись установки DirectX и определения графики.\nВ окне настроек Skyrim выбери «Выход». Затем запуск с ИИ продолжится автоматически.',flush=True)
        if not running('SkyrimLauncher.exe'):
            os.startfile("steam://rungameid/72850")
        wait_for(lambda:running('SkyrimLauncher.exe') or running('TESV.exe') or ready(),600,'Steam не завершил настройку Skyrim. Проверь окно Steam.',2)
        time.sleep(3)
        wait_for(lambda:not running('SkyrimLauncher.exe') and not running('TESV.exe') and ready(),900,'Закрой обычную Skyrim и проверь первый запуск через Steam.',2)
        time.sleep(3)
def send_ipc(obj):
    raw=json.dumps(obj,ensure_ascii=False).encode('cp1251','replace')
    with socket.create_connection(('127.0.0.1',50007),5) as conn:
        conn.settimeout(2 if obj.get('command')=='shutdown' else 120)
        conn.sendall(str(len(raw)).encode()+b'\n'+raw)
        with conn.makefile('rb') as f:
            while True:
                header=f.readline(64)
                if not header:break
                data=json.loads(f.read(int(header)).decode('cp1251'))
                yield data
                if data.get('done',True):break
def check_ports():
    for port in (11439,WPORT,50007,50008):
        with socket.socket() as sock:
            try: sock.bind(('127.0.0.1',port))
            except OSError: raise RuntimeError(f'Локальный порт {port} занят. Проверь, не открыт ли второй запуск НейроСкайрима.')
def service_flags(name):
    flags = subprocess.CREATE_NO_WINDOW
    if name == 'whisper':
        flags |= subprocess.ABOVE_NORMAL_PRIORITY_CLASS
    return flags
@contextlib.contextmanager
def services(game,parts,logs,*,on_boot=None):
    check_ports()
    logs.mkdir(parents=True,exist_ok=True)
    env={**os.environ,'PYTHONUTF8':'1','SKYRIMAI_COMPONENTS':str(parts),'SENTIENT_GAME_ID':'skyrim_le',
         'OPENBLAS_NUM_THREADS':'1','OMP_NUM_THREADS':'4','MIC_START_ON':'false'}
    procs=[]
    from skyrim_session import Children
    from skyrim_audio import names
    names()
    def spawn(name,args,cwd):
        with (logs/(name+'.log')).open('wb') as log:
            p=subprocess.Popen(args,cwd=cwd,env=env,stdin=subprocess.DEVNULL,stdout=log,stderr=log,creationflags=service_flags(name))
        procs.append(p)
        children.own(p)
        return p
    daemon=None
    sys.path.insert(0,str(BASE))
    from dialogue_bridge import Dialogue
    bridge=Dialogue(BASE,logs)
    children=Children()
    try:
        print('Codex Fast. Текст реплик и игровой контекст отправляются в Codex. Звук обрабатывается на ПК.\nРасходуется лимит Codex. Беседы между NPC выключены до F8. F7 — приоритет игрока.',flush=True)
        print('Запускаю распознавание, голоса и порт диалогов. Микрофон выключен до F7.',flush=True)
        w=parts/'whisper'
        acoustic='ggml-small-q5_1.bin'
        rec=spawn('whisper',[w/'Release/whisper-server.exe','-m',acoustic,'-l','ru','--host','127.0.0.1','--port',str(WPORT),'-t','8','-bs','2','-ng','-sns','-nf','-nt'],w)
        # Bring up Codex while the backup ASR service initializes on the SSD.
        bridge.start()
        wait_for(lambda:http(f'http://127.0.0.1:{WPORT}/'),240,'Не запустилось распознавание речи.',proc=rec)
        if not json.loads(http(LOCAL+'/health',timeout=5)).get('ready'):
            raise RuntimeError('Codex не вышел на связь.')
        env['SKYRIMAI_DIALOGUE_TOKEN']=bridge.secret
        daemon=spawn('sentient',[sys.executable,'-I','-B','-u','-X','utf8',BASE/'start.py','--daemon'],game)
        marker=game/'daemon_ready.json'
        if on_boot is not None:
            if daemon.poll() is not None:raise RuntimeError('Служба диалогов остановлена до запуска игры.')
            on_boot()
        wait_for(lambda:marker.is_file() and json.loads(marker.read_text(encoding='utf-8'))['pid']==daemon.pid,420,'Sentient не вышел на связь.',proc=daemon)
        print('Диалоги Codex готовы. F7 — говорить, F6 — собеседник, F8 — беседы жителей при выключенном микрофоне.',flush=True)
        print('Имя и история героя — http://127.0.0.1:50008/#character',flush=True)
        print('Жители и их память — http://127.0.0.1:50008/#people',flush=True)
        print('Характер, брань и длина паузы — http://127.0.0.1:50008/#settings',flush=True)
        yield daemon
    finally:
        try:
            if daemon and daemon.poll() is None:
                try:
                    list(send_ipc({'command':'shutdown'}))
                    daemon.wait(timeout=3)
                except Exception:pass
            for proc in reversed(procs):
                with contextlib.suppress(OSError,subprocess.TimeoutExpired):
                    if proc.poll() is None:
                        proc.terminate()
                        proc.wait(2)
        finally:
            children.close()
            bridge.close()

def daemon_main():
    sys.path.insert(0,str(BASE))
    comp=Path(os.environ['SKYRIMAI_COMPONENTS'])
    sys.path[:0]=[str(comp/'pylibs'),str(comp/'speech')]
    if (comp/'voices'/'v5_6_ru.pt').is_file():
        try:
            import torch
            torch.set_num_threads(4)
        except Exception as exc:
            print("PyTorch preload:",type(exc).__name__)
    sys.path.insert(0,str(Path.cwd()))
    print("Opening the Sentient game modules...",flush=True)
    import main
    from skyrim_ru_voice import warmup,model
    if not warmup():
        print('Silero недоступен. Готовлю резервную озвучку Piper.',flush=True)
        for name in ('irina','dmitri','denis','ruslan'):
            model(name)
    # When Silero is healthy, skyrim_ru_voice._piper loads a fallback voice
    # lazily under its existing audio lock, only if a line fails to synthesize.
    os.environ['SKYRIMAI_STREAM_ASR']='0'
    if (comp/'tone'/'model.onnx').is_file():
        try:
            from skyrim_ru_asr import warmup as warm_asr
            if warm_asr():
                os.environ['SKYRIMAI_STREAM_ASR']='1'
        except Exception as exc:
            print("T-one fallback:",type(exc).__name__)
    main.main()
def launch_session():
    start_time=time.monotonic()
    def record(event):
        line='%s +%.2fs %s' % (time.strftime('%Y-%m-%d %H:%M:%S'), time.monotonic()-start_time, event)
        try:
            with (LOGS/'boot-timing.log').open('w' if event=='begin' else 'a',encoding='utf-8') as f:
                print(line,file=f)
        except OSError:pass
    record('begin')
    launch_time=None
    started=False
    import threading,skyrim_audio
    stop_audio=threading.Event()
    tracking=None
    def open_game():
        nonlocal launch_time,started,tracking
        if running('TESV.exe') or running('skse_loader.exe'):
            raise RuntimeError('Skyrim уже запущена.')
        print('Запускаю Skyrim. Голоса загружаются параллельно. Оставь это окно открытым.',flush=True)
        launch_time = time.time() - 3
        record('skse_loader')
        subprocess.Popen([GAME/'skse_loader.exe'],cwd=GAME)
        wait_for(lambda:running('TESV.exe'),180,'Skyrim не запустилась. Проверь окно SKSE и вход в Steam.',1)
        started=True
        record('TESV started')
        tracking=threading.Thread(target=skyrim_audio.track,args=(GAME,stop_audio),name='Skyrim output',daemon=True)
        tracking.start()
    try:
        with services(GAME,PARTS,LOGS,on_boot=open_game) as daemon:
            record('speech ready')
            while running('TESV.exe'):
                time.sleep(.8)
                if daemon.poll() is not None:
                    raise RuntimeError('Служба диалогов остановлена. Проверь журнал Sentient.')
            log=Path.home()/'Documents/My Games/Skyrim/SKSE/skse.log'
            if not log.is_file() or log.stat().st_mtime < launch_time:
                raise RuntimeError('Игра завершилась до запуска SKSE. При ошибке Steam открой Skyrim один раз в библиотеке, закрой её и запусти этот ярлык снова.')
    except Exception:
        # Keep the active plugin list intact if the game outlives the daemon.
        if started and running('TESV.exe'):
            print('Озвучка не запустилась. Игра остаётся открытой. Список модов восстановится после выхода.',flush=True)
            while running('TESV.exe'):time.sleep(4)
        raise
    finally:
        stop_audio.set()
        if tracking is not None:tracking.join(timeout=1)
        record('end')


def play():
    sys.path.insert(0,str(BASE))
    from skyrim_session import exclusive,TempFiles
    with exclusive(running):
        if running('TESV.exe') or running('skse_loader.exe'):raise RuntimeError('Close Skyrim before starting the launcher.')
        check_ports()
        files=TempFiles(BASE,GAME,Path(os.environ['LOCALAPPDATA'])/'Skyrim')
        files.recover()
        play_locked(files)
def play_locked(files):
    game_setup()
    check_ports()
    LOGS.mkdir(parents=True,exist_ok=True)
    print('F7 — микрофон. Во вступлении и сюжетных сценах доступны короткие ответы без управления NPC. Во время реплик игры ответы появятся текстом.',flush=True)
    print('F8 при выключенном микрофоне — разговоры в пути, если есть двое попутчиков. Ещё раз F8 — тишина. F7 — говорить самому.',flush=True)
    if (GAME/'Data/RUPrivate.esp').is_file():print('Для пары — «Проведём ночь вместе?» Только при взаимном согласии. Y — подтвердить, N — отказ или остановка. После сцены включи микрофон F7.',flush=True)
    print('До трёх личных спутников отдельно от банды. «Стань моим напарником», «Нанимаю тебя за 500 монет», «Я тебя отпускаю».',flush=True)
    print('Банда — «Вступай в мою банду», «Здесь будет наш штаб», «Иди на базу».',flush=True)
    print('Обращайся по имени или наведи прицел. Для обмена назови вещь и количество.\nСверь, что отдаёшь и получаешь. Y — принять, N — отказ. Без Y обмена нет. На решение 30 секунд.\nВ таверне скажи «Покажи комнату». Показ бесплатный. Аренда — через E у хозяина.',flush=True)
    try:
        files.start()
        launch_session()
    finally:
        if not running('TESV.exe') and not running('skse_loader.exe'):files.recover()
if __name__=='__main__':
    if '--daemon' in sys.argv:
        daemon_main()
    else:
        try:play()
        except Exception as e:
            LOGS.mkdir(exist_ok=True)
            (LOGS/'error.log').write_text(traceback.format_exc(),encoding='utf-8')
            print('\nОшибка запуска.',e,'\nЖурналы находятся в',LOGS,flush=True)
            sys.exit(1)

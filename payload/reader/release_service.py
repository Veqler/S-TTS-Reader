"""Portable launch boundary; existing synthesis/player code remains unchanged.

Start once before playing. Waits for the game, starts the reader, and requests
its normal shutdown after the game exits. Never starts or terminates the game.
"""
from __future__ import annotations
import argparse,ctypes,json,os,subprocess,sys,time
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path
from functools import partial
from release_dependency import inspect_dependency, adapter


def game_running():
    result=subprocess.run(['tasklist','/FO','CSV','/NH'],capture_output=True,text=True,check=True)
    return any(line.lower().lstrip().startswith(('"witcher3.exe",','"witcher3_dx12.exe",')) for line in result.stdout.splitlines())


def documents():
    target=ctypes.create_unicode_buffer(32768)
    if ctypes.windll.shell32.SHGetFolderPathW(None,5,None,0,target)!=0:
        raise OSError('Windows Documents folder unavailable')
    return Path(target.value)


def game_log_paths(work):
    settings_path = work/'reader-settings.json'
    try:
        settings = json.loads(settings_path.read_text(encoding='utf-8-sig'))
    except FileNotFoundError:
        settings = {}
    if not isinstance(settings, dict):
        raise ValueError(f'{settings_path} must contain a JSON object')
    override = settings.get('script_log_path', '')
    if not isinstance(override, str):
        raise ValueError('script_log_path must be a path string')
    override = override.strip()
    if override:
        path = Path(os.path.expandvars(override)).expanduser()
        if not path.is_absolute():
            raise ValueError('script_log_path must be an absolute file path')
    try:
        game_dir = documents()/'The Witcher 3'
    except OSError:
        if not override:
            raise
        game_dir = None
    return (path if override else game_dir/'scriptslog.txt'), game_dir


def child_arguments(app,log,ready_timeout=30,game_settings_dir=None):
    return [str(app/'runtime/python.exe'),str(app/'release_service.py'),'--reader','--app',str(app),
            '--ready-timeout',str(ready_timeout),
            '--game-settings-dir',str(game_settings_dir) if game_settings_dir else '',
            '--log',str(log)]


def request_stop(work,before):
    # Service lock ensures a single reader owns newly created sessions here.
    for folder in work.glob('session-*'):
        if folder.name not in before and folder.is_dir() and not folder.is_symlink() and (folder/'audio-session.lock').is_file():
            (folder/'stop.request').write_text('service shutdown\n',encoding='utf-8')


def monitor(child,is_game_running,stop,sleep=time.sleep):
    misses=0
    while child.poll() is None:
        if is_game_running():misses=0
        else:misses+=1
        if misses>=3:
            stop();return
        sleep(1)


def reader(app,log,ready_timeout=30,game_settings_dir=''):
    work=app/'work'
    sys.path.insert(0,str(app/'app/experiments/book_panel'))
    import run_reader_state
    game=Path(json.loads((app/'installation.json').read_text(encoding='utf-8'))['game'])
    dependency=inspect_dependency(game)
    from tw3se_client import send
    proof=adapter.probe_contract(send,dependency['pipe'],expected_version=dependency['version'],timeout=ready_timeout)
    print('S+TTS Reader: TW3SE runtime contract verified: '+proof['version'],flush=True)
    # Reuse the configurable publisher; synthesis/audio code is unchanged.
    attach=run_reader_state.attach_state
    publisher=partial(run_reader_state.LatestStatePublisher,pipe=dependency['pipe'])
    run_reader_state.attach_state=lambda session:attach(session,publisher_factory=publisher)
    lock=run_reader_state.ReaderLock
    run_reader_state.ReaderLock=lambda:lock(work/'reader.lock')
    sys.argv=[str(app/'app/experiments/book_panel/run_reader_state.py'),
        '--log',str(log),'--config',str(app/'config.json'),'--hotkeys',str(app/'hotkeys.json'),
        '--ffmpeg',str(app/'bin/ffmpeg.exe'),'--work-dir',str(work),
        '--trace',str(work/'reader.log'),'--game-settings-dir',game_settings_dir,
        '--manual-play','--warm-stream','--buffered-seek']
    return run_reader_state.main()


def service(app,game_process=None):
    if not (app/'installation.json').is_file():raise ValueError('Run INSTALL.cmd before starting S+TTS Reader')
    game=Path(json.loads((app/'installation.json').read_text(encoding='utf-8'))['game'])
    dependency=inspect_dependency(game)
    for warning in dependency['warnings']:
        print('S+TTS Reader compatibility: '+warning,flush=True)
    sys.path.insert(0,str(app/'app/experiments/book_panel'))
    from single_instance import ReaderLock
    work=app/'work';work.mkdir(exist_ok=True)
    with ReaderLock(work/'service.lock') as acquired:
        if not acquired:
            print('S+TTS Reader is already running.');return 3
        if game_process is None:
            print('S+TTS Reader: waiting for The Witcher 3. Start the game normally.',flush=True)
            while not game_running():time.sleep(1)
        else:
            if not game_process.running():return 0
            from release_autostart import contain_reader_tree
            contain_reader_tree()
            print(f'S+TTS Reader autostart: host_pid={os.getpid()} game_pid={game_process.pid}',flush=True)
        log, game_settings_dir = game_log_paths(work)
        log_message = f'{time.strftime("%Y-%m-%d %H:%M:%S")} S+TTS Reader game log: {log}'
        print(log_message, flush=True)
        if game_process is None:
            with (work/'startup.log').open('a', encoding='utf-8') as startup:
                startup.write(log_message+'\n')
        before={p.name for p in work.glob('session-*')}
        environment=os.environ.copy()
        for key in ('PYTHONPATH','PYTHONHOME','VIRTUAL_ENV','CONDA_PREFIX'):environment.pop(key,None)
        environment['PYTHONDONTWRITEBYTECODE']='1'
        # The reader logs localized titles to inherited Windows output streams.
        environment['PYTHONIOENCODING']='utf-8'
        extra=({'creationflags':getattr(subprocess,'CREATE_NO_WINDOW',0),'stdout':sys.stdout,'stderr':sys.stderr}
               if game_process is not None else {})
        child=subprocess.Popen(child_arguments(app, log,
                                              ready_timeout=120 if game_process is not None else 30,
                                              game_settings_dir=game_settings_dir),
                               cwd=app,env=environment,**extra)
        print(f'S+TTS Reader: reader_pid={child.pid}',flush=True)
        stop=lambda:request_stop(work,before)
        try:
            monitor(child,game_process.running if game_process is not None else game_running,stop)
        finally:
            if child.poll() is None:
                # Session creation can lag a shutdown request during imports/preload.
                for _ in range(30):
                    stop()
                    try:child.wait(timeout=1);break
                    except subprocess.TimeoutExpired:pass
                else:
                    child.terminate();child.wait(timeout=10)
                    raise RuntimeError('Reader did not stop normally; diagnostic retained in work/reader.log')
        print(f'S+TTS Reader: stopped, reader_exit={child.returncode}',flush=True)
        return child.returncode


def autostart(app):
    # Host was started directly by TW3SE CreateProcess. Validate that exact parent.
    from release_autostart import GameProcess
    work=app/'work';work.mkdir(exist_ok=True)
    log=work/'startup.log'
    if log.is_file() and log.stat().st_size>2*1024*1024:
        os.replace(log,work/'startup.previous.log')
    with log.open('a',encoding='utf-8',buffering=1) as stream, redirect_stdout(stream),redirect_stderr(stream):
        process=None
        try:
            print(time.strftime('%Y-%m-%d %H:%M:%S')+' S+TTS Reader automatic start',flush=True)
            game=Path(json.loads((app/'installation.json').read_text(encoding='utf-8'))['game'])
            process=GameProcess(os.getppid(),game/'bin/x64_dx12/witcher3.exe')
            return service(app,process)
        except (OSError,ValueError,RuntimeError,subprocess.SubprocessError) as exc:
            print('S+TTS Reader automatic start failed: '+str(exc),flush=True)
            return 2
        finally:
            if process is not None:process.close()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--app',type=Path,default=Path(__file__).resolve().parent)
    parser.add_argument('--reader',action='store_true');parser.add_argument('--log',type=Path)
    parser.add_argument('--game-settings-dir',default='')
    parser.add_argument('--autostart',action='store_true')
    parser.add_argument('--ready-timeout',type=int,default=30,choices=(30,120))
    args=parser.parse_args();app=args.app.resolve();os.chdir(app)
    if args.reader:
        if not args.log:parser.error('--reader requires --log')
        return reader(app,args.log,args.ready_timeout,args.game_settings_dir)
    if args.autostart:return autostart(app)
    return service(app)

if __name__=='__main__':
    try:raise SystemExit(main())
    except KeyboardInterrupt:raise SystemExit(130)
    except (ValueError,OSError,RuntimeError) as exc:
        print('S+TTS Reader cannot start: '+str(exc),file=sys.stderr)
        raise SystemExit(2)

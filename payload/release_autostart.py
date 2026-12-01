"""Own installation data and Windows lifetime boundary. No game launch or DLL plugin."""
import ctypes
from ctypes import wintypes
from pathlib import Path
import subprocess

INIT='Mods/modSTTSRuntime/tw3se/init.lua'
CONFIG='Mods/modSTTSRuntime/tw3se/stts_launch.lua'
HELPER='Mods/modSTTSRuntime/content/scripts/local/stts_runtime.ws'
OWN_RUNTIME={INIT,CONFIG,HELPER}
_jobs=[] # Keep private noninheritable handles until process exit (never close while alive).


def lua_string(text):
    if any(c in text for c in ('\0','\r','\n','"')):
        raise ValueError('Unsupported installation path characters')
    return '"'+text.replace('\\','\\\\')+'"'


def launch_config(app):
    app=app.resolve()
    runtime=str(app/'runtime/python.exe');script=str(app/'release_service.py')
    # list2cmdline is Windows argv quoting, not shell quoting. No cmd.exe is involved.
    command=subprocess.list2cmdline([runtime,'-B',script,'--autostart','--app',str(app)])
    # Command quotes are generated, unlike path quotes which Windows filenames cannot contain.
    values={'runtime':runtime,'script':script,'cwd':str(app)}
    lines=['-- Generated only by the S+TTS installer. No user/game text.','return {schema = 1,']
    lines += ['  '+key+' = '+lua_string(value)+',' for key,value in values.items()]
    escaped=command.replace('\\','\\\\').replace('"','\\"')
    lines += ['  command = "'+escaped+'",','}']
    return ('\n'.join(lines)+'\n').encode('utf-8')


def kernel():
    k=ctypes.WinDLL('kernel32',use_last_error=True)
    k.OpenProcess.argtypes=(wintypes.DWORD,wintypes.BOOL,wintypes.DWORD);k.OpenProcess.restype=wintypes.HANDLE
    k.QueryFullProcessImageNameW.argtypes=(wintypes.HANDLE,wintypes.DWORD,wintypes.LPWSTR,ctypes.POINTER(wintypes.DWORD))
    k.QueryFullProcessImageNameW.restype=wintypes.BOOL
    k.WaitForSingleObject.argtypes=(wintypes.HANDLE,wintypes.DWORD);k.WaitForSingleObject.restype=wintypes.DWORD
    k.CloseHandle.argtypes=(wintypes.HANDLE,);k.CloseHandle.restype=wintypes.BOOL
    return k


class GameProcess:
    """Hold the originating game handle, so a restart/PID reuse cannot extend this session."""
    def __init__(self,pid,expected):
        self.k=kernel();self.pid=pid;self.handle=self.k.OpenProcess(0x100000|0x1000,False,pid)
        if not self.handle:raise OSError(ctypes.get_last_error(),'Cannot observe originating game')
        try:
            count=wintypes.DWORD(32768);path=ctypes.create_unicode_buffer(count.value)
            if not self.k.QueryFullProcessImageNameW(self.handle,0,path,ctypes.byref(count)):
                raise OSError(ctypes.get_last_error(),'Cannot identify originating game')
            if Path(path.value).resolve()!=Path(expected).resolve():
                raise ValueError('Autostart parent is not the installed game; no reader started')
            if not self.running():raise ValueError('Originating game has already exited')
        except BaseException:
            self.close();raise

    def running(self):
        result=self.k.WaitForSingleObject(self.handle,0)
        if result==0x102:return True
        if result==0:return False
        raise OSError(ctypes.get_last_error(),'Cannot monitor originating game')

    def close(self):
        if self.handle:self.k.CloseHandle(self.handle);self.handle=None


class BasicLimits(ctypes.Structure):
    _fields_=[('process_time',ctypes.c_int64),('job_time',ctypes.c_int64),('flags',wintypes.DWORD),
              ('minimum',ctypes.c_size_t),('maximum',ctypes.c_size_t),('active',wintypes.DWORD),
              ('affinity',ctypes.c_size_t),('priority',wintypes.DWORD),('scheduling',wintypes.DWORD)]


class Limits(ctypes.Structure):
    _fields_=[('basic',BasicLimits),('io',ctypes.c_uint64*6),('process_memory',ctypes.c_size_t),
              ('job_memory',ctypes.c_size_t),('peak_process',ctypes.c_size_t),('peak_job',ctypes.c_size_t)]


def contain_reader_tree():
    """Contain this own host and its descendants, never its game parent.

    Windows closes the last private job handle on host exit/crash and kills any
    remaining owned descendants. Normal shutdown still uses existing stop requests.
    """
    k=kernel()
    k.CreateJobObjectW.argtypes=(ctypes.c_void_p,wintypes.LPCWSTR);k.CreateJobObjectW.restype=wintypes.HANDLE
    k.SetInformationJobObject.argtypes=(wintypes.HANDLE,ctypes.c_int,ctypes.c_void_p,wintypes.DWORD)
    k.SetInformationJobObject.restype=wintypes.BOOL
    k.GetCurrentProcess.argtypes=();k.GetCurrentProcess.restype=wintypes.HANDLE
    k.AssignProcessToJobObject.argtypes=(wintypes.HANDLE,wintypes.HANDLE);k.AssignProcessToJobObject.restype=wintypes.BOOL
    job=k.CreateJobObjectW(None,None)
    if not job:raise OSError(ctypes.get_last_error(),'Cannot create reader process group')
    limits=Limits();limits.basic.flags=0x2000 # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if not k.SetInformationJobObject(job,9,ctypes.byref(limits),ctypes.sizeof(limits)):
        error=ctypes.get_last_error();k.CloseHandle(job);raise OSError(error,'Cannot configure reader process group')
    if not k.AssignProcessToJobObject(job,k.GetCurrentProcess()):
        error=ctypes.get_last_error();k.CloseHandle(job);raise OSError(error,'Cannot contain reader descendants')
    _jobs.append(job)

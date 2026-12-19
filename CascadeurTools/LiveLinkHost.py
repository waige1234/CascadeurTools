"""External Windows-only diagnostics and graceful retirement of a disposable Live Link host.

Never run this in Cascadeur. Does not stop a socket directly, dismiss a dialog,
close a scene, save files, or force termination. Reopen the UI and MCP separately.
"""
import ast
import json
import os
from pathlib import Path
import subprocess

from . import Bridge
from ._core import install_root


def _blank_snapshot():
    """Run read-only in the editor through Bridge, never through generic batch replay."""
    from PySide6.QtGui import QGuiApplication
    from . import Actions, AutoPhysics, IKConstraints, Jobs, Scene, Timeline, Viewport, _host
    info = Scene.info()
    timeline = Timeline.info()
    visible = [(w.objectName(), w.title()) for w in QGuiApplication.allWindows() if w.isVisible()]
    idle = (len(Scene.list_scenes()) == 1 and info['name'] == 'untitled.casc'
            and not info['path'] and not info['object_count'] and not info['selection_count']
            and timeline['frame_count'] == 1 and timeline['layer_count'] == 1
            and not Timeline.playback()['playing'] and not Jobs.active() and not _host.dialog()
            and not _host.preferences_open() and not AutoPhysics.enabled()
            and not Viewport.render_state()['active'] and not IKConstraints.status()['active']
            and not any(Actions.ik_settings().values()) and not Scene._pending_imports
            and visible == [('MainWindow', 'Cascadeur')])
    return dict(pid=os.getpid(), hwnd=int(_host._window().winId()), blank_idle=bool(idle))


def _inspect(pid, born=0, hwnd=0):
    if os.name != 'nt' or os.getpid() == pid:
        raise RuntimeError('Run in external Windows Python')
    if any(type(x) != int or x < 0 for x in (pid, born, hwnd)) or not pid:
        raise ValueError('Invalid process identity')
    # Only numeric values and the known installation path are passed through the environment.
    env = dict(os.environ, CT_HOST=str(pid), CT_BORN=str(born), CT_HWND=str(hwnd),
               CT_EXE=str(install_root()/'cascadeur.exe'))
    cmd = r"""
$ErrorActionPreference='Stop'
$id=[int]$env:CT_HOST
$p=Get-Process -Id $id
# Retain a process handle before Exit. Windows PowerShell can otherwise return a null ExitCode.
$null=$p.Handle
if($p.Path -ne $env:CT_EXE){throw 'Not this Cascadeur installation'}
$owner=@(Get-NetTCPConnection -State Listen -LocalPort 8765)
if($owner.Count -ne 1 -or $owner[0].OwningProcess -ne $id -or $owner[0].LocalAddress -ne '127.0.0.1'){throw 'Wrong MCP owner'}
$udp=@(Get-NetUDPEndpoint | Where-Object OwningProcess -eq $id | Select-Object LocalAddress,LocalPort)
$p.Refresh()
$r=@{pid=$id;born=$p.StartTime.ToUniversalTime().Ticks;hwnd=$p.MainWindowHandle.ToInt64();udp=$udp;closed=$false}
if([long]$env:CT_BORN -ne 0){
    if($r.born -ne [long]$env:CT_BORN -or $r.hwnd -ne [long]$env:CT_HWND -or !$p.Responding -or
       !$r.hwnd -or $p.MainWindowTitle -ne 'Cascadeur'){throw 'Host changed'}
    $ports=@($udp | ForEach-Object LocalPort | Sort-Object)
    if(($ports -join ',') -ne '5454,6666' -or @($udp | Where-Object LocalAddress -ne '127.0.0.1').Count){
        throw 'Unexpected UDP endpoints'
    }
    if(!$p.CloseMainWindow() -or !$p.WaitForExit(20000)){throw 'Exit not confirmed. Inspect window. Do not force.'}
    $r.exit_code=$p.ExitCode
    $r.closed=$true
    $r.after=@(Get-NetUDPEndpoint | Where-Object OwningProcess -eq $id | Select-Object LocalAddress,LocalPort)
}
$r | ConvertTo-Json -Compress -Depth 5
"""
    result = subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', cmd],
                            capture_output=True, env=env, timeout=40)
    if result.returncode:
        raise RuntimeError(result.stderr.decode(errors='replace')[:500])
    return json.loads(result.stdout)


def inspect(pid):
    """Read the PID, process start ticks and UDP bindings for this install's MCP owner."""
    return _inspect(pid)


def _guard(identity, snapshot, born):
    if (type(born) != int or born <= 0 or born != identity['born'] or
            snapshot.get('pid') != identity['pid'] or not identity['hwnd'] or
            snapshot.get('hwnd') != identity['hwnd'] or snapshot.get('blank_idle') is not True):
        raise RuntimeError('Requires the same idle, untitled, empty test host')
    if sorted((row['LocalAddress'], row['LocalPort']) for row in identity['udp']) != [
            ('127.0.0.1', 5454), ('127.0.0.1', 6666)]:
        raise RuntimeError('Not the isolated two-port sender')


def retire_test_host(pid, born, *, owned=False, receiver_removed=False, confirm=False):
    """Exit only an explicitly owned temporary host after removing the UE source. No restart."""
    if any(x is not True for x in (owned, receiver_removed, confirm)):
        raise ValueError('Confirm ownership, receiver removal, and exit explicitly')
    identity = inspect(pid)
    if identity['born'] != born:
        raise RuntimeError('Process changed')
    Bridge.run({'op':'Scene.info'})
    answer = Bridge.run_script("__import__('CascadeurTools.LiveLinkHost',fromlist=['_blank_snapshot'])._blank_snapshot()")
    snapshot = ast.literal_eval(answer['value'])
    _guard(identity, snapshot, born)
    if Bridge.health()['queued'] != 0:
        raise RuntimeError('Pending MCP work')
    result = _inspect(pid, born, identity['hwnd'])
    if not result['closed'] or result['exit_code'] != 0 or result['after']:
        raise RuntimeError('No confirmed clean exit: ' + repr(result))
    return result

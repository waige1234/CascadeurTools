"""External Windows-only diagnostics and graceful retirement of a disposable Live Link host.

Never run this in Cascadeur. Does not stop a socket directly, dismiss a dialog,
close a scene, save files, or force termination. Reopen the UI and MCP separately.
"""
import ast
import json
import os
import subprocess

from . import Bridge
from ._core import install_root


_NATIVE = [('127.0.0.1', 5454), ('127.0.0.1', 6666)]


def _preview_idle():
    from . import LiveLinkPlayback
    state = LiveLinkPlayback.status()
    return state.get('active') is False and not state.get('cleanup_errors')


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
    return dict(pid=os.getpid(), hwnd=int(_host._window().winId()), blank_idle=bool(idle),
                preview_idle=_preview_idle())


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
    try:
        result = subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', cmd],
                                capture_output=True, env=env, timeout=40)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError('Host probe timed out. Inspect the PID and ports before any further action.') from exc
    if result.returncode:
        raise RuntimeError(result.stderr.decode(errors='replace')[:500])
    return json.loads(result.stdout)


def inspect(pid):
    """Read the PID, process start ticks and UDP bindings for this install's MCP owner."""
    return _inspect(pid)


def _bindings(identity):
    rows = identity.get('udp')
    if not isinstance(rows, list) or any(
            not isinstance(row, dict) or not isinstance(row.get('LocalAddress'), str)
            or not row['LocalAddress'] or type(row.get('LocalPort')) is not int
            or not 1 <= row['LocalPort'] <= 65535 for row in rows):
        raise RuntimeError('Unconfirmed UDP endpoint list')
    return sorted((row['LocalAddress'], row['LocalPort']) for row in rows)


def audit(pid, *, expected_born=None):
    """Read this MCP owner's UDP bindings without contacting or changing its scene.

    clean means no UDP endpoints on this PID. native_bound means exactly the
    loopback pair, even when unsubscribed. Other combinations are unexpected.
    Pass the previous result's born ticks to reject PID reuse. This does not
    test multicast membership or make any assertion about other processes.
    """
    if expected_born is not None and (type(expected_born) is not int or expected_born <= 0):
        raise ValueError('Expected positive process start ticks')
    info = inspect(pid)
    if (info.get('pid') != pid or type(info.get('born')) is not int or info['born'] <= 0
            or (expected_born is not None and info['born'] != expected_born)):
        raise RuntimeError('Process changed or identity unavailable')
    endpoints = _bindings(info)
    state = 'clean' if not endpoints else 'native_bound' if endpoints == _NATIVE else 'unexpected'
    return dict(info, state=state, bound_ports=sorted(port for _, port in endpoints))


def _guard(identity, snapshot, born):
    if (type(born) != int or born <= 0 or born != identity['born'] or
            snapshot.get('pid') != identity['pid'] or not identity['hwnd'] or
            snapshot.get('hwnd') != identity['hwnd'] or snapshot.get('blank_idle') is not True):
        raise RuntimeError('Requires the same idle, untitled, empty test host')
    if snapshot.get('preview_idle') is not True:
        raise RuntimeError('Preview active, cleanup incomplete, or old LiveLinkHost snapshot')
    if _bindings(identity) != _NATIVE:
        raise RuntimeError('Not the isolated two-port sender')


def _mcp_idle():
    state = Bridge.health(timeout=5)
    if (not isinstance(state, dict) or state.get('ok') is not True
            or type(state.get('queued')) is not int or state['queued'] != 0):
        raise RuntimeError('Pending MCP work or unconfirmed server health')


def retire_test_host(pid, born, *, owned=False, receiver_removed=False, confirm=False):
    """Exit only an explicitly owned temporary host after removing the UE source.

    Run with exclusive control of the editor. Never retry a timeout automatically.
    No restart, socket manipulation, forced exit or dialog handling.
    """
    if any(x is not True for x in (owned, receiver_removed, confirm)):
        raise ValueError('Confirm ownership, receiver removal, and exit explicitly')
    identity = audit(pid, expected_born=born)
    if born is None or identity['state'] != 'native_bound':
        raise RuntimeError('Expected a confirmed isolated two-port sender')
    _mcp_idle()
    scene = Bridge.run({'op':'Scene.info'}, timeout=35)
    if (scene.get('name') != 'untitled.casc' or scene.get('path') != ''
            or scene.get('object_count') != 0 or scene.get('selection_count') != 0):
        raise RuntimeError('First scene check was not blank')
    answer = Bridge.run_script(
        "__import__('CascadeurTools.LiveLinkHost',fromlist=['_blank_snapshot'])._blank_snapshot()",
        timeout=35)
    if (answer.get('ok') is not True
            or any('error' in str(m.get('level', '')).lower() for m in answer.get('messages', []))):
        raise RuntimeError('Unconfirmed MCP snapshot or host error')
    snapshot = ast.literal_eval(answer['value'])
    _guard(identity, snapshot, born)
    _mcp_idle()
    result = _inspect(pid, born, identity['hwnd'])
    if (result.get('pid') != pid or result.get('born') != born
            or result.get('hwnd') != identity['hwnd'] or result.get('closed') is not True
            or type(result.get('exit_code')) is not int or result['exit_code'] != 0
            or result.get('after') != []):
        raise RuntimeError('No confirmed clean exit: ' + repr(result))
    return result

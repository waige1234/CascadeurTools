"""Opt-in timing and skin checks for a disposable prepared Quinn scene."""
import math
from . import live_character as h
from .. import FastIK, Pose, Keyframe, AnimationDiff


def channel(peer,tag,*,targets=False):
    h.guard()
    s = h._state
    if not tag.isalnum() or s['kind']!='ue5':
        raise ValueError('Use a simple tag and the copied Quinn fixture')
    names = [v['name'] for v in s['base']['tracks'].values()]
    path = str(s['folder']/tag)
    mesh = None
    if peer=='blender':
        from .. import AdvancedRetarget
        mesh = AdvancedRetarget.verify_skin(0,0)['meshes'][0]['id']
    data = FastIK.channel(path,peer,names,1,31,targets=['hand.target'] if targets else None,mesh=mesh)
    link = s[tag] = dict(channel=path,session=data['session'])
    return link


def run(offset=0.,tag=None,*,incoming=None):
    h.guard()
    s = h._state
    x,y,z = s['hand']['args']['target']
    goals = {f:[x+offset+f*.07,y+f*.06,z] for f in range(1,32)}
    spec = dict(kind='chain',args=dict(points=s['hand']['args']['points']),curves=dict(target=goals))
    if incoming:
        spec,goals = s['hand'],incoming
    result = FastIK.stream(spec,1,31,apply=True,**(s[tag] if tag else {}))
    result['tip_error'] = max(math.dist(Pose.get_transform(s['tip'],frame=f)['position'],goals[f])
                              for f in goals)
    result.update(keys=s['keys']==Keyframe.list_keys(details=True),
                  protected=AnimationDiff.check(s['base'],frames=[0,32],position=.001,rotation=.001)['ok'])
    h.record('stream',result)
    return result

def drag(x,y,dx,dy,*,moves=40,interval=40,mode='preview',confirm=False):
    """Press a manually checked viewport handle on a disposable frame and release after N ticks."""
    from PySide6.QtCore import QPoint,Qt,QTimer
    import time
    from PySide6.QtTest import QTest
    from .. import _host, LiveIK, Timeline, Scene
    h.guard()
    s = h._state
    window = _host._window()
    if (confirm is not True or not window.isExposed() or mode not in ('preview','follow')
            or not 5<=moves<=90 or not 30<=interval<=100 or 'drag_timer' in s
            or Timeline.current_frame()!=0 or Scene.selection()[0]['id']!=s['tip']):
        raise ValueError('Check the visible hand manipulator and fixture first')
    point = QPoint(x,y)
    end = point+QPoint(dx,dy)
    if not all(window.geometry().translated(-window.position()).contains(p) for p in [point,end]):
        raise ValueError('Outside window')
    left = Qt.MouseButton.LeftButton
    none = Qt.KeyboardModifier.NoModifier
    timer = QTimer(window)
    def pos():
        return Pose.get_transform(s['tip'],frame=0)['position']
    state = s['drag'] = dict(initial=pos(),moves=0,positions=[],finished=False)
    held = False
    def step():
        nonlocal held, point
        try:
            h.guard()
            n = state['moves']
            if not window.isExposed() or not LiveIK.status()['active']:
                raise RuntimeError('Drag interrupted')
            if n==0:
                QTest.mouseMove(window,point,1)
                held = True
                QTest.mousePress(window,left,none,point,1)
            elif n<=moves:
                point = QPoint(x+round(dx*n/moves),y+round(dy*n/moves))
                QTest.mouseMove(window,point,1)
                state['positions'].append(pos())
            elif held:
                held = False
                state['held_writes'] = LiveIK.status()['writes']
                state['release_clock'] = time.perf_counter()
                QTest.mouseRelease(window,left,none,point,1)
                state['released'] = pos()
            elif n>=moves+6 and (mode=='preview' or LiveIK.status()['writes'] or n>=moves+100):
                state['finished'] = True
                state['before_stop'] = LiveIK.status()['state']
            state['moves'] += 1
            if 'release_clock' in state and LiveIK.status()['writes'] and 'observed_ms' not in state:
                state['observed_ms'] = (time.perf_counter()-state['release_clock'])*1000
        except Exception as exc:
            state['error'] = str(exc)
            state['finished'] = True
        finally:
            if state['finished']:
                timer.stop()
                if held:
                    QTest.mouseRelease(window,left,none,point,1)
                if LiveIK.status()['active']:
                    LiveIK.stop()
                timer.deleteLater()
                s.pop('drag_timer',None)
                r = LiveIK.status()
                state.update({k:r.get(k) for k in ['state','evaluations','writes','dragging_samples','max_ms']})
                if state.get('held_writes')==0 and r.get('writes')==1 and r.get('last_write_clock'):
                    state['release_to_write_ms'] = (r['last_write_clock']-state['release_clock'])*1000
                if r.get('error'):
                    state['ik_error'] = r['error']
                h.record('drag',state)
    timer.timeout.connect(step)
    LiveIK.start(s['hand'],0,0,mode=mode,apply=mode=='follow',timeout=90)
    s['drag_timer'] = timer
    timer.start(interval)
    step()
    return 'started'


def result():
    h.guard()
    s = h._state
    out = s['drag'].copy()
    positions = out.pop('positions')
    out.update(distinct=len(set(map(tuple,positions))),current=Pose.get_transform(s['tip'],frame=0)['position'],
               peak=max((math.dist(out['initial'],p) for p in positions),default=0))
    return out

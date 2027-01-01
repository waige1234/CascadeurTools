"""External CLI for repeatable, isolated live Cascadeur regression runs."""
import argparse
import ast
import json
from pathlib import Path
import time
import uuid
from . import Bridge

CASES = {
    'optics_routes': [('motion','menu_optics_begin menu_optics_fov_up menu_optics_wider menu_optics_fov_down menu_optics_default_fov menu_optics_verify')],
    'camera_routes': [('motion','menu_cameras')],
    'pane_routes': [('motion','menu_panes')],
    'iteration_routes': [('motion','menu_iterations')],
    'interpolate_routes': [('posing','animation_setup menu_interpolator')],
    'detail_routes': [('motion','menu_detail')],
    'video_routes': [('motion','menu_video')],
    'bind_routes': [('motion','menu_bind_pose')],
    'display_routes': [('motion','menu_display')],
    'unlock_routes': [('posing','menu_unlock')],
    'prefs_routes': [('motion','menu_preferences')],
    'limb_routes': [('posing','menu_limb')],
    'binding_routes': [('posing','menu_binding')],
    'tpose_routes': [('motion','menu_tpose')],
    'add_routes': [('motion','read_add')],
    'skin_routes': [('motion','read_add_selected')],
    'reduce_routes': [('motion','bake menu_full poll menu_reduced')],
    'extract_routes': [('motion','bake menu_extract poll menu_reduced')],
    'object_routes': [('posing','menu_more_objects')],
    'tab_routes': [('motion','menu_tabs menu_reopen menu_previous menu_next')],
    'take_routes': [('motion','read_animation')],
    'interval_routes': [('motion','read_frames')],
    'joint_routes': [('motion','read_objects')],
    'solve_routes': [('posing','menu_solve')],
    'foot_routes': [('posing','animation_setup menu_feet')],
    'arc_routes': [('motion','menu_arc menu_apply_arc')],
    'preview_routes': [('motion','menu_preview menu_preview_ready menu_preview_result')],
    'control_routes': [('motion','menu_controls')],
    'glb_routes': [('motion','read_glb')],
    'scene_routes': [('motion','read_scene')],
    'model_routes': [('motion','read_model')],
    'edit_routes': [('posing','animation_setup menu_editing')],
    'view_routes': [('motion','menu_navigation')],
    'tree_routes': [('motion','menu_hierarchy')],
    'file_routes': [('motion','menu_files')],
    'structure': [('posing','menu_axes menu_structure menu_links')],
    'menus': [('motion','menu_views menu_flags menu_tracks menu_keys')],
    'attract': [('motion','menu_tweens')],
    'shapes': [('motion','menu_bodies')],
    'audit': [('motion','inventory native groups layouts display toolbar options sections mirror reverse')],
    'objects': [('motion','constraints point_drivers create')],
    'jobs': [('motion','dispatch poll negative timeout')],
    'requests': [('motion','request_checks request_job poll request_verify')],
    'workspace': [('motion','save reopen perturb restore verify reset')],
    'stack': [('posing','stack_save reopen stack_change restore stack_check')],
    'pose': [('posing','pose verify_pose')],
    'controllers': [('posing','controllers')],
    'animation': [('posing','animation_setup editing')],
    'tween': [('motion','tweens')],
    'retarget': [('motion','capture'),('ue4','transfer verify_motion')],
    'physics': [('motion','controls prepare physics poll verify_physics')],
    'keys': [('motion','keys curves')],
    'unbaking': [('motion','bake unbake poll verify_bake')],
    'placement': [('motion','place_hand poll place_verify place_restored')],
    'history': [('motion','history_mark '+'history_open history_close '*6+'history_check')],
    'memory_soak': [('motion','history_mark '+'soak_collect soak_open soak_leave history_close '*60+'soak_check')],
    'file_soak': [('motion','file_baseline history_mark '+'file_samples '*12+'file_check')],
    'reuse_soak': [('motion','history_mark '+'reuse_samples '*12+'file_check')],
    'bezier_gaps': [('motion','bake fidelity_base bezier_'+str(n)+' fidelity_save fidelity_open fidelity_verify')
                    for n in (2,4,6)],
    'fidelity': [('motion','bake fidelity_base '+mode+' fidelity_save fidelity_open fidelity_verify')
                 for mode in ('preserve','editable','bezier_fk')],
    'rig': [('rig','rig')],
    'quick_twist': [('motion','quick_bind_prepare quick_twist quick_bind_run quick_bind_check '
                     'quick_bind_save fidelity_open quick_bind_reopened')],
    'quick_right': [('motion','quick_bind_prepare twist_right independent quick_bind_check '
                     'quick_bind_save fidelity_open quick_bind_reopened')],
    'quick_independent': [('motion','quick_bind_prepare independent quick_bind_check '
                           'quick_bind_save fidelity_open quick_bind_reopened')],
    'quick_bind': [('motion','quick_bind_prepare quick_bind_run quick_bind_check '
                    'quick_bind_save fidelity_open quick_bind_reopened')],
    'quick_left_hinge': [('motion','quick_bind_prepare twist_left quick_bind_run quick_bind_check '
                          'quick_bind_save fidelity_open quick_bind_reopened')],
    'quick_right_hinge': [('motion','quick_bind_prepare twist_right quick_bind_run quick_bind_check '
                           'quick_bind_save fidelity_open quick_bind_reopened')],
    'quick_elbows': [('motion','quick_bind_prepare elbow_'+side+' quick_bind_check '
                      'quick_bind_save fidelity_open quick_bind_reopened') for side in ('left','right')],
    'adaptive': [('motion','bake fidelity_base '+name+' fidelity_save fidelity_open fidelity_verify')
                 for name in ('adaptive','adaptive_one')],
}


class _HostLogError(RuntimeError):
    """A response arrived, but the host logged an error."""


def _call(token,stage,kind=None,clip=None):
    root = Bridge.library_root().as_posix()
    code = (f"(__import__('sys').path.insert(0,{root!r}) if {root!r} not in __import__('sys').path else None,"
            f"__import__('CascadeurTools.tests.live_suite',fromlist=['step']).step("
            f"{token!r},{stage!r},{kind!r},{clip!r}))[1]")
    reply = Bridge.run_script(code,timeout=150)
    errors = [m for m in reply.get('messages',[]) if 'error' in str(m.get('level','')).lower()]
    if errors:
        raise _HostLogError(str(errors)[:1000])
    return ast.literal_eval(reply['value'])


def _fixture(token,entry,kind,steps,clip,baseline,checkpoint):
    entry.update(kind=kind,steps=[],restored=False)
    uncertain = started = False
    try:
        entry['stage']='begin'
        checkpoint()
        folder = entry['artifact_dir'] = _call(token,'begin',kind,clip)
        started = True
        for stage in steps.split():
            entry['stage'] = stage
            checkpoint()
            start = time.monotonic()
            if stage=='menu_video':
                from . import Menu
                _call(token,'video_guard')
                result=Menu.perform('File.Export.Video...',folder=str(Path(folder)/'take'),
                                    first=30,last=33,width=480,height=320,fps=30)
                if result['frames']!=4 or result['restored_frame']!=30:
                    raise RuntimeError('Video frame count or restored frame mismatch')
            result = _call(token,stage)
            while stage in ('poll','menu_preview_ready','soak_leave') and result.get('status')=='pending':
                if time.monotonic()-start>150:
                    raise TimeoutError('Polling exceeded deadline')
                time.sleep(.2)
                result = _call(token,stage)
            entry['steps'].append(dict(stage=stage,seconds=round(time.monotonic()-start,3),result=result))
    except Exception as exc:
        entry['failure']=str(exc)[-1400:]
        started = started or isinstance(exc,_HostLogError)
        uncertain = isinstance(exc,Bridge.BridgeError) and 'Traceback' not in str(exc)
        raise
    finally:
        if started and not uncertain:
            _call(token,'park')
            done = _call(token,'finish')
            if not done['restored'] or _call(token,'preflight')!=baseline:
                raise RuntimeError('Tab verification failed')
            entry['restored'] = True
    return str(Path(folder)/'motion.json') if 'capture' in steps.split() else None


def menu_report(reports,baseline=None):
    """Join tested menu effects across suites, excluding failed cases and unclosed fixtures."""
    from . import Menu, _function
    import inspect
    from collections import Counter
    catalog={row['id'] for row in Menu._catalog()}
    if baseline is not None:
        original=json.loads(Path(baseline).read_text(encoding='utf8'))
        old={r['id'] for r in original if r['route']['op']=='Menu.dispatch'}
        if old!=set(Menu._ROUTES):
            raise ValueError('Menu coverage differs from baseline: '+str(old.symmetric_difference(Menu._ROUTES)))
    for name in catalog:
        route=Menu._route(name,False)
        if route['op']=='Menu.dispatch':
            raise ValueError('Unmapped ID: '+name)
        inspect.signature(_function(route['op'])).bind(**route.get('args',{}),
            **dict.fromkeys(route.get('required',[])))
    evidence={}
    for report in reports:
        if not isinstance(report,dict):
            report=json.loads(Path(report).read_text(encoding='utf8'))
        for case in report['results']:
            if case['status']!='passed':
                continue
            for fixture in case['fixtures']:
                if not fixture.get('restored'):
                    continue
                path=Path(fixture['artifact_dir'])/'report.json'
                events=json.loads(path.read_text(encoding='utf8'))['events']
                if not events or events[-1]['operation']!='finish' or not events[-1]['result']['restored']:
                    continue
                for n,event in enumerate(events):
                    if event['operation']=='route' and event['result'].get('passed') is True:
                        key=event['result']['id']
                        evidence.setdefault(key,[]).append(dict(case=case['case'],fixture=path.parent.name,event=n))
    rows=[]
    for key,spec in Menu._ROUTES.items():
        if key not in catalog or 'excluded' in spec and key in evidence:
            raise ValueError('Unexpected route or evidence: '+key)
        status=spec.get('excluded') or ('verified' if key in evidence else
               'interactive' if spec.get('interactive') else 'unverified')
        rows.append(dict(id=key,route=spec,status=status,evidence=evidence.get(key,[])))
    return dict(catalog=len(catalog),total=len(rows),counts=dict(Counter(r['status'] for r in rows)),items=rows)


def _coverage(report,folder):
    """Join successful, restored fixture traces to the audit. Dispatch is not a result check."""
    if any(step.get('stage','').startswith(('menu_','read_')) for case in report['results']
           for f in case['fixtures'] for step in f.get('steps',[])):
        result=menu_report([report])
        path=folder/'routes.json'
        with path.open('x',encoding='utf8') as stream:
            json.dump(result,stream,ensure_ascii=False,indent=2)
        report['routes']=dict(path=str(path),counts=result['counts'])
    stages={}
    menus=None
    for case in report['results']:
        if case['status']!='passed' or case['case'] not in ('audit','objects'):
            continue
        for fixture in case['fixtures']:
            if not fixture['restored']:
                continue
            path=Path(fixture['artifact_dir'])
            events=json.loads((path/'report.json').read_text(encoding='utf8'))['events']
            for event in events:
                if event['operation']=='actions_in_passing_stage':
                    record=event['result']
                    for name in record['dispatched']:
                        stages.setdefault(name,set()).add(record['stage'])
            if case['case']=='audit':
                menus=json.loads((path/'audit/menus.json').read_text(encoding='utf8'))['items']
    if menus is None:
        return
    for row in menus:
        row['dispatched_in']=sorted(stages.get(row['id'],set()))
    path=folder/'coverage.json'
    with path.open('x',encoding='utf8') as stream:
        json.dump(menus,stream,ensure_ascii=False,indent=2)
    report['coverage']=dict(path=str(path),ids=len(menus),dispatched=len(stages),
                            unindexed=sorted(set(stages)-{row['id'] for row in menus}))


def run(cases=None, repeat=1, fail_fast=False):
    """Run selected cases serially. Abort on uncertain cleanup or transport failure."""
    # Experimental Qt menu reclamation must be requested by name.
    cases = [k for k in CASES if k not in ('memory_soak','file_soak','reuse_soak')] if cases is None else cases
    if (not isinstance(cases,(list,tuple)) or not cases or any(k not in CASES for k in cases)
            or type(repeat)!=int or not 1<=repeat<=100 or type(fail_fast)!=bool):
        raise ValueError('Choose named cases, repeat 1..100, boolean fail_fast')
    token = uuid.uuid4().hex
    folder = Path(__file__).parent/'tests'/'artifacts'/('suite_'+str(time.time_ns()))
    folder.mkdir(parents=True)
    path = folder/'report.json'
    report = dict(status='running',report=str(path),token=token,requested=len(cases)*repeat,results=[])
    def checkpoint():
        temp = path.with_suffix('.tmp')
        temp.write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding='utf8')
        temp.replace(path)
    checkpoint()
    try:
        baseline = _call(token,'preflight')
        for name in list(cases)*repeat:
            case = dict(case=name,status='running',fixtures=[])
            report['results'].append(case)
            clip = None
            try:
                for kind,steps in CASES[name]:
                    if _call(token,'preflight')!=baseline:
                        raise RuntimeError('Active tab set changed')
                    entry = {}
                    case['fixtures'].append(entry)
                    clip = _fixture(token,entry,kind,steps,clip,baseline,checkpoint)
                case['status']='passed'
            except Exception as exc:
                case.update(status='failed',error=str(exc)[-1800:])
                if (fail_fast or not case['fixtures'] or not case['fixtures'][-1].get('restored')
                        or isinstance(exc,Bridge.BridgeError) and 'Traceback' not in str(exc)):
                    break
            checkpoint()
        _coverage(report,folder)
    except Exception as exc:
        report['error']=str(exc)[-1800:]
    finally:
        report['passed']=sum(r['status']=='passed' for r in report['results'])
        report['status']='passed' if 'error' not in report and report['passed']==report['requested'] else 'failed'
        checkpoint()
    return report


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('cases',nargs='*',help=', '.join(CASES))
    parser.add_argument('--repeat',type=int,default=1)
    parser.add_argument('--fail-fast',action='store_true')
    opts = parser.parse_args()
    result = run(opts.cases or None,opts.repeat,opts.fail_fast)
    print(result['report'], result['passed'],'/',result['requested'])
    for case in result['results']:
        print(case['case'], case['status'],case.get('error','')[-550:])
    if 'error' in result:
        print(result['error'])
    raise SystemExit(int(result['status']!='passed'))

"""Host side of Regression. Each call owns exactly one named fixture or checks its identity."""
from . import live_character as h, live_precision as precision, live_advanced as advanced
from . import live_audit as audit
from . import live_actions as actions
from . import live_physics as physics, live_animation as animation, live_retarget as retarget
from .. import Scene, Timeline, Jobs, AutoPhysics, _core, _host


def _idle():
    if not __debug__ or _host.dialog() or Timeline.playback()['playing'] or Jobs.active() or AutoPhysics.enabled():
        raise RuntimeError('Require assertions enabled, no dialog, playback, pending job or physics preview')


def _blank_host():
    _idle()
    if h._state is not None:
        raise RuntimeError('An existing fixture is still in use')
    tabs = Scene.list_scenes()
    if len(tabs)!=1 or tabs[0]['path'] or Scene.current()['object_count']:
        raise RuntimeError('Run regression only in a dedicated host with one empty unnamed tab')
    Scene._memory_idle()
    return tabs


def _job_start():
    j = Jobs.submit('Scene.run_action',[
        dict(op='Timeline.info',path=['frame'],equals=1),
        dict(op='Scene.info',path=['frame'],changed=True)],dict(action_id='Timeline.Next frame'))
    h._state['job_id'] = j['job_id']
    assert j['status']=='pending' and Jobs.active()['job_id']==j['job_id']
    try:
        Jobs.start('unbaking')
    except RuntimeError as exc:
        assert 'pending' in str(exc)
    else:
        raise AssertionError('Second job accepted')
    return h.record('dispatch',j)


def _poll():
    result = Jobs.status(h._state['job_id'])
    h.record('poll',result)
    if result['status'] not in ('pending','completed'):
        raise AssertionError(result)
    return result


def _negative():
    original = h._state['job_id']
    assert Jobs.status(original)['polls']==2
    checks = [dict(op='Timeline.info',path=['frame'],equals=9)]
    j = Jobs.submit('Timeline.set_frame',checks,dict(frame=2))
    assert Jobs.status(j['job_id'])['status']=='pending'
    assert Jobs.cancel(j['job_id'])['status']=='cancelled' and Timeline.current_frame()==2
    j = Jobs.submit('Timeline.set_frame',checks,dict(frame=-1))
    assert j['status']=='failed'
    j = Jobs.submit('Scene.info',checks,timeout=.01)
    h._state['timeout_id'] = j['job_id']
    return j


def _timeout():
    result = Jobs.status(h._state['timeout_id'])
    assert result['status']=='timeout'
    assert Jobs.status(h._state['job_id'])['status']=='completed' and Timeline.current_frame()==2
    receipts = Jobs.history(4)
    assert [j['status'] for j in receipts]==['timeout','failed','cancelled','completed']
    return h.record('receipts',receipts)


def _native(kind):
    result = Jobs.start(kind,'full' if kind=='unbaking' else 'keys')
    h._state['job_id'] = result['job_id']
    assert result['status']=='pending'
    return result


def _requests():
    """Check query projections and invalid plans on the actual motion copy."""
    import json
    from .. import Keyframe, Workflow, catalog, execute, validate
    _idle()
    if h._state['kind'] != 'motion' or Timeline.current_frame() != 0 or Workflow.active():
        raise RuntimeError('Expected a fresh motion fixture at frame zero')
    rows = []
    for bounds in ({}, dict(first=1, last=1), dict(first=32, last=123)):
        full = Keyframe.list_keys(**bounds)
        small = Keyframe.list_keys(summary=True, **bounds)
        assert len(full) == len(small) == Timeline.info()['layer_count']
        expected = {r['layer_id']: (r['name'], len(r['frames']), min(r['frames'], default=None),
                                    max(r['frames'], default=None)) for r in full}
        assert expected == {r['layer_id']: (r['name'], r['count'], r['first'], r['last']) for r in small}
        sizes = [len(json.dumps(data, ensure_ascii=False, separators=(',', ':')).encode())
                 for data in (full, small)]
        rows.append(dict(bounds=bounds, keys=sum(r['count'] for r in small), bytes=sizes))
    assert catalog('Keyframe', names_only=True) == [r['op'] for r in catalog('Keyframe')]
    old = Jobs.history(1)
    move = dict(op='Timeline.set_frame', args=dict(frame=7))
    bad = dict(op='Jobs.submit', args=dict(op='Timeline.set_frame', args=dict(frame=2),
               checks=[dict(op='Timeline.info', changed=False)]))
    solver = dict(op='Jobs.start', args=dict(kind='physics', timeout=0))
    plans = [dict(op='Scene.info', batch=[move]), dict(batch=[move], stop_on_error=None),
             dict(batch=[move], stop_on_eror=False), dict(batch=[]), dict(batch=[move, bad]),
             dict(batch=[move, solver]), '{"op":"Timeline.set_frame","args":{"frame":4,"frame":5}}',
             '{"op":"Timeline.set_frame","args":{"frame":1e999}}']
    for tail in (bad, solver):
        steps = [dict(move, id='move'), dict(tail, id='invalid')]
        plans.append(dict(op='Workflow.run', args=dict(steps=steps)))
    for plan in plans:
        for fn in (validate, execute):
            try:
                fn(plan)
            except (TypeError, ValueError):
                pass
            else:
                raise AssertionError('Invalid request accepted')
        assert Timeline.current_frame() == 0 and Jobs.history(1) == old and not Jobs.active()
    steps = [dict(op='Timeline.set_frame', args=dict(frame=-1)), move]
    for stop, count, target in ((True, 1, 0), (False, 2, 7)):
        report = execute(dict(batch=steps, stop_on_error=stop))
        assert not report['ok'] and report['completed'] == count and Timeline.current_frame() == target
    Timeline.set_frame(0)
    return h.record('requests', dict(ranges=rows, invalid=len(plans), frame=Timeline.current_frame()))


def _request_job():
    from .. import execute
    _idle()
    assert Timeline.current_frame() == 0
    result = execute(dict(op='Jobs.submit', args=dict(op='Timeline.set_frame', args=dict(frame=12),
                          checks=[dict(op='Timeline.info', path=['frame'], equals=12, tolerance=0),
                                  dict(op='Scene.info', path=['frame'], changed=True)], stable=2)))
    h._state['job_id'] = result['job_id']
    assert result['status'] == 'pending'
    return h.record('request_job', result)


def _request_verify():
    _idle()
    result = Jobs.status(h._state['job_id'])
    assert result['status'] == 'completed' and result['consecutive'] == 2
    assert result['observed'] == [12, 12] and Timeline.current_frame() == 12
    Timeline.set_frame(0)
    assert Timeline.current_frame() == 0
    return h.record('request_verify', result)


def _history_mark():
    from .. import Pose, Keyframe
    _idle()
    key = 'hand_MainPoint_l'
    initial = Pose.get_transform(key,frame=0)['position']
    marker = dict(reference=key,target=[initial[0]+.5,*initial[1:]],frame=0)
    s = h._state
    s.update(marker=marker,initial=initial,layout=Keyframe.list_keys(details=True),loads=0)
    log = Jobs._log()
    if log.is_file():
        s['history_log'] = log.stat().st_size
    assert Pose.place_point(**marker,apply=True)['matched']
    return h.record('history_mark',Scene.memory_guard())


def _soak_collect():
    """Collect only on the stable retained tab. Allow deferred Qt deletes before reloading."""
    _idle()
    s = h._state
    assert 'load_tab' not in s and len(Scene.list_scenes())==len(s['tabs'])+1
    collection = Scene.memory_guard(menus=True,compact=True,apply=True)
    assert collection['ready'] and collection['menus']
    return h.record('soak_collection',collection)


def _history_open(soak=False):
    from .. import Pose
    import shutil
    s = h._state
    Scene._memory_idle()
    assert Pose.check_position(**s['marker'])['matched']
    manager = _core.app().get_scene_manager()
    tabs = list(manager.scenes())
    assert len(tabs)==len(s['tabs'])+1 and all(t in tabs for t in s['tabs']+[s['test']])
    assert 'load_tab' not in s
    path = s['folder']/'repeat.casc'
    if not s['loads']:
        assert not path.exists()
        shutil.copy2(s['folder']/'fixture.casc',path)
    assert path.resolve().parent==s['folder'].resolve()
    if soak:
        # Consume the deferred compaction flag before creating a new tab.
        h.record('soak_pre_tab',Scene._before_load()['after'])
    Scene.new()
    tab = manager.current_scene()
    assert tab not in tabs and not tab.get_path_name() and not Scene.current()['object_count']
    s['load_tab'] = tab
    report = Scene.open_file(path)
    assert manager.current_scene()==tab and Timeline.info()['frame_count']==124
    if soak:
        # Preserve the historical measurement point for cross-run comparisons.
        s.setdefault('series',[]).append(report['memory']['after'])
        h.record('soak_loaded',Scene.memory_guard()['after'])
    return h.record('history_open',report['memory'])


def _soak_leave():
    s = h._state
    if Scene._loading or Scene._pending_imports:
        return dict(status='pending')
    _idle()
    tab = s['load_tab']
    assert tab==_core.app().current_scene() and tab not in s['tabs'] and tab!=s['test']
    assert h.Path(tab.get_path_name()).resolve()==(s['folder']/'repeat.casc').resolve()
    assert Timeline.info()['frame_count']==124 and Scene.current()['object_count']==Scene.current(s['test'])['object_count']
    Scene.activate(s['test'])
    h.guard()
    s['inactive_load'] = True
    return dict(status='ready')


def _history_close():
    from .. import Pose
    s = h._state
    Scene._memory_idle()
    tab = s['load_tab']
    if s.get('inactive_load'):
        h.guard()
    elif tab!=_core.app().current_scene():
        raise RuntimeError('Unexpected active tab')
    if (tab not in _core.app().get_scene_manager().scenes() or tab in s['tabs'] or tab==s['test'] or
            h.Path(tab.get_path_name()).resolve()!=(s['folder']/'repeat.casc').resolve()):
        raise RuntimeError('Unexpected repeated-load tab')
    if Scene.close(tab,discard=True)['status']!='closed':
        raise RuntimeError('Repeated-load tab did not close')
    s.pop('load_tab')
    if not s.pop('inactive_load',False):
        Scene.activate(s['test'])
    h.guard()
    assert Pose.check_position(**s['marker'])['matched']
    s['loads']+=1
    return h.record('history_close',Scene.memory_guard())


def _soak_summary(series):
    """Describe the same pre-load measurement on each cycle, including warmup."""
    import statistics
    if len(series)<20:
        raise ValueError('Need at least twenty loads')
    result = {}
    for field in ('resident_mib','private_mib'):
        y = [s[field] for s in series]
        result[field] = dict(first10=statistics.mean(y[:10]),last10=statistics.mean(y[-10:]),
                             low=min(y),high=max(y),
                             slope=statistics.linear_regression(range(len(y)),y).slope)
    return result


def _reuse_samples():
    from .. import Pose
    _idle()
    s = h._state
    tabs = Scene.list_scenes()
    assert len(tabs)==2 and Pose.check_position(**s['marker'])['matched']
    for _ in range(5):
        result = Scene.open_file(s['folder']/'fixture.casc',reuse_open=True)
        assert result['status']=='reused' and result['current']['object_count']>0
        h.guard()
        assert tabs==Scene.list_scenes() and Pose.check_position(**s['marker'])['matched']
        s.setdefault('series',[]).append(result['memory']['after'])
        s['loads']+=1
    return s['loads']


def _file_baseline():
    from .. import Sampling
    _idle()
    s = h._state
    s['gold'] = {space:Sampling.capture(space=space,channels=['position','rotation','scale'])
                 for space in ('local','global')}
    s['series'] = []
    return len(s['gold']['global']['tracks'])


def _file_samples():
    from .. import AnimationDiff, Pose, Sampling
    s = h._state
    _idle()
    tabs = Scene.list_scenes()
    assert len(tabs)==2 and Pose.check_position(**s['marker'])['matched']
    for _ in range(5):
        before = Scene.memory_guard()['after']
        space = ('global','local')[s['loads']%2]
        ref = s['gold'][space]
        sample = Sampling.capture_file(s['folder']/'fixture.casc',space=space,channels=ref['channels'])
        assert sample['source'].startswith('file:') and len(sample['tracks'])==58
        # Same known fixture, loaded without an application scene. Check
        # every object, parent, binding and frame before comparing values.
        report = AnimationDiff.compare(ref,dict(sample,source=ref['source']),
                                       position=.001,rotation=.001,scale=.0001,limit=1)
        assert report['ok'],report
        del sample
        s['series'].append(before)
        s['loads']+=1
        h.record('file_sample',dict(before=before,after=Scene.memory_guard()['after'],space=space,
                                    peaks={k:v['max'] for k,v in report['metrics'].items()}))
    assert tabs==Scene.list_scenes() and Pose.check_position(**s['marker'])['matched']
    return s['loads']


def _history_check(soak=False,files=False):
    from .. import Pose, Keyframe
    s = h._state
    Scene._memory_idle()
    assert s['loads']==(60 if soak or files else 6) and Pose.check_position(**s['marker'])['matched']
    if soak or files:
        assert len(s['series'])==s['loads']
        h.record('soak_summary',_soak_summary(s['series']))
        h.record('soak_tail',_soak_summary(s['series'][-30:]))
    if soak:
        h.record('soak_final',Scene.memory_guard(menus=True,compact=True,apply=True))
    # Lower the guard's trigger in this test only. Never change host preferences.
    report = Scene.memory_guard(limit_mib=2200,reserve_mib=1050,apply=True)
    Scene.undo()
    undo = Pose.check_position(**dict(s['marker'],target=s['initial']))
    assert undo['matched']
    Scene.redo()
    redo = Pose.check_position(**s['marker'])
    assert redo['matched'] and Jobs._same_keys(s['layout'],Keyframe.list_keys(details=True))
    if 'history_log' in s:
        with Jobs._log().open('rb') as stream:
            stream.seek(s['history_log'])
            assert b'History will be cleared in every scene!' not in stream.read()
    return h.record('history_check',dict(loads=s['loads'],undo=undo['distance'],
                    redo=redo['distance'],memory=report))


def _place_hand():
    from .. import Pose, Keyframe
    _idle()
    hand = 'hand_MainPoint_l'
    initial = Pose.get_transform(hand, frame=0)['position']
    target = [initial[0]+.5, *initial[1:]]
    args = dict(reference=hand, frame=0, target=target)
    h._state.update(initial=initial, target=args, hand_keys=Keyframe.list_keys(details=True))
    preview = Pose.place_point(**args)
    assert not preview['applied'] and preview['status']=='preview'
    job = Jobs.submit('Pose.place_point', [dict(op='Pose.check_position', args=args,
                      path=['matched'], equals=True)], dict(args,apply=True), stable=2, timeout=300)
    assert job['status']=='pending' and job['dispatch']['matched'], job
    h._state['job_id']=job['job_id']
    return h.record('place_hand', job)


def _place_verify():
    from .. import Pose
    _idle()
    assert Jobs.status(h._state['job_id'])['consecutive']==2
    args = h._state['target']
    unchanged = Pose.place_point(**args, apply=True)
    assert unchanged['status']=='unchanged' and not unchanged['applied']
    return h.record('place_undo',Scene.undo())


def _place_restored():
    from .. import Pose, Keyframe
    args = dict(h._state['target'],target=h._state['initial'])
    check = Pose.check_position(**args)
    assert check['matched'] and Jobs._same_keys(h._state['hand_keys'],Keyframe.list_keys(details=True))
    return h.record('place_restored', check)


def _skin_samples():
    import numpy as np
    ds = _core.domain_scene()
    bv = ds.behaviour_viewer()
    joints = {bv.get_behaviour_owner(b) for b in bv.get_behaviours('Joint')}
    calc = _core.csc().domain.calc_skinned_mesh
    result = {}
    for b in bv.get_behaviours('MeshObject'):
        links = set(bv.get_behaviour_objects_range(b,'linked_objects'))
        if not links or not links<=joints:
            continue
        obj = bv.get_behaviour_owner(b)
        result[str(obj)] = np.stack([np.array(calc(ds,obj,f).positions,dtype=float,copy=True)
                                    for f in range(124)])
    assert result and all(np.isfinite(v).all() for v in result.values())
    return result


def _fidelity_scalars():
    from .. import CurveOptimization, Timeline
    ds = _core.domain_scene()
    ids = Timeline._layer_ids(h._state['ids'],ds)
    _,samples = CurveOptimization._scalar_keys(ds,ids,list(range(124)),.001)
    return {str(key):values for key,values in samples.items()}


def _fidelity_base():
    from .. import CurveOptimization as curves, Timeline
    _idle()
    ds = _core.domain_scene()
    h._state['baseline']=curves._unbake_snapshot(ds, Timeline._layer_ids(h._state['ids'],ds))
    h._state['vertices']=_skin_samples()
    h._state['scalars']=_fidelity_scalars()
    return {k:len(v['tracks']) for k,v in h._state['baseline'].items()}


def _adaptive(passes=4):
    from .. import Unbaking, Keyframe
    s = h._state
    args = dict(layer_ids=s['ids'],first=0,last=123,mode='editable',bezier_fk=True,
                position=.025,rotation=.05,scalar=.0006,repair_passes=passes)
    plan = Unbaking.reduce(**args)
    assert not plan['applied'] and not plan['repairs']
    r = h.record('adaptive',Unbaking.reduce(**args,apply=True))
    assert r['ok'] and r['layout_matched'] and r['repairs']
    assert r['repairs'][0]['peaks']['joints']['rotation']>args['rotation']
    assert r['removed_sections']==plan['planned_sections']-sum(t['restored'] for t in r['repairs'])
    assert r['removed_sections']>=125 and r['scalar_max']<=args['scalar']
    assert len(r['repairs'])==1 and r['repairs'][0]['restored']==5
    s.update(plan=r,gap=None,reduced_layout=Keyframe.list_keys(details=True))
    return r['removed_sections']


def _reduce(mode,bezier_fk=False,max_gap=None):
    from .. import Unbaking, Keyframe
    params = dict(layer_ids=h._state['ids'], first=0, last=123, mode=mode,bezier_fk=bezier_fk)
    params['max_gap'] = h._state['gap'] = max_gap
    plan = Unbaking.reduce(**params)
    assert plan['status']=='preview' and not plan['applied']
    h._state['plan']=plan
    result = Unbaking.reduce(**params,apply=True)
    h.record('bezier_fk' if bezier_fk else mode, result)
    assert result['ok'] and result['remove']==plan['remove'] and result['removed_sections']>0
    if mode=='editable':
        assert result['layer_plans']==plan['layer_plans']
        assert result['removed_sections']==plan['planned_sections']
        assert result['removed_sections']>={2:150,4:185,6:210}.get(max_gap,180)
        if bezier_fk:
            assert result['bezier_sections']>0 and result['interpolation']=='MIXED'
            if max_gap is None:
                assert result['removed_sections']>=214
                assert sum(f<=84 for p in plan['layer_plans'].values() for f in p['remove'])>=45
            if max_gap:
                assert all(b-a<=max_gap for p in plan['layer_plans'].values()
                           for a,b in zip(p['keep'],p['keep'][1:]))
            assert result['observed']['joints']['metrics']['rotation']['max']<(.1 if max_gap in (2,4) else .07)
    h._state['reduced_layout']=Keyframe.list_keys(details=True)
    return result['removed_sections']


def _fidelity_save():
    _idle()
    result=Scene.save_as((h._state['folder']/'saved.casc').as_posix())
    assert result['status']=='saved'
    return h.record('fidelity_save',result)


def _fidelity_verify():
    from .. import CurveOptimization as curves, Sampling
    _idle()
    s=h._state
    assert h.Path(s['test'].get_path_name()).resolve()==(s['folder']/'saved.casc').resolve()
    # Saving and reopening a known fixture changes the path and possibly tab
    # index. Rebind only this hint, retaining all object, parent and channel IDs.
    baseline={k:dict(v,source=Sampling._source(_core.domain_scene()))
              for k,v in s['baseline'].items()}
    expected={r['layer_id']:r for r in s['reduced_layout']}
    limits={k:s['plan']['limits'][k] for k in ('position','rotation','scale')}
    result=curves._verify(baseline,expected,limits,0,123,s['plan']['protected'],s['plan']['guard_limits'])
    h.record('reopened_fidelity',result)
    assert result['ok'],result
    import numpy as np
    after = _skin_samples()
    assert after.keys()==s['vertices'].keys()
    assert all(v.shape==s['vertices'][k].shape for k,v in after.items())
    peak = max(float(np.linalg.norm(v-s['vertices'][k],axis=2).max()) for k,v in after.items())
    scalars = _fidelity_scalars()
    assert scalars.keys()==s['scalars'].keys()
    error = 0.
    for key,curve in scalars.items():
        for x,y in zip(curve,s['scalars'][key]):
            assert type(x)==type(y) and (type(x)==float or x==y)
            error = max(error,abs(x-y))
    h.record('reopened_skin',dict(samples=sum(v.shape[0]*v.shape[1] for v in after.values()),
             vertices_max=peak,scalar_max=error,scalar_channels=len(scalars)))
    assert error<=s['plan']['limits']['scalar']
    assert peak<=(.001 if s['plan']['mode']=='preserve' else .1)
    if s['plan'].get('bezier_sections'):
        short = s['gap'] in (2,4)
        assert peak<(.055 if short else .041)
        assert result['observed']['joints']['metrics']['rotation']['max']<(.1 if short else .067)
    return h.compare('reopened_points')


def _unbaked():
    result = h.compare('unbaking')
    assert result['keys'][0]>result['keys'][1]>0
    return result


def _workspace(stage):
    from . import live_workspace
    return getattr(live_workspace,stage)()


def _stage(key):
    operations = {
        **{'menu_'+k:getattr(actions,k) for k in
           ('views flags tracks keys tweens bodies structure links axes editing navigation hierarchy files controls '
            'feet solve arc apply_arc preview preview_ready preview_result reduced more_objects tabs limb binding '
            'tpose bind_pose display unlock preferences previous detail interpolator iterations cameras panes').split()},
        'menu_reopen':h.reopen_saved,
        'video_guard':actions.video_guard,
        'menu_video':actions.video_result,
        **{'menu_optics_'+m:(lambda m=m:actions.optics(m))
           for m in ('begin','fov_up','wider','fov_down','default_fov','verify')},
        'read_add':lambda:actions.add_mesh(False),
        'read_add_selected':lambda:actions.add_mesh(True),
        'menu_full':lambda:actions.unbake('full'),
        'menu_extract':lambda:actions.unbake('keys'),
        'read_animation':lambda:actions.import_motion('all'),
        'read_frames':lambda:actions.import_motion('selected_frames'),
        'read_objects':lambda:actions.import_motion('selected_objects'),
        'read_glb':lambda:actions.imports('glb'),
        'read_scene':lambda:actions.imports('Scene'),
        'read_model':lambda:actions.imports('Model'),
        **{k:getattr(audit,k) for k in 'inventory native groups layouts display toolbar options sections mirror reverse constraints create point_drivers'.split()},
        'dispatch':_job_start, 'poll':_poll, 'negative':_negative, 'timeout':_timeout,
        'request_checks':_requests, 'request_job':_request_job, 'request_verify':_request_verify,
        'place_hand':_place_hand,'place_verify':_place_verify,'place_restored':_place_restored,
        'history_mark':_history_mark,'history_open':_history_open,'history_close':_history_close,
        'history_check':_history_check,
        'file_baseline':_file_baseline,'file_samples':_file_samples,'reuse_samples':_reuse_samples,
        'file_check':lambda:_history_check(files=True),'adaptive':_adaptive,
        'adaptive_one':lambda:_adaptive(1),
        'soak_collect':_soak_collect,'soak_open':lambda:_history_open(True),'soak_check':lambda:_history_check(True),
        'fidelity_base':_fidelity_base,'preserve':lambda:_reduce('preserve'),'editable':lambda:_reduce('editable'),
        'bezier_fk':lambda:_reduce('editable',True),
        **{'bezier_'+str(n):lambda n=n:_reduce('editable',True,n) for n in (2,4,6)},
        'fidelity_save':_fidelity_save,'fidelity_open':h.reopen_saved,'fidelity_verify':_fidelity_verify,
        'controllers':precision.controls,'pose':precision.full_pose,'verify_pose':precision.verify,
        'animation_setup':animation.setup,'editing':animation.editing,'tweens':animation.tweens,
        'keys':advanced.keys,'curves':advanced.curves,'controls':physics.controls,
        'capture':retarget.source,'transfer':lambda:retarget.run(h._state['clip']),'verify_motion':retarget.check,
        'prepare':lambda:physics.prepare_job('physics',25,42),'physics':lambda:_native('physics'),
        'verify_physics':lambda:physics.check_job(25,42),
        'bake':lambda:h.prepare_motion(True),'unbake':lambda:_native('unbaking'),'verify_bake':_unbaked,
        'save':lambda:_workspace('save'),'reopen':lambda:h.reopen_saved('workspace.casc'),
        'perturb':lambda:_workspace('perturb'),'restore':lambda:_workspace('restore'),
        'verify':h.verify_workspace,'reset':lambda:_workspace('reset'),
        'stack_save':lambda:_workspace('stack_save'),'stack_change':lambda:_workspace('stack_change'),
        'stack_check':lambda:_workspace('stack_check'),
        'quick_bind_prepare':h.quick_bind_prepare,'quick_twist':h.quick_twist,'quick_bind_run':h.quick_bind_run,
        'twist_left':lambda:h.quick_twist('left'),'twist_right':lambda:h.quick_twist('right'),
        'independent':lambda:h.quick_bind_run(True),
        'elbow_left':lambda:h.quick_bind_run(elbow='left'),'elbow_right':lambda:h.quick_bind_run(elbow='right'),
        'quick_bind_check':h.quick_bind_check,'quick_bind_save':h.quick_bind_save,
        'quick_bind_reopened':lambda:h.quick_bind_check(True),'rig':lambda:h.build()['matched']}
    operation=operations[key]
    if operation.__module__==audit.__name__:
        value=audit.trace(operation)
    else:
        value=operation()
    if key in ('poll','menu_preview_ready'):
        return value
    return {'step':key,'summary':str(value)[:360]}


def step(token,stage,kind=None,clip=None):
    """Only execute named phases in a test tab owned by this run."""
    if stage=='preflight':
        tabs = _blank_host()
        Scene._before_load()
        return tabs
    if stage=='begin':
        step(token,'preflight')
        if clip is not None:
            root = (h.Path(__file__).parent/'artifacts').resolve()
            path = h.Path(clip).resolve()
            if path.parent.parent!=root or path.name!='motion.json' or not path.is_file():
                raise ValueError('Invalid test clip')
        result = h.begin(kind)
        h._state.update(owner=token,clip=clip)
        return result['artifact_dir']
    if h._state is None or h._state.get('owner')!=token:
        raise RuntimeError('Fixture owner mismatch')
    if stage=='finish':
        if _core.app().current_scene()!=h._state['original']:
            raise RuntimeError('Park test first')
        return h.finish()
    if stage=='menu_next':
        _idle()
        return actions.following()
    if stage=='park' and h._state.get('import_tab')==_core.app().current_scene():
        _idle()
        h.import_guard()
        Scene.activate(h._state['test'])
    if stage=='park' and 'load_tab' in h._state:
        _history_close()
    if stage=='park' and 'test' not in h._state:
        _idle()
        blank = h._state.get('blank')
        if (blank is None or _core.app().current_scene()!=blank or blank in h._state['tabs']
                or blank.get_path_name() or Scene.current(blank)['object_count']):
            raise RuntimeError('Unexpected tab after interrupted reopen')
        Scene.activate(h._state['original'])
        return True
    if stage=='soak_leave':
        return _soak_leave()
    if stage=='history_close':
        return _stage(stage)
    if stage in ('quick_twist','twist_left','twist_right','independent','elbow_left','elbow_right',
                 'quick_bind_run','quick_bind_check','quick_bind_save'):
        h.import_guard()
    else:
        h.guard()
    if _host.dialog():
        raise RuntimeError('Native dialog present')
    if stage=='park':
        _idle()
        if 'reset_state' in h._state:
            _workspace('reset')
        precision.park()
        return True
    try:
        return _stage(stage)
    except Exception as exc:
        h.record('failed',dict(step=stage,error=str(exc)[:1500]))
        raise

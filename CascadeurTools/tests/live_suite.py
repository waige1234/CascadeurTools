"""Host side of Regression. Each call owns exactly one named fixture or checks its identity."""
from . import live_character as h, live_precision as precision, live_advanced as advanced
from . import live_audit as audit
from . import live_actions as actions
from . import live_physics as physics, live_animation as animation, live_retarget as retarget
from .. import Scene, Timeline, Jobs, AutoPhysics, _core, _host


def _idle():
    if not __debug__ or _host.dialog() or Timeline.playback()['playing'] or Jobs.active() or AutoPhysics.enabled():
        raise RuntimeError('Require assertions enabled, no dialog, playback, pending job or physics preview')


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
        'rig':lambda:h.build()['matched']}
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
        _idle()
        if h._state is not None:
            raise RuntimeError('An existing fixture is still in use')
        return Scene.list_scenes()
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

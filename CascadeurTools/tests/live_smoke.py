"""Opt-in integration suite: ONLY creates/edits/removes its own temporary tab.

Run inside Cascadeur: from CascadeurTools.tests.live_smoke import run; run()
Exports are retained under tests/artifacts/<unique run>/ for inspection.
"""
import json
import time
import traceback
from pathlib import Path


def run():
    import CascadeurTools as ct
    from CascadeurTools import _core
    manager = _core.app().get_scene_manager()
    original = manager.current_scene()
    original_tabs = list(manager.scenes())
    report = {'checks': [], 'failures': [], 'user_scene_restored': False}
    folder = Path(__file__).parent / 'artifacts' / str(time.time_ns())
    folder.mkdir(parents=True)
    test_scene = None
    def check(name, function, verify=None):
        try:
            result = function()
            if verify:
                assert verify(result), repr(result)
            report['checks'].append({'name': name, 'ok': True, 'result': _core.jsonable(result)})
            return result
        except Exception:
            report['failures'].append({'name': name, 'traceback': traceback.format_exc()})
            return None
    try:
        test_scene = manager.create_application_scene()
        manager.set_current_scene(test_scene)
        check('new_scene', ct.Scene.current, lambda r: r['object_count'] == 0)
        joint = check('create_joint', lambda: ct.Skeleton.create_joint('CT_root', [1,2,3]))
        if joint:
            check('joint_position', lambda: ct.Pose.get_transform('CT_root'),
                  lambda r: all(abs(a-b)<1e-4 for a,b in zip(r['position'], [1,2,3])))
            check('create_child', lambda: ct.Skeleton.create_joint('CT_child', [1,12,3], 'CT_root'))
            check('select', lambda: ct.Scene.select(['CT_root','CT_child']), lambda r: len(r)==2)
            check('controller_properties', lambda: ct.Controller.properties('CT_root', 'Basic'))
            check('controller_visibility', lambda: ct.Controller.set_visible('CT_root', False))
            check('controller_selectable', lambda: ct.Controller.set_selectable('CT_root', True))
            check('extend', lambda: ct.Timeline.extend(20), lambda r: r['frame_count'] == 21)
            check('insert_keys', lambda: ct.Keyframe.insert([0,10,20]))
            check('pose_write', lambda: ct.Pose.set_transform('CT_root', position=[11,2,3], frame=10))
            check('pose_read', lambda: ct.Pose.get_transform('CT_root', frame=10),
                  lambda r: abs(r['position'][0]-11)<1e-4)
            check('copy_frames', lambda: ct.Animation.copy_frames(10,10,15))
            check('copied_pose', lambda: ct.Pose.get_transform('CT_root', frame=15),
                  lambda r: abs(r['position'][0]-11)<1e-4)
            check('pose_snapshot', lambda: ct.Pose.save(str(folder/'pose.json'), ['CT_root','CT_child'], frame=10))
            check('pose_load', lambda: ct.Pose.load(str(folder/'pose.json'), frame=0))
            check('set_range', lambda: ct.Timeline.set_range(0,20))
            check('set_frame', lambda: ct.Timeline.set_frame(10))
            check('bake', lambda: ct.Keyframe.bake(0,20,5))
            check('remove_key', lambda: ct.Keyframe.remove([5]))
            check('reparent', lambda: ct.Skeleton.reparent(['CT_child'], None))
            check('rename', lambda: ct.Skeleton.rename('CT_child', 'CT_child2'))
            check('export_fbx', lambda: ct.FBX.export_scene(str(folder/'scene.fbx')), lambda r: r['status'] == 'exported')
            check('save_scene', lambda: ct.Scene.save_as(str(folder/'scene.casc')), lambda r: r['status'] == 'saved')
            check('delete_joint', lambda: ct.Skeleton.delete(['CT_child2']))
        check('layer_create', lambda: ct.Timeline.create_layer('CT_test_layer'))
        check('key_read', lambda: ct.Keyframe.list_keys(details=True))
    finally:
        if test_scene is not None and test_scene in manager.scenes():
            manager.remove_application_scene(test_scene)
        if original is not None and original in manager.scenes():
            manager.set_current_scene(original)
        report['user_scene_restored'] = manager.current_scene() == original and list(manager.scenes()) == original_tabs
        report['ok'] = not report['failures'] and report['user_scene_restored']
        report['artifact_dir'] = str(folder)
        (folder/'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    return report


def roundtrip(scene_path, fbx_path):
    """Import test-owned exported files into new tabs; restore original scene."""
    import CascadeurTools as ct
    from CascadeurTools import _core
    manager = _core.app().get_scene_manager()
    original, originals = manager.current_scene(), list(manager.scenes())
    created = []
    report = {}
    try:
        report['open_scene'] = ct.Scene.open_file(scene_path)
        created.extend(v for v in manager.scenes() if v not in originals)
        report['loaded_objects'] = ct.Scene.objects()
        report['loaded_pose'] = ct.Pose.get_transform('CT_root', frame=10)
        target = manager.create_application_scene()
        created.append(target)
        manager.set_current_scene(target)
        report['import_fbx'] = ct.FBX.import_scene(fbx_path)
        report['imported_joints'] = ct.Skeleton.joints()
        report['ok'] = report['loaded_objects']['total'] == 2 and report['imported_joints']['total'] == 2
    finally:
        for view in reversed(created):
            if view in manager.scenes():
                manager.remove_application_scene(view)
        if original in manager.scenes():
            manager.set_current_scene(original)
        report['user_scene_restored'] = manager.current_scene() == original and list(manager.scenes()) == originals
        (Path(scene_path).parent/'roundtrip.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    return report


_pending_io = None


def begin_io():
    """Start asynchronous save, keeping disposable tab alive until finish_io."""
    global _pending_io
    import CascadeurTools as ct
    from CascadeurTools import _core
    if _pending_io is not None:
        raise RuntimeError('An IO test is already pending')
    manager = _core.app().get_scene_manager()
    original = manager.current_scene()
    test = manager.create_application_scene()
    manager.set_current_scene(test)
    folder = Path(__file__).parent / 'artifacts' / ('io_' + str(time.time_ns()))
    folder.mkdir(parents=True)
    _pending_io = {'original': original, 'test': test, 'folder': folder}
    ct.Skeleton.create_joint('CT_io_joint', [5,6,7])
    return ct.Scene.save_as(str(folder/'saved.casc'))


def finish_io():
    """Observe saved output and close only the test-owned tab."""
    global _pending_io
    import CascadeurTools as ct
    from CascadeurTools import _core
    if _pending_io is None:
        raise RuntimeError('Call begin_io first')
    pending = _pending_io
    manager = _core.app().get_scene_manager()
    path = pending['folder']/'saved.casc'
    report = {'saved_exists': path.is_file(), 'saved_bytes': path.stat().st_size if path.is_file() else 0}
    try:
        report['scene_path'] = pending['test'].get_path_name()
        report['ok'] = report['saved_bytes'] > 0
    finally:
        if pending['test'] in manager.scenes():
            manager.remove_application_scene(pending['test'])
        if pending['original'] in manager.scenes():
            manager.set_current_scene(pending['original'])
        report['user_scene_restored'] = manager.current_scene() == pending['original']
        _pending_io = None
        (pending['folder']/'report.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    return report

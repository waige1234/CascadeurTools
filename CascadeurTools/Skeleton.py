"""Skeleton discovery and topology edits, using Cascadeur's own node factories.

References accept a native ObjectId, its UUID string, or a unique exact name.
Sources: csc/model.pyi, add_function/topology_add.py, pycsc/common/hierarchy.py.
"""
from . import _core


def resolve(reference, scene=None):
    """Resolve an object; duplicate names are errors, never arbitrary matches."""
    from .Scene import resolve_object
    return resolve_object(reference, scene=scene)


def resolve_many(references, scene=None):
    """Resolve a sequence; None means selected model objects, not tool handles."""
    ds = _core.domain_scene(scene)
    if references is None:
        refs = ds.selector().selected().ids
        return [r for r in refs if isinstance(r, _core.csc().model.ObjectId)]
    if isinstance(references, str) or isinstance(references, _core.csc().model.ObjectId):
        references = [references]
    return list(dict.fromkeys(resolve(r, ds) for r in references))


def _record(obj, ds):
    mv, bv = ds.model_viewer(), ds.behaviour_viewer()
    basic = bv.get_behaviour_by_name(obj, 'Basic')
    parent = None if basic.is_null() else bv.get_behaviour_object(basic, 'parent')
    return {'id': str(obj), 'name': mv.get_object_name(obj),
            'type': mv.get_object_type_name(obj),
            'parent': None if parent is None or parent.is_null() else str(parent),
            'behaviours': [bv.get_behaviour_name(b) for b in bv.get_behaviours(obj)]}


def objects(behaviour=None, name_contains=None, limit=100, offset=0, scene=None):
    """Page through model objects, optionally filtered by behaviour and name."""
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        raise ValueError('limit must be a positive integer')
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
        raise ValueError('offset must be a nonnegative integer')
    ds = _core.domain_scene(scene)
    mv, bv = ds.model_viewer(), ds.behaviour_viewer()
    ids = mv.get_objects() if behaviour is None else list(dict.fromkeys(
        bv.get_behaviour_owner(b) for b in bv.get_behaviours(behaviour)))
    if name_contains is not None:
        ids = [i for i in ids if name_contains.casefold() in mv.get_object_name(i).casefold()]
    return {'total': len(ids), 'offset': offset,
            'items': [_record(i, ds) for i in ids[offset:offset + limit]]}


def joints(name_contains=None, limit=100, offset=0, scene=None):
    """List joints by Joint behaviour, including imported joints of other types."""
    return objects('Joint', name_contains, limit, offset, scene)


def bone_ids():
    """Read the actual Sf3Joint index and import/export flags by owner UUID."""
    from . import Pose
    ds=_core.domain_scene()
    bv=ds.behaviour_viewer()
    rows={}
    for rec in bv.get_behaviours('Sf3Joint'):
        owner=str(bv.get_behaviour_owner(rec))
        if owner in rows:
            raise ValueError('Duplicate Sf3Joint on '+owner)
        rows[owner]={k:Pose._read_value(ds,bv.get_behaviour_data(rec,k),0)
                     for k in ('index','imported','exported')}
    return rows


def _bone_rows(rows):
    if not isinstance(rows,list) or not rows:
        raise ValueError('Expected a nonempty JSON list of bone mappings')
    result={}
    used=set()
    for row in rows:
        if not isinstance(row,dict) or set(row)!={'joint','index','imported','exported'}:
            raise ValueError('Each row needs joint, index, imported and exported')
        key,index=row['joint'],row['index']
        if (not isinstance(key,str) or not key.strip() or key in result
                or type(index)!=int or not 0<=index<2**31 or index in used
                or any(type(row[k])!=bool for k in ('imported','exported'))):
            raise ValueError('Expected unique joints and integer indices, with boolean flags')
        result[key]={k:row[k] for k in ('index','imported','exported')}
        used.add(index)
    return result


def import_bone_ids(path,*,confirm=False):
    """Load a CascadeurTools JSON list into unassigned Sf3Joint slots. Never replace existing IDs."""
    import json
    from pathlib import Path
    from . import Actions,Timeline
    if confirm is not True or not isinstance(path,(str,Path)) or Path(path).suffix.lower()!='.json':
        raise ValueError('Use a JSON mapping file and confirm=True')
    data=_bone_rows(json.loads(Path(path).read_text(encoding='utf-8-sig')))
    Actions._ready()
    ds=_core.domain_scene()
    bv=ds.behaviour_viewer()
    lv=ds.layers_viewer()
    before=bone_ids()
    occupied={item['index'] for item in before.values()}
    targets={}
    for ref,row in data.items():
        obj=resolve(ref,ds)
        if bv.get_behaviour_by_name(obj,'Joint').is_null():
            raise ValueError('Expected a Joint: '+ref)
        if obj in targets or str(obj) in before or row['index'] in occupied:
            raise ValueError('Duplicate joint or existing bone ID: '+ref)
        targets[obj]=row
    Timeline._layer_ids([lv.layer_id_by_obj_id(obj) for obj in targets],ds,writable=True)
    def write(model,update,domain):
        be=model.behaviour_editor()
        for obj,row in targets.items():
            root=update.get_object_by_id(obj).root_group()
            rec=be.add_behaviour(obj,'Sf3Joint')
            for field,value in row.items():
                attr=root.create_regular_data(field.capitalize(),value,_core.csc().model.DataMode.Static)
                if be.set_behaviour_data(rec,field,attr.data_id()) is False:
                    raise RuntimeError('Sf3Joint field rejected: '+field)
    _core.edit('Import Sf3Joint mapping',write,ds,update=False)
    added={str(k):v for k,v in targets.items()}
    actual=bone_ids()
    if actual!={**before,**added} or any(type(actual[key][k])!=type(v)
            for key,row in added.items() for k,v in row.items()):
        raise _core.CascadeurError('Bone ID or flag readback mismatch')
    return dict(status='verified',added=added,format='CascadeurTools JSON',native_menu=False)


def info(reference, scene=None):
    """Return identity, parent, direct children and behaviour names."""
    ds = _core.domain_scene(scene)
    obj = resolve(reference, ds)
    record = _record(obj, ds)
    record['children'] = [r['id'] for r in hierarchy(scene=ds)['objects'] if r['parent'] == str(obj)]
    return record


def hierarchy(root=None, scene=None):
    """Return flat parent links (all objects or one inclusive subtree)."""
    ds = _core.domain_scene(scene)
    records = [_record(i, ds) for i in ds.model_viewer().get_objects()]
    if root is not None:
        included = {str(resolve(root, ds))}
        while True:
            expanded = included | {r['id'] for r in records if r['parent'] in included}
            if included == expanded:
                break
            included = expanded
        records = [r for r in records if r['id'] in included]
    return {'objects': records, 'count': len(records)}


def rename(reference, name, scene=None):
    """Rename one object in an undoable edit."""
    if not isinstance(name, str) or not name.strip():
        raise ValueError('name must be nonempty')
    ds = _core.domain_scene(scene)
    obj = resolve(reference, ds)
    _core.edit('Rename object', lambda model, update, su: model.set_object_name(obj, name), ds)
    return info(obj, ds)


def reparent(children, parent=None, scene=None):
    """Reparent using the bundled hierarchy implementation and scale compensation.

    parent=None detaches to world. Reject self-parenting and ancestry cycles.
    Cascadeur handles significant animation frames; inspect animated constraints.
    """
    import pycsc
    from pycsc.common import hierarchy as native_hierarchy
    ds = _core.domain_scene(scene)
    child_ids = resolve_many(children, ds)
    if not child_ids:
        raise ValueError('No children supplied or selected')
    parent_id = _core.csc().model.ObjectId.null() if parent is None else resolve(parent, ds)
    parents = {r['id']: r['parent'] for r in hierarchy(scene=ds)['objects']}
    child_strs = {str(i) for i in child_ids}
    cursor, visited = None if parent is None else str(parent_id), set()
    while cursor:
        if cursor in child_strs:
            raise ValueError('Parenting would create a hierarchy cycle')
        if cursor in visited:
            raise ValueError('Existing hierarchy contains a cycle')
        visited.add(cursor)
        cursor = parents.get(cursor)

    def modify(model, update, su):
        wrapped = pycsc.wrap(ds)
        wrapped.set_modifiers(model, update, su)
        try:
            native_hierarchy.set_parents(wrapped, [(child_ids, parent_id)])
        finally:
            wrapped.clear_modifiers()
    _core.edit('Reparent objects', modify, ds)
    return {'children': [str(i) for i in child_ids], 'parent': None if parent is None else str(parent_id)}


def create_joint(name, position=(0, 0, 0), parent=None, scene=None):
    """Create a real joint with Transform/Joint/FBX behaviours at world position."""
    import pycsc
    from add_function.topology_add import add_joint
    from pycsc.common import hierarchy as native_hierarchy
    from .Pose import _vector
    if not isinstance(name, str) or not name.strip():
        raise ValueError('name must be nonempty')
    pos = _vector(position)
    ds = _core.domain_scene(scene)
    parent_id = None if parent is None else resolve(parent, ds)

    def modify(model, update, su, session):
        wrapped = pycsc.wrap(ds)
        wrapped.set_modifiers(model, update, su, session)
        try:
            obj = add_joint(wrapped, name).object_id()
            bv = ds.behaviour_viewer()
            bh = bv.get_behaviour_by_name(obj, 'Transform')
            data = bv.get_behaviour_data(bh, 'global_position')
            model.data_editor().set_data_value(data, pos)
            su.generate_update()
            su.run_update({data}, ds.get_current_frame())
            if parent_id is not None:
                native_hierarchy.set_parents(wrapped, [([obj], parent_id)])
            return obj
        finally:
            wrapped.clear_modifiers()
    obj = _core.edit('Create joint', modify, ds, session=True)
    return info(obj, ds)


def delete(references, include_descendants=False, scene=None):
    """Delete explicitly resolved objects. Existing child links must be handled first.

    Use include_descendants=True for a whole subtree. This low-level deletion is
    not a character/rig removal workflow; use Rigging APIs for regenerating rigs.
    """
    ds = _core.domain_scene(scene)
    ids = set(resolve_many(references, ds))
    if not ids:
        raise ValueError('No objects to delete')
    all_records = hierarchy(scene=ds)['objects']
    selected = {str(i) for i in ids}
    if include_descendants:
        while True:
            expanded = selected | {r['id'] for r in all_records if r['parent'] in selected}
            if expanded == selected:
                break
            selected = expanded
        ids = {resolve(i, ds) for i in selected}
    elif any(r['parent'] in selected and r['id'] not in selected for r in all_records):
        raise ValueError('Objects have surviving children; reparent them or include descendants')

    def modify(model, update, su):
        model.delete_objects(ids)
        su.generate_update()
        su.run_update(set(), ds.get_current_frame())
    _core.edit('Delete objects', modify, ds)
    return {'deleted': sorted(selected)}

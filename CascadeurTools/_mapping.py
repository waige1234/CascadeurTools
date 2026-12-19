"""Conservative biped mapping. Reject unresolved slots instead of guessing by order."""
import json
import re
from . import _core, Skeleton

_ALIASES = {
    'pelvis': ["hip","hips"],
    'stomach': ["abdomen","waist","spine"],
    'chest': ["thorax","ribcage","upperchest"],
    'neck': ["neck"],
    'head': ["skull"],
    'clavicle': ["collarbone","shoulder"],
    'arm': ["upperarm"],
    'forearm': ["lowerarm"],
    'hand': ["wrist","palm"],
    'thigh': ["upleg","upperleg"],
    'calf': ["leg","shin","lowerleg"],
    'foot': ["ankle"],
    'toe': ["toebase","toes"],
}
_NAMES = {alias: key for key, aliases in _ALIASES.items() for alias in [key, *aliases]}


def _slot(name):
    name = name.rsplit(':',1)[-1].lower()
    name = re.sub(r'^(mixamorig|bip\d*|bone|joint|def|jnt)[ _.-]*', '', name)
    name = re.sub('[^a-z0-9]', '', name)
    if name in _NAMES:
        return _NAMES[name]
    if re.fullmatch(r'spine0*1',name):
        return 'stomach'
    if re.fullmatch(r'spine0*[23]',name):
        return 'chest'
    for token, side in [('left','l'),('right','r'),('l','l'),('r','r')]:
        for base in (name.removeprefix(token), name.removesuffix(token)):
            key = _NAMES.get(re.sub(r'\d+$','',base))
            if base != name and key in ('clavicle','arm','forearm','hand','thigh','calf','foot','toe'):
                return key+'_'+side
    return _NAMES.get(re.sub(r'\d+$','',name))


def _infer(objects, template, overrides):
    by_id = {o['id']:o for o in objects}
    joints = [o for o in objects if 'Joint' in o['behaviours']]
    candidates = {}
    for obj in joints:
        candidates.setdefault(_slot(obj['name']),[]).append(obj)
    template['Document'] = [template['Document'][0]]
    rows = [r for s in template['Document'][0]['Sections'] for r in s['Names']]
    unknown = set(overrides) - {r['Bone name'] for r in rows}
    if unknown:
        raise ValueError('Unknown body slots: '+str(sorted(unknown)))
    mapped, missing, ambiguous, invalid = {}, [], {}, []
    for row in rows:
        slot = row['Bone name']
        choices = candidates.get(slot,[])
        if slot in overrides:
            choices = [o for o in joints if overrides[slot] in (o['name'],o['id'])]
        if not choices:
            missing.append(slot)
            continue
        if len(choices)>1:
            ambiguous[slot] = [o['id'] for o in choices]
            continue
        obj = choices[0]
        if obj['id'] in mapped.values():
            invalid.append(slot)
        mapped[slot] = obj['id']
        chain = []
        parent = by_id.get(obj['parent'])
        while parent:
            if parent['id'] in chain:
                raise ValueError('Cyclic hierarchy')
            chain.append(parent['id'])
            parent = by_id.get(parent['parent'])
        required = [s for s in row['Joint path'] if s in mapped]
        if required and mapped[required[-1]] not in chain:
            invalid.append(slot)
        row['Joint name'] = obj['name']
        row['Joint path'] = [by_id[i]['name'] for i in reversed(chain) if 'Joint' in by_id[i]['behaviours']]
    ready = not (missing or ambiguous or invalid)
    return dict(ready=ready, mapping=mapped, missing=missing, ambiguous=ambiguous,
                invalid=invalid, template=template if ready else None, source='biped_aliases')


def infer(ds, overrides):
    from .Rigging import _match_rows, _quick_data
    root = _core.install_root()/'resources/autorig_templates'
    objects = Skeleton.objects(limit=len(ds.model_viewer().get_objects()) or 1,scene=ds)['items']
    if not overrides:
        matches = []
        for path in sorted(root.glob('*.qrigcasc')):
            encoded, rows = _quick_data(path,None)
            if _match_rows(rows,ds,objects)['matched']==len(rows):
                matches.append((len(rows),path.name,encoded))
        if matches:
            matches.sort(reverse=True)
            if len(matches)>1 and matches[0][0]==matches[1][0]:
                raise ValueError('Multiple matching templates; provide explicit path')
            _, name, encoded = matches[0]
            return dict(ready=True,source=name,template=json.loads(encoded))
    template = json.loads((root/'standard.qrigcasc').read_text(encoding='utf-8-sig'))
    result = _infer(objects,template,overrides or {})
    if result['ready']:
        _, rows = _quick_data(None, template)
        check = _match_rows(rows,ds,objects)
        if check['matched']!=len(rows):
            result.update(ready=False,template=None,check=check)
    return result

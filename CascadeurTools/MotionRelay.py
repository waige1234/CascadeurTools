"""Local, ordered IK targets, solved poses and measured receipts. No network or host imports."""
import hashlib
import json
import math
import os
from pathlib import Path
import time
import uuid

_FORMAT = 'CascadeurTools.MotionRelay/1'
# Destination axes in source order, scene units assumed centimetres.
_AXES = {'cascadeur': ((0,1,2), (1,1,1), 1.),
         'blender': ((0,2,1), (1,-1,1), .01),
         'unreal': ((0,2,1), (1,1,1), 1.)}


def _vec(v, n=3):
    if (not isinstance(v, (tuple,list)) or len(v) != n or
            any(type(x) not in (float,int) or not math.isfinite(x) or abs(x)>1e12 for x in v)):
        raise ValueError('Expected a finite numeric vector')
    return list(v)


def convert(position, rotation=None, *, peer, inverse=False):
    """Convert global XYZ and optional WXYZ from Cascadeur to the peer basis or back."""
    if peer not in _AXES or type(inverse) is not bool:
        raise ValueError('Choose blender, unreal or cascadeur and boolean inverse')
    order, signs, unit = _AXES[peer]
    if inverse:
        order = [order.index(i) for i in range(3)]
        signs = [signs[i] for i in order]
        unit = 1/unit
    p = _vec(position)
    result = dict(position=[p[i]*s*unit for i,s in zip(order, signs)])
    if rotation is not None:
        q = _vec(rotation, 4)
        length = math.hypot(*q)
        if abs(length-1) > .0001:
            raise ValueError('Expected unit quaternion WXYZ')
        det = -1 if peer == 'unreal' else 1
        result['rotation'] = [q[0]/length]+[q[i+1]*s*det/length for i,s in zip(order, signs)]
    return result


def _json(data):
    return json.dumps(data, sort_keys=True, allow_nan=False, separators=(',', ':')).encode()


def _digest(data):
    return hashlib.sha256(_json(data)).hexdigest()


def _root(path):
    root = Path(path).expanduser()
    if not root.is_absolute() or root.is_symlink() or root.drive.startswith(chr(92)*2):
        raise ValueError('Use an absolute local directory')
    return root.resolve()


def _publish(path, data):
    content = _json(dict(data=data, sha256=_digest(data)))
    if len(content) > 8*1024*1024:
        raise ValueError('Oversized relay packet')
    tmp = path.with_name(uuid.uuid4().hex+'.tmp')
    try:
        with tmp.open('xb') as stream:
            stream.write(content)
            # Ephemeral frames use close + atomic publication. Only the channel
            # contract is flushed. Durable work belongs in Checkpoint.
            if path.name == 'channel.json':
                stream.flush()
                os.fsync(stream.fileno())
        if os.name == 'nt':
            tmp.rename(path)
        else:
            os.link(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def _read(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 8*1024*1024:
        raise ValueError('Missing or invalid packet')
    item = json.loads(path.read_bytes())
    if item['sha256'] != _digest(item['data']):
        raise ValueError('Damaged packet')
    return item['data']


def _names(values):
    if (not isinstance(values, list) or not 1 <= len(values) <= 1024
            or any(not isinstance(x,str) or not x.strip() for x in values)
            or len(set(x.casefold() for x in values)) != len(values)):
        raise ValueError('Expected distinct nonempty names')
    return values


def create(path, peer, joints, *, targets=None, fps=30, first=0, last=0):
    """Create a fresh local channel with joint names and optional name.field target slots."""
    if peer not in _AXES or type(fps) not in (int,float) or not 0 < fps <= 240:
        raise ValueError('Unknown peer or invalid fps')
    if type(first) is not int or type(last) is not int or not 0 <= first <= last < 2**31:
        raise ValueError('Invalid inclusive data frames')
    targets = [] if targets is None else _names(targets)
    for name in targets:
        a, _, b = name.rpartition('.')
        if not a or b not in ('target', 'guide', 'direction'):
            raise ValueError('Only world-space name.target, name.guide and name.direction slots')
    root = _root(path)
    data = dict(format=_FORMAT, session=uuid.uuid4().hex, peer=peer, joints=_names(joints),
                targets=targets, fps=fps, first=first, last=last)
    root.mkdir()
    _publish(root/'channel.json', data)
    return data


def info(path):
    """Read the channel contract. Session IDs must match on both sides."""
    data = _read(_root(path)/'channel.json')
    if data['format'] != _FORMAT:
        raise ValueError('Unknown relay version')
    return data


def _file(root, kind, f):
    return root / (kind+'-'+str(f)+'.json')


def _contract(path, session, frame):
    root = _root(path)
    data = info(root)
    if data['session'] != session or type(frame) is not int or not data['first'] <= frame <= data['last']:
        raise ValueError('Stale session or out-of-range frame')
    return root, data


def _get(root, data, kind, f):
    packet = _read(_file(root, kind, f))
    if (packet['contract'] != _digest(data) or packet['kind'] != kind or packet['frame'] != f):
        raise ValueError('Wrong session, packet type or frame')
    return packet


def _send(root, data, kind, f, **values):
    packet = dict(contract=_digest(data), kind=kind, frame=f, sent_ns=time.perf_counter_ns(), **values)
    _publish(_file(root, kind, f), packet)
    return packet


def submit(path, session, frame, targets):
    """Peer submits one ordered set of world positions, expressed in peer coordinates."""
    root, data = _contract(path, session, frame)
    if not isinstance(targets,dict) or not targets or set(targets) != set(data['targets']):
        raise ValueError('Expected exactly the contracted IK targets')
    if frame > data['first']:
        _receipt(root, data, frame-1)
    if _file(root,'pose',frame).exists():
        raise ValueError('Already solved')
    points = {k:convert(v,peer=data['peer'],inverse=True)['position'] for k,v in targets.items()}
    return _send(root,data,'target',frame,targets=points)


def _sample(joints, frame):
    from . import Sampling
    samples = Sampling.capture(joints, frames=[frame], channels=['position','rotation'], space='global')
    rows = {}
    for uid,t in samples['tracks'].items():
        v = t['values']
        rows[t['name']] = dict(id=uid, parent=t['parent'], position=v['position'][0],
                               rotation=v['rotation'][0])
    if set(rows) != set(joints):
        raise ValueError('Use unique exact names, not UUID aliases')
    return rows


def _schema(rows):
    return {k:[v['id'],v['parent']] for k,v in rows.items()}


def _emit(root, data, frame, rows, target):
    values = {k:convert(v['position'],v['rotation'],peer=data['peer']) for k,v in rows.items()}
    return _send(root, data, 'pose', frame, values=values, schema=_schema(rows),
                 target=_digest(target) if target else None)


def receive(path, session, frame):
    """Read one solved global pose in peer coordinates, or report pending."""
    root, data = _contract(path,session,frame)
    if not _file(root,'pose',frame).exists():
        return dict(status='pending',frame=frame)
    packet = _get(root,data,'pose',frame)
    if set(packet['values']) != set(data['joints']) or set(packet['schema']) != set(data['joints']):
        raise ValueError('Pose schema mismatch')
    if data['targets'] and packet['target'] != _digest(_get(root,data,'target',frame)):
        raise ValueError('Target and pose mismatch')
    if frame != data['first'] and packet['schema'] != _get(root,data,'pose',data['first'])['schema']:
        raise ValueError('Source hierarchy changed')
    for v in packet['values'].values():
        convert(**v, peer=data['peer'], inverse=True)
    return dict(packet,status='received',digest=_digest(packet),session=session)


def _compare(values, observed, peer):
    if not isinstance(observed,dict) or set(observed) != set(values):
        raise ValueError('Incomplete peer observations')
    maximum = dict(position=0., rotation=0.)
    for k, row in values.items():
        a,b = [convert(**v,peer=peer,inverse=True) for v in (row,observed[k])]
        maximum['position'] = max(maximum['position'], math.dist(a['position'],b['position']))
        x,y = a['rotation'],b['rotation']
        chord = min(math.dist(x,y), math.dist(x,[-v for v in y]))
        maximum['rotation'] = max(maximum['rotation'],math.degrees(4*math.asin(min(1,chord/2))))
    return maximum


def acknowledge(path, session, frame, digest, observed):
    """Check peer readback in peer axes. Only publish a receipt within .01 units and .01 degrees."""
    root, data = _contract(path,session,frame)
    item = receive(root,session,frame)
    if item['status'] != 'received' or item['digest'] != digest:
        raise ValueError('No matching pose to acknowledge')
    peaks = _compare(item['values'],observed,data['peer'])
    if max(peaks.values()) > .01:
        raise ValueError('Peer pose outside tolerance: '+str(peaks))
    return _send(root,data,'ack',frame,pose=digest,maximum=peaks,
                 elapsed_ms=(time.perf_counter_ns()-item['sent_ns'])/1e6)


def _receipt(root,data,f):
    ack = _get(root,data,'ack',f)
    pose = _get(root,data,'pose',f)
    if ack['pose'] != _digest(pose) or max(ack['maximum'].values()) > .01:
        raise ValueError('Receipt mismatch')
    return ack


def report(path, session):
    """Verify sequential receipts on disk, with worst peer error and turnaround."""
    data = info(path)
    root, _ = _contract(path,session,data['first'])
    peaks = dict(position=0.,rotation=0.)
    elapsed = []
    for f in range(data['first'],data['last']+1):
        if not _file(root,'ack',f).exists():
            break
        receive(root,session,f)
        receipt = _receipt(root,data,f)
        elapsed.append(receipt['elapsed_ms'])
        for k in peaks:
            peaks[k] = max(peaks[k], receipt['maximum'][k])
    return dict(status='completed' if len(elapsed)==data['last']-data['first']+1 else 'pending',
                frames=len(elapsed), maximum=peaks, max_ack_ms=max(elapsed,default=None),
                mean_ack_ms=sum(elapsed)/len(elapsed) if elapsed else None)

"""Local durable scene checkpoints. Never load a journal from an untrusted source."""
import contextlib
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import time
import uuid
import zlib

from . import (_core, _state, AnimationDiff, FootIK, Keyframe, Sampling,
               Scene, Timeline, Workflow)

_FORMAT = 'CascadeurTools.Checkpoint/1'
_DB = 'journal.sqlite3'


def _encode(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True,
                      separators=(',', ':')).encode('utf8')


def _sha(*parts):
    h = hashlib.sha256()
    for part in parts:
        h.update(len(part).to_bytes(8, 'big'))
        h.update(part)
    return h.hexdigest()


def _folder(path):
    p = Path(path).expanduser()
    if not p.is_absolute() or p.is_symlink() or p.drive.startswith(chr(92)*2):
        raise ValueError('Use a new absolute local checkpoint directory')
    return p.resolve()


@contextlib.contextmanager
def _lock(folder):
    # Keep the OS lock across several *committed* transactions and native edits.
    # On process exit the OS releases the lock. No stale PID timeout or takeover.
    marker = folder / 'writer.lock'
    if marker.is_symlink() or not marker.is_file():
        raise ValueError('Missing checkpoint lock')
    with marker.open('r+b') as stream:
        try:
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise RuntimeError('Checkpoint busy. Inspect status later') from exc
        yield


@contextlib.contextmanager
def _db(folder, write=False):
    path = folder / _DB
    if not path.is_file() or path.is_symlink():
        raise ValueError('Missing checkpoint database')
    with _lock(folder) if write else contextlib.nullcontext():
        with contextlib.closing(sqlite3.connect(path.as_uri() + '?mode=rw', uri=True,
                                               timeout=2)) as db:
            db.execute('PRAGMA trusted_schema=OFF')
            db.execute('PRAGMA synchronous=FULL')
            if not write:
                db.execute('PRAGMA query_only=ON')
            yield db


def _init(folder, plan):
    folder.mkdir()
    (folder / 'writer.lock').write_bytes(b'0')
    (folder / _DB).touch(exist_ok=False)
    with _db(folder, True) as db, db:
        db.executescript("""
            CREATE TABLE plan (body BLOB, digest TEXT);
            CREATE TABLE events (seq INTEGER PRIMARY KEY, body BLOB, digest TEXT);
            CREATE TABLE snapshots (id TEXT PRIMARY KEY, scene BLOB, tools BLOB, sample BLOB);
        """)
        blob = _encode(plan)
        db.execute('INSERT INTO plan VALUES(?,?)', (blob, _sha(blob)))


def _load(db):
    raw, digest = db.execute('SELECT body,digest FROM plan').fetchone()
    if _sha(raw) != digest:
        raise ValueError('Damaged plan')
    plan = json.loads(raw)
    if plan['format'] != _FORMAT:
        raise ValueError('Unknown checkpoint format')
    rows = []
    for seq, raw, expected in db.execute('SELECT seq,body,digest FROM events ORDER BY seq'):
        if seq != len(rows)+1 or _sha(digest.encode(), raw) != expected:
            raise ValueError('Damaged event chain')
        rows.append(dict(json.loads(raw), seq=seq, token=expected))
        digest = expected
    if not rows:
        raise ValueError('No committed baseline. Inspect the new folder before starting over')
    return plan, rows


def _event(db, plan, prev, state, *, asset=None, **changes):
    seq = prev.get('seq', 0) + 1
    parent = prev.get('token') or _sha(_encode(plan))
    row = {k: prev[k] for k in ('snapshot', 'completed', 'work') if k in prev}
    row.update(state=state, time_ns=time.time_ns(), **changes)
    raw = _encode(row)
    digest = _sha(parent.encode(), raw)
    with db:
        if asset is not None:
            key = _sha(*asset)
            db.execute('INSERT OR IGNORE INTO snapshots VALUES(?,?,?,?)', (key, *asset))
            _asset(db, key)
        db.execute('INSERT INTO events VALUES(?,?,?)', (seq, raw, digest))
    return dict(row, seq=seq, token=digest)


def _asset(db, snapshot):
    parts = db.execute('SELECT scene,tools,sample FROM snapshots WHERE id=?',
                       (snapshot,)).fetchone()
    if not parts or _sha(*parts) != snapshot:
        raise ValueError('Missing or damaged scene checkpoint')
    return parts


def _summary(plan, row):
    count = row['completed']
    stages = plan['stages']
    return dict(row, run=plan['run'], total=len(stages),
                next_id=stages[count]['id'] if count < len(stages) else None)


def status(path):
    """Read the last durable event and concurrency token offline, without running the plan."""
    with _db(_folder(path)) as db:
        plan, rows = _load(db)
        return _summary(plan, rows[-1])


def history(path, limit=20, before=None):
    """List recent intents, saves and interruptions, optionally before a sequence number."""
    if type(limit) is not int or not 1 <= limit <= 1000:
        raise ValueError('Expected 1 to 1000 events')
    with _db(_folder(path)) as db:
        rows = _load(db)[1]
        if before is not None:
            if type(before) is not int or before < 1:
                raise ValueError('Expected a positive event sequence')
            rows = rows[:before-1]
        return rows[-limit:]


def inspect(path, stage=None):
    """Inspect stage IDs or one complete trusted stage offline before approving execution."""
    with _db(_folder(path)) as db:
        plan, _ = _load(db)
        if stage is None:
            return dict(plan, stages=[s['id'] for s in plan['stages']])
        for item in plan['stages']:
            if item['id'] == stage:
                return item
        raise ValueError('Unknown stage')


def _generation(rows, generation):
    if generation is None:
        return rows[-1]
    if type(generation) is not int or not 1 <= generation <= len(rows):
        raise ValueError('Unknown event sequence')
    row = rows[generation-1]
    if row['state'] not in ('ready', 'completed'):
        raise ValueError('Choose an accepted ready/completed event')
    return row


def verify(path, generation=None):
    """Offline integrity check of the journal and selected committed scene, tools and samples."""
    with _db(_folder(path)) as db:
        plan, rows = _load(db)
        row = _generation(rows, generation)
        scene, tools, sample = _asset(db, row['snapshot'])
        data = json.loads(zlib.decompress(sample))
        return dict(ok=True, snapshot=row['snapshot'], completed=row['completed'],
                    bytes=len(scene), frames=data['frames'], objects=len(data['objects']),
                    scene_sha256=hashlib.sha256(scene).hexdigest())


def _idle():
    if Workflow.active() or any(ds == _core.domain_scene() for _, ds in Scene._pending_imports):
        raise RuntimeError('Wait for scene loading and workflows to finish')
    FootIK._guard()


def _build():
    env = Scene.environment()
    return [env['version'], env['git_sha']]


def _capture():
    ds = _core.domain_scene()
    mv, bv = ds.model_viewer(), ds.behaviour_viewer()
    groups = {}
    for tr in bv.get_behaviours('Transform'):
        obj = str(bv.get_behaviour_owner(tr))
        for space in ('global', 'local'):
            channels = tuple(ch for ch in ('position', 'rotation', 'scale')
                             if (space == 'local' or ch != 'scale') and
                             not bv.get_behaviour_data(tr, space+'_'+ch).is_null())
            if channels:
                groups.setdefault((space, channels), set()).add(obj)
    tracks = []
    for (space, channels), ids in sorted(groups.items()):
        sample = Sampling.capture(sorted(ids), space=space, channels=list(channels))
        sample['source'] = _FORMAT  # path/tab number changes on a deliberate checkout
        tracks.append(sample)
    if not tracks:
        raise ValueError('No observable transforms')
    return dict(objects={str(o): [mv.get_object_name(o), mv.get_object_type_name(o)]
                         for o in mv.get_objects()}, frames=Timeline.info()['frame_count'],
                keys=sorted(Keyframe.list_keys(details=True), key=lambda r: r['layer_id']),
                layers=sorted(Timeline.layers(), key=lambda r: r['id']), tracks=tracks)


def _compare(saved, current):
    for k in ('objects', 'frames', 'layers', 'keys'):
        if saved[k] != current[k]:
            raise ValueError('Checkpoint mismatch: ' + k)
    if len(saved['tracks']) != len(current['tracks']):
        raise ValueError('Transform schema mismatch')
    peaks = {}
    for a, b in zip(saved['tracks'], current['tracks']):
        # Re-evaluated world rotations of rigid bodies can drift by .00134 degrees
        # on a native Cascy save/open. Keep the local rotation check tighter.
        angle = .002 if a['space'] == 'global' else .001
        diff = AnimationDiff.compare(a, b, position=.001, rotation=angle, scale=.00001, limit=1)
        for ch, metric in diff['metrics'].items():
            peaks[ch] = max(peaks.get(ch, 0), metric['max'])
            if metric['failed']:
                raise ValueError('Changed %s at %s (max %g)' %
                                 (ch, metric['worst'], metric['max']))
    return peaks


def _active(path):
    if not Scene.current()['path'] or Path(Scene.current()['path']).resolve() != path:
        raise RuntimeError('Wrong active scene. Use a dedicated checkout')


def _save(folder):
    work = folder / (uuid.uuid4().hex + '.casc')
    before = _capture()
    Scene.save_workspace(work)
    _active(work)
    _state._load(work)
    _compare(before, _capture())
    parts = (work.read_bytes(), _state._companion(work).read_bytes(),
             zlib.compress(_encode(before), 1))
    return work, parts


def create(path, stages=None, *, apply=False):
    """Preview or save a baseline and optional verified stages. Saving changes the active path."""
    from . import Recovery
    plan = Recovery._plan([] if stages is None else stages)
    folder = _folder(path)
    if folder.exists() or not folder.parent.is_dir():
        raise ValueError('Use a fresh directory in an existing local parent')
    if type(apply) is not bool:
        raise ValueError('Use a boolean apply flag')
    if not apply:
        return dict(status='preview', stages=len(plan), path=str(folder), changes_scene_path=True)
    _idle()
    spec = dict(format=_FORMAT, run=uuid.uuid4().hex, build=_build(),
                source=Scene.current()['path'], stages=plan)
    _init(folder, spec)
    with _db(folder, True) as db:
        work, parts = _save(folder)
        row = _event(db, spec, {}, 'ready' if plan else 'completed', asset=parts,
                     snapshot=_sha(*parts), completed=0, work=str(work))
        return _summary(spec, row)

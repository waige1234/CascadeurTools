"""Geometric inverse kinematics on ordinary Cascadeur Point controls.

Every solver previews by default. apply=True requests one keyed pose edit.
Use scene units, world XYZ, degrees and [w,x,y,z] quaternions. No experimental
behaviours, global preference changes, selection changes or implicit key creation.
"""
import math
from contextvars import ContextVar as _ContextVar
from ._ik_math import np
from . import _core, _ik_math as g, Actions, Animation, AutoPhysics, Controller, Pose, Skeleton, Timeline


# IKConstraints retains the exact residual function of each read-only solve
# until the entire range has been applied and remeasured.
_capture_plan = _ContextVar('ik_capture_plan',default=None)


def _ready(ds):
    Actions._ready()
    if _core.domain_scene()!=ds:
        raise ValueError('Use the active scene outside rig mode')
    if AutoPhysics.enabled() or Actions.ik_settings()['ExperimentalIkSolve']:
        raise _core.CapabilityError('Disable AutoPhysics preview and ExperimentalIkSolve before applying IK')


class _Pose:
    def __init__(self, frame):
        self.ds = _core.domain_scene()
        self.frame = Pose._frame(frame,self.ds)
        self.bv = self.ds.behaviour_viewer()
        self.mv = self.ds.model_viewer()
        self.rigs = {r:set(self.bv.get_behaviour_objects_range(r,'rig_objects'))
                     for r in self.bv.get_behaviours('RigInfo')}
        self.rig = None
        self.data = {}
        self.initial = {}
        self.names = {}

    def point(self, reference):
        obj = Skeleton.resolve(reference,self.ds)
        if obj not in self.data:
            if self.bv.get_behaviour_by_name(obj,'Point').is_null():
                raise ValueError('Expected a Point controller: '+self.mv.get_object_name(obj))
            owners = [r for r,members in self.rigs.items() if obj in members]
            if len(owners)!=1 or self.rig is not None and owners[0]!=self.rig:
                raise ValueError('All points must belong to the same unambiguous RigInfo')
            self.rig = owners[0]
            self.data[obj] = Pose._data_id(self.ds,obj,'Transform','global_position')
            self.initial[obj] = self._read(obj)
            self.names[obj] = self.mv.get_object_name(obj)
        return obj

    def _read(self,obj):
        value = Pose._read_value(self.ds,self.data[obj],self.frame)
        return g.vector(np.asarray(value).reshape(3))

    def triangle(self, ref):
        if isinstance(ref,(list,tuple)):
            if len(ref)!=3:
                raise ValueError('Specify [main, direction, additional] or one box')
            refs = ref
        else:
            obj = Skeleton.resolve(ref,self.ds)
            kind = ('TriangleRelaxationFrame' if Actions._has(self.bv,obj,'TriangleRelaxationFrame')
                    else 'RigAdditionalInfo')
            refs = Actions._box_points(self.bv,obj,kind)
        tri = tuple(self.point(k) for k in refs)
        if len(set(tri))!=3:
            raise ValueError('Triangle needs three distinct controls')
        _basis(self.initial,tri)
        return tri

    def path(self, refs):
        if not isinstance(refs,(list,tuple)) or not 2<=len(refs)<=129:
            raise ValueError('Use 3..129 ordered points or 2..128 consecutive boxes')
        first = refs[0]
        if not isinstance(first,(list,tuple)) and Actions._has(self.bv,Skeleton.resolve(first,self.ds),'Point'):
            points = [self.point(r) for r in refs]
        else:
            if len(refs)>128:
                raise ValueError('A chain supports at most 128 boxes')
            triangles = [self.triangle(ref) for ref in refs]
            if any(a[1]!=b[0] for a,b in zip(triangles,triangles[1:])):
                raise ValueError('Boxes must be consecutive from root to tip')
            points = [triangles[0][0]]+[t[1] for t in triangles]
        if len(points)<3 or len(set(points))!=len(points):
            raise ValueError('Use at least three distinct ordered chain points')
        return points

    def location(self, value):
        if isinstance(value,(list,tuple,np.ndarray)):
            return g.vector(value)
        obj = Skeleton.resolve(value,self.ds)
        position = Pose.get_transform(obj,self.frame,scene=self.ds).get('position')
        if position is None:
            raise ValueError('Guide has no global position')
        return g.vector(position)

    def _check_write(self, drivers):
        _ready(self.ds)
        ids = self._validate_tracks(drivers,False)
        lv = self.ds.layers_viewer()
        return {str(i):sorted(lv.layer(i).key_frame_indices()) for i in ids}

    def _validate_tracks(self, drivers, insert_keys):
        if self.bv.get_behaviours('AnimationInfo'):
            raise ValueError('Use the active scene outside rig mode')
        lv = self.ds.layers_viewer()
        ids = Timeline._layer_ids({lv.layer_id_by_obj_id(i) for i in drivers},self.ds,writable=True)
        if not insert_keys and any(not lv.layer(i).is_key(self.frame) for i in ids):
            raise ValueError('Every driven track must already have a key at the requested frame')
        zones = Animation.cycle_zones(self.frame,self.frame,ids)
        if any(zone['inactive'] or zone['active'] for zone in zones.values()):
            raise ValueError('Driven frame is inside a cycle')
        for obj in drivers:
            if Pose._is_static(self.ds,self.data[obj]):
                raise ValueError('Static point channel: '+self.names[obj])
            if any(Controller.locks(obj,self.frame,self.ds)['translate'] or ()):
                raise ValueError('Translation locked: '+self.names[obj])
        return ids

    def _write(self, drivers, measure, matched, passes, tol):
        """Reassert the same targets inside a single host transaction if the binding pushes back."""
        if passes==1:
            Pose.set_transforms([dict(object=o,position=v.tolist()) for o,v in drivers.items()],self.frame,self.ds)
            return 1
        Actions._ik_unique_frames(self.bv,[])
        values = {self.data[o]:Pose._vector(v) for o,v in drivers.items()}
        if len(values)!=len(drivers):
            raise ValueError('Duplicate transform channel')
        def correct(model,update,su):
            editor=model.data_editor()
            for i in range(passes):
                for channel,value in values.items():
                    Pose._write_value(self.ds,editor,channel,self.frame,value.copy())
                su.run_update(set(values),self.frame)
                current = {o:self._read(o) for o in self.data}
                if matched(measure(current)) and all(g.norm(current[o]-v)<=tol for o,v in drivers.items()):
                    return i+1
            return passes
        return _core.edit('IK constrained point update',correct,self.ds)

    def finish(self, kind, drivers, measure, apply, tolerance, angle_tolerance=.1, passes=1, **details):
        if type(apply)!=bool:
            raise ValueError('apply must be boolean')
        if type(passes)!=int or not 1<=passes<=12:
            raise ValueError('passes must be an integer from 1 to 12')
        tol,deg = g.number(tolerance),g.number(angle_tolerance)
        for obj,v in drivers.items():
            if obj not in self.data or not np.isfinite(v).all() or np.max(abs(v))>3e38:
                raise ValueError('Invalid planned controller position')
        def metrics(state):
            result = {k:float(v) for k,v in measure(state).items()}
            if not result or not all(math.isfinite(x) and x>=0 for x in result.values()):
                raise ValueError('Invalid IK residual')
            return result
        def matched(row):
            return all(v<=(deg if k.endswith('_deg') else tol) for k,v in row.items())
        planned = metrics({**self.initial,**drivers})
        result = dict(kind=kind,solver='python_geometry',frame=self.frame,applied=False,
                      rig=str(self.bv.get_behaviour_owner(self.rig)),before=metrics(self.initial),
                      planned=planned,details=details,tolerance=tol,angle_tolerance=deg,
                      drivers=[dict(id=str(o),name=self.names[o],position=v.tolist()) for o,v in drivers.items()])
        if not apply:
            capture = _capture_plan.get()
            if capture is not None:
                capture.append((self,drivers,metrics,matched,passes))
            return dict(result,status='preview',within_tolerance=matched(planned))
        layout = self._check_write(drivers)
        if not matched(planned):
            return dict(result,status='unmet',within_tolerance=False)
        if matched(result['before']) and all(g.norm(self.initial[o]-v)<=min(tol,g.EPS) for o,v in drivers.items()):
            return dict(result,status='unchanged',observed=result['before'],within_tolerance=matched(result['before']))
        completed = self._write(drivers,metrics,matched,passes,tol)
        try:
            actual = {o:self._read(o) for o in self.data}
            observed = metrics(actual)
            lv = self.ds.layers_viewer()
            if {str(i):sorted(lv.layer(i).key_frame_indices()) for i in lv.all_layer_ids()
                if str(i) in layout}!=layout:
                raise ValueError('Unexpected key layout')
        except Exception as exc:
            raise _core.CascadeurError('IK readback failed after edit. Inspect or undo the pose') from exc
        driver_error = max(g.norm(actual[o]-v) for o,v in drivers.items())
        ok = matched(observed) and driver_error<=tol
        return dict(result,status='matched' if ok else 'partial',applied=True,observed=observed,passes=completed,
                    within_tolerance=ok,max_driver_error=driver_error)


def _basis(state,tri):
    return g.basis(*(state[o] for o in tri))


def _world(state,tri,local):
    return state[tri[0]] + _basis(state,tri)@local


def _local(state,tri,world):
    return _basis(state,tri).T@(world-state[tri[0]])


def _follow(pose, drivers, follow, pivot, rotation, shift=None):
    if follow is None:
        return
    if not isinstance(follow,(list,tuple)):
        raise ValueError('follow must be a list of boxes, triangles or point references')
    for ref in follow:
        if not isinstance(ref,(list,tuple)) and Actions._has(pose.bv,Skeleton.resolve(ref,pose.ds),'Point'):
            points = [pose.point(ref)]
        else:
            points = pose.triangle(ref)
        for obj in points:
            if obj not in drivers:
                drivers[obj] = pivot+rotation@(pose.initial[obj]-pivot)
                if shift is not None:
                    drivers[obj] += shift


def describe(rig=None, frame=None):
    """List valid box triangles and point IDs for a rig. Supply its RigInfo owner in multi-rig scenes."""
    ctx = _Pose(frame)
    owner = None if rig is None else Skeleton.resolve(rig,ctx.ds)
    rigs = [r for r in ctx.rigs if owner is None or ctx.bv.get_behaviour_owner(r)==owner]
    if len(rigs)!=1:
        raise ValueError('Provide one unique RigInfo owner')
    ctx.rig = rigs[0]
    boxes,points,skipped = [],[],[]
    for obj in sorted(ctx.rigs[ctx.rig],key=lambda o:(ctx.mv.get_object_name(o),str(o))):
        row = dict(id=str(obj),name=ctx.mv.get_object_name(obj))
        if Actions._has(ctx.bv,obj,'Point'):
            points.append(row)
        if any(Actions._has(ctx.bv,obj,k) for k in ('RigAdditionalInfo','TriangleRelaxationFrame')):
            try:
                tri = ctx.triangle(obj)
                boxes.append(dict(row,points=[str(o) for o in tri]))
            except ValueError as e:
                skipped.append(dict(row,reason=str(e)))
    return dict(rig=str(ctx.bv.get_behaviour_owner(ctx.rig)),frame=ctx.frame,points=points,boxes=boxes,skipped=skipped)


def triangle(triangle, *, frame=None):
    """Resolve a box, existing frame or point triple. Return positions, X/Y/Z axes and rest dimensions."""
    ctx = _Pose(frame)
    tri = ctx.triangle(triangle)
    xyz = [ctx.initial[o] for o in tri]
    return dict(frame=ctx.frame,points=[str(o) for o in tri],names=[ctx.names[o] for o in tri],
                positions=[v.tolist() for v in xyz],axes=g.basis(*xyz).T.tolist(),
                geometry={k:float(v) for k,v in Actions._ik_geometry(xyz).items()})


def bind(point, triangle, *, frame=None):
    """Capture a point's static frame-local anchor. Returns JSON data without modifying the scene."""
    ctx = _Pose(frame)
    obj,tri = ctx.point(point),ctx.triangle(triangle)
    if obj in tri:
        raise ValueError('The attached point cannot define its own frame')
    return dict(point=str(obj),triangle=[str(o) for o in tri],
                local_position=_local(ctx.initial,tri,ctx.initial[obj]).tolist())


def _chain(kind,points,target,guide,lengths,frame,apply,tolerance,angle_tolerance,reach,iterations,damping):
    g.check_iterations(iterations)
    ctx = _Pose(frame)
    ids = ctx.path(points)
    old = np.array([ctx.initial[i] for i in ids])
    sizes = np.linalg.norm(np.diff(old,axis=0),axis=1)
    if min(sizes)<g.EPS:
        raise ValueError('Chain has coincident points')
    if lengths is not None:
        sizes = g.vector(lengths,len(ids)-1)
    if min(sizes)<g.EPS:
        raise ValueError('Chain lengths must be positive')
    requested = ctx.location(target)
    end,clamped = g.target_in_shell(old,sizes,requested,reach)
    pole_pos = None if guide is None else ctx.location(guide)
    if kind=='pole' and (len(ids)!=3 or pole_pos is None):
        raise ValueError('A pole requires two segments and a pole position')
    if len(ids)==3 and kind!='jacobian':
        out = g.two_bone(old,sizes,end,pole_pos)
        count,algorithm = 0,'analytic'
    else:
        out,count = g.iterative(old,sizes,end,kind=='jacobian',iterations,damping)
        algorithm = 'damped_least_squares' if kind=='jacobian' else 'FABRIK'
    def measure(state):
        xyz = np.array([state[o] for o in ids])
        errors = dict(target=g.norm(xyz[-1]-end),root=g.norm(xyz[0]-old[0]),
                      length=max(abs(np.linalg.norm(np.diff(xyz,axis=0),axis=1)-sizes)))
        if pole_pos is not None:
            axis = g.unit(end-old[0])
            x,y = [g.radial(v-old[0],axis) for v in (xyz[1],pole_pos)]
            errors['pole_deg'] = math.degrees(g.angle(x,y)) if g.norm(x)>g.EPS else 180.
        return errors
    return ctx.finish(kind,dict(zip(ids,out)),measure,apply,tolerance,angle_tolerance,
                      algorithm=algorithm,iterations=count,requested=requested.tolist(),target=end.tolist(),
                      clamped=clamped,unreachable_distance=g.norm(requested-end),lengths=sizes.tolist(),
                      pole=None if pole_pos is None else pole_pos.tolist())


def chain(points,target,*,lengths=None,reach='error',iterations=512,frame=None,apply=False,tolerance=.01):
    """Fixed-root IK on ordered points or consecutive boxes. Analytic for two links, FABRIK for longer chains."""
    return _chain('chain',points,target,None,lengths,frame,apply,tolerance,.1,reach,iterations,.1)


def jacobian(points,target,*,lengths=None,reach='error',iterations=96,damping=.1,frame=None,apply=False,tolerance=.01):
    """Damped least-squares IK for two or more segments with a fixed root."""
    return _chain('jacobian',points,target,None,lengths,frame,apply,tolerance,.1,reach,iterations,damping)


def pole(points,target,guide,*,lengths=None,frame=None,apply=False,tolerance=.01,angle_tolerance=.1):
    """Solve a two-link chain in the plane of a world position or a guide sampled at this frame."""
    return _chain('pole',points,target,guide,lengths,frame,apply,tolerance,angle_tolerance,'error',1,.1)


def frames(triangle,guide,*,direction=None,geometry=None,follow=None,frame=None,apply=False,tolerance=.01):
    """Orient a triangle towards a guide, preserving its dimensions. Co-rotate explicit follow points or boxes."""
    ctx = _Pose(frame)
    tri = ctx.triangle(triangle)
    a,b,c = (ctx.initial[o] for o in tri)
    dimensions = Actions._ik_geometry([a,b,c])
    if geometry is not None:
        if not isinstance(geometry,dict) or set(geometry)!=set(dimensions):
            raise ValueError('Use the geometry returned by IK.triangle')
        dimensions = {k:g.number(v,-math.inf if k=='additional_offset' else g.EPS)
                      for k,v in geometry.items()}
    forward = g.unit((b if direction is None else ctx.location(direction))-a)
    side = g.unit(g.radial(ctx.location(guide)-a,forward))
    end = a+forward*dimensions['main_direction']
    extra = a+forward*dimensions['additional_offset']+side*dimensions['main_additional']
    rotation = g.basis(a,end,extra) @ g.basis(a,b,c).T
    drivers = dict(zip(tri,[a,end,extra]))
    _follow(ctx,drivers,follow,a,rotation)
    def measure(state):
        actual = Actions._ik_geometry([state[o] for o in tri])
        return dict(geometry=max(abs(actual[k]-v) for k,v in dimensions.items()),
                    target=max(g.norm(state[o]-v) for o,v in drivers.items()))
    return ctx.finish('frames',drivers,measure,apply,tolerance,geometry=dimensions)


def point_on_frame(point,triangle,local_position,*,frame=None,apply=False,tolerance=.01,passes=6):
    """Place a point at a local anchor, e.g. IK.point_on_frame(**IK.bind(...)) after moving the frame."""
    ctx = _Pose(frame)
    obj,tri = ctx.point(point),ctx.triangle(triangle)
    if obj in tri:
        raise ValueError('The attached point cannot define its own frame')
    local = g.vector(local_position)
    drivers = {o:ctx.initial[o] for o in tri}
    drivers[obj] = _world(ctx.initial,tri,local)
    def measure(state):
        return dict(attachment=g.norm(state[obj]-_world(state,tri,local)),
                    frame_drift=max(g.norm(state[o]-ctx.initial[o]) for o in tri))
    return ctx.finish('point_on_frame',drivers,measure,apply,tolerance,passes=passes,local_position=local.tolist())


def _pair(ctx,parent,child):
    left,right = ctx.triangle(parent),ctx.triangle(child)
    shared = [o for o in left if o in right]
    if len(shared)==3:
        raise ValueError('Use distinct frames')
    return left,right,shared


def _move_child(ctx,left,right,shared,rotation,pivot,follow,shift=None):
    shift = np.zeros(3) if shift is None else shift
    drivers = {o:ctx.initial[o] for o in left}
    for o in right:
        desired = pivot+rotation@(ctx.initial[o]-pivot)+shift
        if o in shared:
            if g.norm(desired-ctx.initial[o])>1e-4:
                raise ValueError('Requested rotation moves a shared point outside the hinge axis')
        else:
            drivers[o] = desired
    _follow(ctx,drivers,follow,pivot,rotation,shift)
    return drivers


def rotation_limit(parent,child,minimum,maximum,*,offset=(1,0,0,0),follow=None,
                   frame=None,apply=False,tolerance=.01,angle_tolerance=.1):
    """Clamp child relative to parent and quaternion offset, in extrinsic XYZ degrees. Preserve shared pivots."""
    low,high = g.vector(minimum),g.vector(maximum)
    if np.any(low>high) or np.any(low<[-180,-90,-180]) or np.any(high>[180,90,180]):
        raise ValueError('Use ordered degree limits inside X/Z ±180 and Y ±90')
    base = g.quaternion(offset)
    ctx = _Pose(frame)
    left,right,shared = _pair(ctx,parent,child)
    def relative(state):
        return np.degrees(g.angles((_basis(state,left)@base).T@_basis(state,right)))
    current = relative(ctx.initial)
    limited = np.clip(current,low,high)
    goal = _basis(ctx.initial,left)@base@g.xyz(np.radians(limited))
    rotation = goal@_basis(ctx.initial,right).T
    pivot = ctx.initial[shared[0] if shared else right[0]]
    if len(shared)==2:
        # Roundoff and near-orthogonal production frames need a true hinge.
        # Project the desired orientation onto the only feasible rotation axis.
        axis = g.unit(ctx.initial[shared[1]]-pivot)
        x = g.perpendicular(axis)
        y = np.cross(axis,x)
        theta = math.atan2(y@rotation@x-x@rotation@y,x@rotation@x+y@rotation@y)
        rotation = g.rotate(axis,theta)
    drivers = _move_child(ctx,left,right,shared,rotation,pivot,follow)
    def measure(state):
        r = relative(state)
        return dict(limit_deg=max(abs(r-np.clip(r,low,high))),
                    parent_drift=max(g.norm(state[o]-ctx.initial[o]) for o in left))
    result = ctx.finish('rotation_limit',drivers,measure,apply,tolerance,angle_tolerance,
                        initial_deg=current.tolist(),requested_deg=limited.tolist(),
                        planned_deg=relative({**ctx.initial,**drivers}).tolist(),shared=len(shared))
    if result['applied']:
        result['details']['observed_deg'] = relative({o:ctx._read(o) for o in ctx.data}).tolist()
    return result


def bind_connection(point,parent,child,*,frame=None):
    """Capture two local anchors at one world point for IK.connection. The point can be an XYZ triple."""
    ctx = _Pose(frame)
    left,right,_ = _pair(ctx,parent,child)
    obj = None if isinstance(point,(list,tuple,np.ndarray)) else ctx.point(point)
    if obj in left+right:
        raise ValueError('Use a separate connection point or a fixed world position')
    anchor = ctx.location(point) if obj is None else ctx.initial[obj]
    return dict(parent=list(map(str,left)),child=list(map(str,right)),
                parent_local=_local(ctx.initial,left,anchor).tolist(),
                child_local=_local(ctx.initial,right,anchor).tolist(),point=None if obj is None else str(obj))


def connection(parent,child,parent_local,child_local,*,point=None,follow=None,frame=None,
               apply=False,tolerance=.01):
    """Close an anchor gap by rotating about a shared edge/pivot or translating an independent child."""
    ctx = _Pose(frame)
    left,right,shared = _pair(ctx,parent,child)
    parent_local,child_local = g.vector(parent_local),g.vector(child_local)
    obj = None if point is None else ctx.point(point)
    if obj in left+right:
        raise ValueError('Connection point is part of the frame')
    target,origin = _world(ctx.initial,left,parent_local),_world(ctx.initial,right,child_local)
    pivot = ctx.initial[shared[0] if shared else right[0]]
    rotation,shift = np.eye(3),np.zeros(3)
    if not shared:
        shift = target-origin
    elif g.norm(target-origin)>g.EPS:
        if len(shared)==2:
            rotation = g.twist(ctx.initial[shared[1]]-pivot,origin-pivot,target-pivot)
        else:
            rotation = g.align(origin-pivot,target-pivot)
    drivers = _move_child(ctx,left,right,shared,rotation,pivot,follow,shift)
    if obj is not None:
        drivers[obj] = target
    def measure(state):
        a,b = _world(state,left,parent_local),_world(state,right,child_local)
        errors = dict(gap=g.norm(a-b),parent_drift=max(g.norm(state[o]-ctx.initial[o]) for o in left))
        if obj is not None:
            errors['attachment'] = g.norm(state[obj]-a)
        return errors
    return ctx.finish('connection',drivers,measure,apply,tolerance,shared=len(shared))

"""Host-independent IK geometry. Positions are float64, angles are radians internally."""
import math
try:
    import numpy as np
except ModuleNotFoundError as exc:
    if exc.name != 'numpy':
        raise
    np = None  # The external CLI can still inspect the catalog without host packages.


EPS = 1e-8


def vector(value, size=3):
    if isinstance(value,(list,tuple)) and any(isinstance(x,(bool,np.bool_)) for x in value):
        raise ValueError('Boolean coordinates are invalid')
    a = np.asarray(value)
    if (a.dtype.kind not in 'iuf' or a.shape != (size,) or not np.isfinite(a).all()
            or (a.dtype.kind=='f' and np.max(np.abs(a))>3e38)):
        raise ValueError(f'Expected {size} finite numbers')
    return a.astype(float)


def number(value, minimum=0.):
    if (isinstance(value,bool) or not isinstance(value,(float,int,np.floating,np.integer))
            or not -3e38<=value<=3e38 or value < minimum):
        raise ValueError(f'Expected a finite number >= {minimum}')
    return float(value)


def norm(x):
    return float(np.linalg.norm(x))


def unit(x):
    d = norm(x)
    if not math.isfinite(d) or d < EPS:
        raise ValueError('Zero or invalid direction')
    return x/d


def radial(x, axis):
    return x - axis * np.dot(x, axis)


def perpendicular(axis):
    return unit(radial(np.eye(3)[np.argmin(abs(axis))], axis))


def angle(a, b):
    return math.atan2(norm(np.cross(a,b)), float(np.dot(a,b)))


def rotate(axis, radians):
    x,y,z = unit(axis)
    skew = np.array([[0.,-z,y],[z,0.,-x],[-y,x,0.]])
    return np.eye(3) + math.sin(radians)*skew + (1.-math.cos(radians))*(skew@skew)


def align(a, b):
    x,y = unit(a),unit(b)
    axis = np.cross(x,y)
    return rotate(axis if norm(axis)>EPS else perpendicular(x), angle(x,y))


def twist(axis, source, target):
    axis = unit(axis)
    x,y = (unit(radial(v,axis)) for v in (source,target))
    return rotate(axis, math.atan2(np.dot(axis,np.cross(x,y)), np.dot(x,y)))


def basis(a, b, c):
    # basic_transform_from_triangle uses Z along the segment and X towards C.
    z = unit(b-a)
    y = unit(np.cross(z,c-a))
    return np.column_stack((np.cross(y,z),y,z))


def xyz(angles):
    x,y,z = angles
    return rotate(np.eye(3)[2],z) @ rotate(np.eye(3)[1],y) @ rotate(np.eye(3)[0],x)


def angles(matrix):
    """Extrinsic XYZ, principal branch. At gimbal lock fix Z at zero."""
    m = matrix
    c = math.hypot(m[0,0],m[1,0])
    y = math.atan2(-m[2,0],c)
    if c < EPS:
        return np.array([math.atan2(-m[1,2],m[1,1]),y,0.])
    return np.array([math.atan2(m[2,1],m[2,2]),y,math.atan2(m[1,0],m[0,0])])


def quaternion(q):
    w,x,y,z = unit(vector(q,4))
    return np.array([[1-2*(y*y+z*z),2*(x*y-z*w),2*(x*z+y*w)],
                     [2*(x*y+z*w),1-2*(x*x+z*z),2*(y*z-x*w)],
                     [2*(x*z-y*w),2*(y*z+x*w),1-2*(x*x+y*y)]])


def target_in_shell(points, lengths, target, reach):
    if reach not in ('error','clamp'):
        raise ValueError("reach must be 'error' or 'clamp'")
    a = points[0]
    d = norm(target-a)
    outer = sum(lengths)
    inner = max(0.,2*max(lengths)-outer)
    effective = min(outer,max(inner,d))
    clamped = abs(d-effective) > EPS
    if clamped and reach=='error':
        raise ValueError(f'Unreachable target at {d:g}, expected [{inner:g}, {outer:g}]')
    if d < EPS and effective < EPS:
        return a.copy(),clamped
    axis = unit(target-a if d>EPS else points[1]-a)
    return a + effective*axis,clamped


def two_bone(points, lengths, target, pole=None):
    a,b,_ = points
    d = norm(target-a)
    left,right = lengths
    if d < EPS:
        if pole is not None or abs(left-right)>EPS:
            raise ValueError('Pole plane is undefined at the root')
        return np.array([a,a+unit(b-a)*left,a])
    axis = unit(target-a)
    along = (left*left - right*right + d*d)/(2*d)
    height = math.sqrt(max(0.,left*left-along*along))
    r = radial((b if pole is None else pole)-a,axis)
    if pole is not None and (norm(r)<EPS or height<EPS):
        raise ValueError('Pole requires an off-axis guide and a bent chain')
    side = unit(r) if norm(r)>EPS else perpendicular(axis)
    return np.array([a,a+axis*along+side*height,target])


def check_iterations(iterations):
    if type(iterations)!=int or not 1<=iterations<=512:
        raise ValueError('iterations must be 1..512')


def iterative(points, lengths, target, jacobian, iterations, damping):
    """FABRIK or damped least squares on one unit sphere per segment."""
    check_iterations(iterations)
    damping = number(damping,1e-8)
    a = points[0].copy()
    lengths = np.asarray(lengths, dtype=float)
    dirs = np.array([unit(v) for v in np.diff(points,axis=0)])
    def forward():
        return np.vstack([a,a+np.cumsum(lengths[:,None]*dirs,axis=0)])
    out = forward()
    distance = norm(target-a)
    # At either fully extended boundary the ordinary Jacobian loses rank.
    if abs(distance-sum(lengths))<EPS or abs(distance-(2*max(lengths)-sum(lengths)))<EPS:
        dirs[:] = unit(target-a) if distance>EPS else dirs[np.argmax(lengths)].copy()
        if distance < sum(lengths)-EPS:
            dirs[np.arange(len(dirs))!=np.argmax(lengths)] *= -1
        return forward(),0
    # With equal, parallel links the minimum-norm step rotates every link
    # identically, even for an off-axis goal. Break the symmetry once.
    if norm(out[-1]-target)>EPS and all(norm(np.cross(dirs[0],v))<EPS for v in dirs[1:]):
        side = perpendicular(dirs[0])
        dirs[0],dirs[-1] = unit(dirs[0]+.15*side),unit(dirs[-1]-.15*side)
        out = forward()
    best,minimum = out.copy(),norm(out[-1]-target)
    for i in range(iterations):
        if minimum<=1e-6:
            return best,i
        if jacobian:
            j = np.hstack([n*(np.eye(3)-np.outer(v,v)) for v,n in zip(dirs,lengths)])
            matrix = j@j.T
            # Keep the regularizer above double precision roundoff for long links.
            ridge = max(damping*damping,np.finfo(float).eps*8*np.trace(matrix))
            step = j.T @ np.linalg.solve(matrix+ridge*np.eye(3),target-out[-1])
            step = step.reshape(-1,3)
            step /= max(1.,np.linalg.norm(step,axis=1).max())
            dirs = np.array([unit(v) for v in dirs+step])
            out = forward()
        else:
            out[-1] = target
            for k in reversed(range(len(lengths))):
                diff = out[k+1]-out[k]
                out[k] = out[k+1] - lengths[k]*(unit(diff) if norm(diff)>EPS else dirs[k])
            out[0] = a
            for k,n in enumerate(lengths):
                diff = out[k+1]-out[k]
                if norm(diff)>EPS:
                    dirs[k] = unit(diff)
                out[k+1] = out[k]+n*dirs[k]
        error = norm(out[-1]-target)
        if error < minimum:
            best,minimum = out.copy(),error
    return best,iterations

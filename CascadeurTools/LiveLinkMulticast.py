"""Opt-in Windows loopback membership diagnostics for this process only.

Never create Python socket wrappers around host-owned sockets, close handles,
receive datagrams or change the UE listener. Requires the Windows x64 SDK ABI.
"""
import ctypes as c
import os
import socket
import struct
import sys


_GROUP = socket.inet_aton('230.0.0.1')+socket.inet_aton('127.0.0.1')
_P = c.c_void_p
_D = c.c_uint32


def _handles():
    """Current-process handle snapshot. No VM, names, external processes or threads."""
    if sys.platform!='win32' or c.sizeof(_P)!=8:
        raise RuntimeError('Windows x64 only')
    k = c.WinDLL('kernel32')
    def check(fn,*args):
        rc = fn(*args)
        if rc:
            raise c.WinError(rc)

    process = _P(-1)
    snapshot, marker = _P(), _P()
    # ProcessSnapshot.h PSS_CAPTURE_HANDLES | PSS_CAPTURE_HANDLE_BASIC_INFORMATION.
    entry = c.create_string_buffer(136)
    result = []
    check(k.PssCaptureSnapshot, process, 20, 0, c.byref(snapshot))
    try:
        check(k.PssWalkMarkerCreate, None, c.byref(marker))
        try:
            while True:
                rc = k.PssWalkSnapshot(snapshot, 2, marker, entry, c.sizeof(entry))
                if rc==259:  # ERROR_NO_MORE_ITEMS
                    return result
                if rc:
                    raise c.WinError(rc)
                fd = _P.from_buffer_copy(entry).value
                if fd and k.GetFileType(_P(fd))==3:
                    # Only local, unshared Winsock candidates on this installation.
                    # Avoid synchronous named pipe handles, including redirected stdio.
                    if struct.unpack_from('<II',entry,28)==(0x16019f,2):
                        result.append(fd)
        finally:
            check(k.PssWalkMarkerFree, marker)
    finally:
        check(k.PssFreeSnapshot, process, snapshot)


def _endpoint(ws, handle):
    addr, size = c.create_string_buffer(128), c.c_int(128)
    if not handle or ws.getsockname(_P(handle), addr, c.byref(size)) or size.value!=16:
        return None
    family, port, ip = struct.unpack_from('<H2s4s',addr)
    if family!=socket.AF_INET or ip!=_GROUP[4:]:
        return None
    kind, n = c.c_int(), c.c_int(4)
    if (ws.getsockopt(_P(handle), socket.SOL_SOCKET, socket.SO_TYPE, c.byref(kind), c.byref(n))
            or kind.value!=socket.SOCK_DGRAM):
        return None
    return int.from_bytes(port,'big')


def _membership(ws, handle):
    # ws2tcpip.h getipv4sourcefilter with space for one source.
    info = c.create_string_buffer(_GROUP+struct.pack('<III',0,1,0),20)
    returned = _D()
    rc = ws.WSAIoctl(_P(handle),_D(0x8004747c),info,20,info,20,c.byref(returned),None,None)
    if rc:
        raise c.WinError(ws.WSAGetLastError())
    return struct.unpack_from('<II',info,8)


def _find():
    handles = _handles()
    ws = c.WinDLL('ws2_32')
    rows = [(port,fd) for fd in handles if (port:=_endpoint(ws,fd)) is not None]
    return ws, rows


_TOKEN = '_ct_loopback_membership_v1'


def _suspended():
    return getattr(sys,_TOKEN,None) is not None


def _get(ws, fd):
    try:
        state = _membership(ws,fd)
    except OSError as exc:
        # WSAEINVAL is also returned for invalid queries. Treat it as a
        # successful leave only following a verified transition on this socket.
        if exc.winerror==10022:
            return None
        raise
    if state!=(1,0):
        raise RuntimeError('Unexpected source filter')
    return True


def _pair(rows):
    if sorted(p for p,_ in rows)!=[5454,6666]:
        raise RuntimeError('Expected unique Live Link loopback sockets only')
    return tuple(dict(rows)[p] for p in (5454,6666))


def _probe():
    from pathlib import Path
    from . import Menu, _core
    if (Path(sys.executable).resolve()!=(_core.install_root()/'cascadeur.exe').resolve()
            or sys.platform!='win32'):
        raise RuntimeError('Only in this Cascadeur installation')
    from PySide6.QtGui import QGuiApplication
    if QGuiApplication.applicationVersion()!='2026.2.0.16863':
        raise RuntimeError('Unverified Cascadeur build')
    action, = [item for item in Menu._live() if item['id']=='View.Live Link (Start UE connection)']
    ws, rows = _find()
    pair = _pair(rows)
    if _get(ws,pair[0]) is not None:
        raise RuntimeError('Unexpected group membership on port 5454')
    joined = _get(ws,pair[1])
    if joined is None and getattr(sys,_TOKEN,None)==pair:
        joined = False
    return ws, pair, dict(pid=os.getpid(),ports=[5454,6666],group='230.0.0.1',
                          interface='127.0.0.1',joined=joined,checked=action['checked'])


def status():
    """True = joined, False = our verified leave, None = not established."""
    return _probe()[2]


def _guard(result, pair, enable, previous, expected_pid, receiver_removed, confirm):
    if (confirm is not True or receiver_removed is not True or type(enable)!=bool
            or type(expected_pid)!=int or result['pid']!=expected_pid or result['checked'] is not False):
        raise RuntimeError('Confirm the same PID, unlink all roots, close the panel and remove the UE source')
    if enable and (previous!=pair or result['joined'] is not False):
        raise RuntimeError('No matching suspended membership')
    if not enable and result['joined'] is not True:
        raise RuntimeError('No verified active membership')


def _change(ws, fd, enable):
    option = socket.IP_ADD_MEMBERSHIP if enable else socket.IP_DROP_MEMBERSHIP
    if ws.setsockopt(_P(fd),socket.IPPROTO_IP,option,_GROUP,len(_GROUP)):
        raise c.WinError(ws.WSAGetLastError())


def set_joined(enable, *, expected_pid, receiver_removed=False, confirm=False):
    """Experimental. Disconnect UE first. Suspend discovery or restore our own suspension.

    Only the existing IPv4 group membership changes. Both UDP ports remain bound.
    Confirm results independently with netsh and Get-NetUDPEndpoint. Never retry
    an uncertain mutation without checking the current state.
    """
    if (confirm is not True or receiver_removed is not True or type(enable)!=bool
            or type(expected_pid)!=int or os.getpid()!=expected_pid):
        raise RuntimeError('Confirm the current PID and receiver removal explicitly')
    from . import Timeline, LiveLinkPlayback, _host
    if Timeline.playback()['playing'] or LiveLinkPlayback.status()['active'] or _host.dialog():
        raise RuntimeError('Stop previews and dismiss dialogs first')
    ws,pair,result = _probe()
    _guard(result,pair,enable,getattr(sys,_TOKEN,None),expected_pid,receiver_removed,confirm)
    if (_endpoint(ws,pair[0])!=5454 or _endpoint(ws,pair[1])!=6666 or
            _get(ws,pair[1])!=(None if enable else True)):
        raise RuntimeError('Live Link endpoints changed')
    _change(ws,pair[1],enable)
    setattr(sys,_TOKEN,None if enable else pair)
    _,again,after = _probe()
    if again!=pair or after['joined'] is not enable:
        raise RuntimeError('Unconfirmed change, check socket state and OS memberships')
    return after

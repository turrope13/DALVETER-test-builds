#!/usr/bin/env python3
"""Warm Gradle's allowed egress via IP-isolated CONNECT, no host listeners/firewall edits."""
import fcntl
import ipaddress
import os
from pathlib import Path
import re
import select
import socket
import socketserver
import struct
import subprocess as sp
import sys
import threading

HOSTS = frozenset({
    b"dl.google.com", b"maven.google.com", b"repo.maven.apache.org",
    b"plugins.gradle.org", b"plugins-artifacts.gradle.org",
    b"maven-central.storage-download.googleapis.com",
})
PY = "/usr/bin/python3"
THIS = str(Path(__file__).absolute())
SETPRIV = "/usr/bin/setpriv"
SAFE = {"PATH":"/usr/bin:/usr/sbin:/bin", "LC_ALL":"C.UTF-8"}

class Gate(ValueError):
    pass

def need(ok):
    if not ok: raise Gate("LINT_WARM_NETWORK_BLOCKED")

def target(stream):
    line=stream.readline(512)
    name=re.fullmatch(rb"CONNECT ([a-z0-9.-]+):443 HTTP/1\.[01]\r\n",line)
    need(name and name[1] in HOSTS)
    total=len(line)
    for _ in range(32):
        h=stream.readline(8192)
        total+=len(h)
        need(h.endswith(b"\r\n") and total<=16384)
        if h==b"\r\n": return name[1]
    raise Gate("CONNECT_HEADERS_REJECTED")

def public(addr):
    p=ipaddress.ip_address(addr)
    if getattr(p,"ipv4_mapped",None) is not None: p=p.ipv4_mapped
    return p.is_global and not p.is_multicast and not p.is_reserved

def dial(host):
    need(host in HOSTS)
    values=socket.getaddrinfo(host.decode("ascii"),443,type=socket.SOCK_STREAM,proto=socket.IPPROTO_TCP)
    for family,kind,proto,_,endpoint in values[:12]:
        if not public(endpoint[0]): continue
        s=socket.socket(family,kind,proto)
        try:
            s.settimeout(4)
            s.connect(endpoint)
            return s
        except OSError:
            s.close()
    raise Gate("OFFICIAL_CONNECT_UNAVAILABLE")

class Retired(Gate):
    pass

def emit(channel,data):
    need(channel.send(data)==len(data))

class Broker:
    def __init__(self,channel):
        self.channel=channel
        self.serial=0

    def once(self):
        data,_,flags,_=self.channel.recvmsg(192)
        if not data or flags&(socket.MSG_TRUNC|socket.MSG_CTRUNC): return False
        self.serial+=1
        tag=("%016x"%self.serial).encode("ascii")
        if data==b"SEAL "+tag:
            emit(self.channel,b"SEALED "+tag)
            return False
        pieces=data.split(b" ")
        if len(pieces)!=3 or pieces[0]!=b"CONNECT" or pieces[1]!=tag or pieces[2] not in HOSTS:
            return False
        host=pieces[2]
        try:
            s=dial(host)
        except (OSError,Gate):
            emit(self.channel,b"NO "+tag+b" "+host)
            return False
        with s:
            payload=b"OK "+tag+b" "+host
            need(socket.send_fds(self.channel,[payload],[s.fileno()])==len(payload))
        return True

class Session:
    def __init__(self,channel):
        self.channel=channel
        self.serial=0
        self.state="OPEN"
        self.guard=threading.Lock()

    def retire(self):
        self.state="RETIRED"
        try:
            self.channel.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.channel.close()
        raise Retired("LINT_WARM_CHANNEL_RETIRED")

    def exchange(self, verb,host):
        descriptors=[]
        self.serial+=1
        try:
            tag=("%016x"%self.serial).encode("ascii")
            request=verb+b" "+tag+(b" "+host if host else b"")
            emit(self.channel,request)
            reply,descriptors,flags,_=socket.recv_fds(self.channel,192,2,socket.MSG_CMSG_CLOEXEC)
            need(not flags&(socket.MSG_TRUNC|socket.MSG_CTRUNC))
            if host:
                need(reply==b"OK "+tag+b" "+host and len(descriptors)==1)
                fd=descriptors[0]
                os.set_inheritable(fd,False)
                result=socket.socket(fileno=fd)
                descriptors.clear()  # result now owns the FD.
                return result
            need(reply==b"SEALED "+tag and not descriptors)
        except Exception:
            self.retire()
        finally:
            for fd in descriptors: os.close(fd)

    def connect(self,host):
        need(host in HOSTS)  # Denied front requests never enter the broker.
        with self.guard:
            if self.state=="RETIRED": raise Retired("LINT_WARM_CHANNEL_RETIRED")
            need(self.state=="OPEN")
            return self.exchange(b"CONNECT",host)

    def finish(self):
        if not self.guard.acquire(blocking=False): self.retire()
        try:
            if self.state=="RETIRED": raise Retired("LINT_WARM_CHANNEL_RETIRED")
            need(self.state=="OPEN")
            self.exchange(b"SEAL",b"")
            self.state="SEALED"
            self.channel.close()
        finally:
            self.guard.release()

def pipe(left,right):
    for s in (left,right): s.settimeout(15)
    while True:
        ready,_,_=select.select([left,right],[],[],120)
        if not ready: return
        for s in ready:
            data=s.recv(65536)
            if not data: return
            (right if s is left else left).sendall(data)

def serve_front(fd):
    with socket.socket(fileno=fd) as channel:
        channel.settimeout(60)
        state=Session(channel)
        class Handler(socketserver.StreamRequestHandler):
            rbufsize=0
            def handle(self):
                self.connection.settimeout(10)
                host=target(self.rfile)
                try:
                    upstream=state.connect(host)
                except Retired:
                    # Terminate the whole front, not just this HTTP handler.
                    # The supervisor requires a fresh seal even after Gradle 0.
                    os._exit(2)
                with upstream:
                    self.wfile.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
                    pipe(self.connection,upstream)
        class Server(socketserver.ThreadingTCPServer):
            daemon_threads=True
            def handle_error(self,*_): pass
        with Server(("127.0.0.1",0),Handler) as server:
            thread=threading.Thread(target=server.serve_forever,daemon=True)
            thread.start()
            try:
                print(server.server_address[1],flush=True)
                need(sys.stdin.buffer.readline(16)==b"SEAL\n")
                # No wait on a pending exchange; it makes this preflight ambiguous.
                channel.settimeout(3)
                state.finish()
                print("SEALED",flush=True)
            finally:
                server.shutdown()

def local_worker_round_trip():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1",0))
        listener.listen(1)
        listener.settimeout(2)
        with socket.create_connection(listener.getsockname(),timeout=2) as caller:
            caller.sendall(b"worker")
            accepted,_=listener.accept()
            with accepted:
                accepted.settimeout(2)
                need(accepted.recv(32)==b"worker")
                accepted.sendall(b"ok")
                need(caller.recv(32)==b"ok")

def net_fixture(host_namespace,host_port):
    need(os.readlink("/proc/self/ns/net")!=host_namespace)
    devices=Path("/proc/net/dev").read_text().splitlines()[2:]
    need([line.split(":",1)[0].strip() for line in devices] == ["lo"])
    need(not Path("/proc/net/route").read_text().splitlines()[1:])
    v6=Path("/proc/net/ipv6_route")
    need(not v6.exists() or all(line.split()[-1]=="lo" for line in v6.read_text().splitlines()))
    # Linux ifreq flags for the standard x86_64 runner architecture. Allows
    # a real isolated fixture using user/ns capabilities without ip netlink.
    with socket.socket() as s:
        ifreq=struct.pack("16sH22x",b"lo",0)
        flags=struct.unpack_from("H",fcntl.ioctl(s,0x8913,ifreq),16)[0]
        fcntl.ioctl(s,0x8914,struct.pack("16sH22x",b"lo",flags|1))
    # Prove the host TCP namespace is not reachable even on the same address.
    with socket.socket() as s:
        s.settimeout(1)
        need(s.connect_ex(("127.0.0.1",host_port))!=0)
    with socket.socket() as s:
        s.bind(("127.0.0.1",host_port))
    local_worker_round_trip()

def unpriv(uid,gid):
    need(uid>=1000 and gid>0)
    return (SETPRIV,"--reuid",str(uid),"--regid",str(gid),"--init-groups","--no-new-privs")

def stop(p):
    if p.poll() is None:
        p.terminate()
        try: p.wait(timeout=2)
        except sp.TimeoutExpired:
            p.kill()
            p.wait(timeout=2)

def isolate(fd,owner,group,hostns,port,command):
    net_fixture(hostns,port)
    print("DV_WARM_STAGE_NETNS_OK",flush=True)
    # Start an unprivileged listener in the new network and PID scopes. The
    # already-connected anonymous broker channel goes only to that front.
    proxy=sp.Popen([*unpriv(owner,group),PY,"-I",THIS,"front",str(fd)],env=SAFE,
                   stdin=sp.PIPE,stdout=sp.PIPE,stderr=sp.DEVNULL,pass_fds=(fd,))
    os.close(fd)
    try:
        need(bool(select.select([proxy.stdout],[],[],10)[0]))
        line=proxy.stdout.readline(8)
        need(re.fullmatch(rb"[0-9]{1,5}\n",line) and 1024<=int(line)<=65535)
        p=int(line)
        print("DV_WARM_STAGE_FRONT_OK",flush=True)
        launch=[]
        count=0
        for arg in command:
            if arg in ("-Dhttps.proxyPort=__DV_PORT__","-Dhttp.proxyPort=__DV_PORT__"):
                arg=arg.replace("__DV_PORT__",str(p));count+=1
            launch.append(arg)
        need(count==2)
        # Python closes all unlisted fds, including the front's pipe. No host
        # channel or privileges reach the Gradle client, daemon or workers.
        os.umask(0o022)
        return supervise(proxy,launch)
    finally:
        stop(proxy)

def supervise(proxy,launch):
    print("DV_WARM_STAGE_GRADLE_ATTEMPT",flush=True)
    worker=sp.Popen(launch,env=SAFE,close_fds=True)
    try:
        import time
        while worker.poll() is None:
            need(proxy.poll() is None)
            time.sleep(.05)
        if worker.returncode != 0: return worker.returncode
        print("DV_WARM_STAGE_GRADLE_ZERO",flush=True)
        need(proxy.poll() is None)
        proxy.stdin.write(b"SEAL\n")
        proxy.stdin.flush()
        need(bool(select.select([proxy.stdout],[],[],5)[0]))
        need(proxy.stdout.readline(8)==b"SEALED\n" and proxy.wait(timeout=4)==0)
        print("DV_WARM_STAGE_SEAL_OK",flush=True)
        return 0
    finally:
        stop(worker)

def launch(owner,group,command):
    need(os.geteuid()==0 and int(os.environ.get("SUDO_UID","-1"))==owner and int(os.environ.get("SUDO_GID","-1"))==group)
    print("DV_WARM_STAGE_LAUNCH",flush=True)
    hostns=os.readlink("/proc/self/ns/net")
    broker,front=socket.socketpair(socket.AF_UNIX,socket.SOCK_SEQPACKET)
    with socket.socket() as canary, broker, front:
        canary.bind(("127.0.0.1",0))
        canary.listen(1)
        upstream=sp.Popen([*unpriv(owner,group),PY,"-I",THIS,"broker",str(broker.fileno())],
                          env=SAFE,stderr=sp.DEVNULL,pass_fds=(broker.fileno(),))
        broker.close()
        try:
            return sp.run(["/usr/bin/unshare","--net","--pid","--fork","--kill-child=KILL","--",
                           PY,"-I",THIS,"isolate",str(front.fileno()),str(owner),str(group),hostns,
                           str(canary.getsockname()[1]),*command],env=SAFE,
                          pass_fds=(front.fileno(),)).returncode
        finally:
            stop(upstream)

def main(args):
    match args:
        case ["front",fd]:
            serve_front(int(fd))
        case ["broker",fd]:
            with socket.socket(fileno=int(fd)) as channel:
                state=Broker(channel)
                while state.once(): pass
        case ["isolate",fd,owner,group,hostns,port,*command]:
            return isolate(int(fd),int(owner),int(group),hostns,int(port),command)
        case ["launch",owner,group,*command]:
            return launch(int(owner),int(group),command)
        case _:
            raise Gate("LINT_WARM_NETWORK_BLOCKED")

if __name__=="__main__":
    try:
        rc=main(sys.argv[1:])
    except Exception:
        print("lint_warm_network=BLOCKED",file=sys.stderr)
        rc=2
    raise SystemExit(rc)

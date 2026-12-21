#!/usr/bin/env python3
"""Linux regression: host localhost denial, own worker and allowed broker FD across netns.

The mock broker connects only a synthetic socketpair. No external traffic or Gradle.
Run this separately from CI as an unprivileged user with Linux user namespaces enabled.
"""
import os
from pathlib import Path
import socket
import subprocess as sp
import sys
import threading
from unittest.mock import patch
import lint_warm_bridge as bridge

def main():
    source=Path(bridge.__file__).read_text()
    broker,front=socket.socketpair(socket.AF_UNIX,socket.SOCK_SEQPACKET)
    endpoint,peer=socket.socketpair()
    with socket.socket() as canary, broker, front, endpoint, peer:
        canary.bind(("127.0.0.1",0))
        canary.listen(1)
        canary.settimeout(0.3)
        ns=os.readlink("/proc/self/ns/net")
        port=canary.getsockname()[1]
        fd=front.fileno()
        child=source.split('if __name__=="__main__":')[0] + f"""
net_fixture({ns!r},{port})
fd={fd}
p=sp.Popen([sys.executable,'-I','-c',""" + repr(
    source.split('if __name__=="__main__":')[0]+f"\nserve_front({fd})\n") + f"""],
          stdin=sp.PIPE,pass_fds=(fd,),stdout=sp.PIPE)
os.close(fd)
try:
    proxy_port=int(p.stdout.readline(8))
    # Disallowed host never reaches the host broker from the complete front.
    with socket.create_connection(('127.0.0.1',proxy_port),2) as s:
        s.sendall(b'CONNECT 127.0.0.1:443 HTTP/1.1\\r\\n\\r\\n')
        assert not s.recv(64)
    with socket.create_connection(('127.0.0.1',proxy_port),2) as s:
        s.sendall(b'CONNECT dl.google.com:443 HTTP/1.1\\r\\n\\r\\n')
        reply=s.makefile('rb',buffering=0)
        assert reply.readline()==b'HTTP/1.1 200 Connection established\\r\\n'
        assert reply.readline()==b'\\r\\n'
        s.sendall(b'INSIDE')
        assert reply.read(7)==b'OUTSIDE'
    p.stdin.write(b'SEAL\\n'); p.stdin.flush()
    assert p.stdout.readline(8)==b'SEALED\\n'
    assert p.wait(timeout=4)==0
finally:
    stop(p)
"""
        prefix="__file__='/synthetic/lint_warm_bridge.py'\n"
        child=child.replace("'-I','-c',","'-I','-c',"+repr(prefix)+" + ",1)
        def mock_target(host):
            if host!=b'dl.google.com': raise AssertionError("incorrect host")
            return endpoint.dup()
        def outside():
            state=bridge.Broker(broker)
            assert state.once()
            peer.settimeout(3)
            assert peer.recv(6)==b'INSIDE'
            peer.sendall(b'OUTSIDE')
            assert not state.once()
        with patch.object(bridge,"dial",side_effect=mock_target) as dial:
            task=threading.Thread(target=outside,daemon=True); task.start()
            r=sp.run(["unshare","--user","--map-root-user","--net",sys.executable,
                      "-I","-c",prefix+child],pass_fds=(fd,),timeout=12)
            if r.returncode: return r.returncode
            task.join(2)
            assert not task.is_alive()
            dial.assert_called_once_with(b'dl.google.com')
        try:
            canary.accept()
        except TimeoutError:
            pass
        else:
            raise AssertionError("host canary saw isolated namespace traffic")
    print("SYNTHETIC_LINUX_NETNS_HOST_DENIAL_WORKER_AND_BROKER_PASS")
    return 0

if __name__=="__main__":
    raise SystemExit(main())

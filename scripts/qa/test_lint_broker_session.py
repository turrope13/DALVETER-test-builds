from unittest import TestCase, main
from unittest.mock import patch
import os, socket, subprocess, sys, threading
import lint_warm_bridge as w

class Session(TestCase):
    def pair(self):
        a,b=socket.socketpair(socket.AF_UNIX,socket.SOCK_SEQPACKET)
        self.addCleanup(a.close); self.addCleanup(b.close)
        return a,b

    def test_completed_and_sealed_session(self):
        a,b=self.pair()
        target,peer=socket.socketpair()
        with target,peer:
            s=w.Session(a)
            def broker():
                while state.once(): pass
            state=w.Broker(b)
            with patch.object(w,"dial",return_value=target.dup()):
                th=threading.Thread(target=broker); th.start()
                try:
                    with s.connect(b'dl.google.com') as fd:
                        fd.sendall(b'MATCHED')
                        self.assertEqual(peer.recv(16),b'MATCHED')
                        self.assertFalse(os.get_inheritable(fd.fileno()))
                    s.finish()
                    self.assertEqual(s.state,"SEALED")
                    self.assertEqual(a.fileno(),-1)
                finally:
                    a.close()
                    th.join(1)
                    self.assertFalse(th.is_alive())

    def test_timeout_is_terminal_and_rejects_all_later_work(self):
        a,b=self.pair()
        a.settimeout(.03)
        s=w.Session(a)
        with self.assertRaises(w.Retired): s.connect(b'dl.google.com')
        self.assertEqual(s.state,"RETIRED")
        self.assertEqual(a.fileno(),-1)
        self.assertEqual(b.recv(192),b'CONNECT 0000000000000001 dl.google.com')
        self.assertEqual(b.recv(192),b'')
        with self.assertRaises(w.Retired): s.connect(b'repo.maven.apache.org')
        with self.assertRaises(w.Retired): s.finish()

    def test_malformed_and_ambiguous_responses_retire(self):
        samples=(b'OK',b'OK 0000000000000002 dl.google.com',
                 b'OK 0000000000000001 maven.google.com',b'NO 0000000000000001 dl.google.com',
                 b'OK 0000000000000001 dl.google.com',b'x'*300)
        for response in samples:
            with self.subTest(response=response):
                a,b=self.pair()
                a.settimeout(1); b.settimeout(1)
                s=w.Session(a)
                def respond():
                    b.recv(192); b.send(response)
                th=threading.Thread(target=respond); th.start()
                try:
                    with self.assertRaises(w.Retired): s.connect(b'dl.google.com')
                    self.assertEqual(s.state,"RETIRED")
                    self.assertEqual(a.fileno(),-1)
                finally:
                    b.close(); th.join(1)

    def test_warm_cannot_succeed_without_explicit_seal(self):
        for reply,expected in (('SEALED',0),('MALFORMED',None),('',None)):
            with self.subTest(reply=reply):
                code='import sys\nassert sys.stdin.readline()=="SEAL\\n"\n'
                if reply: code+=f'print({reply!r},flush=True)\n'
                proxy=subprocess.Popen([sys.executable,'-I','-c',code],
                                       stdin=subprocess.PIPE,stdout=subprocess.PIPE)
                try:
                    build=[sys.executable,'-I','-c','raise SystemExit(0)']
                    if expected is None:
                        with self.assertRaises(w.Gate): w.supervise(proxy,build)
                    else:
                        self.assertEqual(w.supervise(proxy,build),expected)
                finally:
                    w.stop(proxy)
                    proxy.stdin.close();proxy.stdout.close()
        proxy=subprocess.Popen([sys.executable,'-I','-c','raise SystemExit(2)'],
                               stdin=subprocess.PIPE,stdout=subprocess.PIPE)
        try:
            proxy.wait(timeout=2)
            with self.assertRaises(w.Gate):
                w.supervise(proxy,[sys.executable,'-I','-c','raise SystemExit(0)'])
        finally:
            w.stop(proxy);proxy.stdin.close();proxy.stdout.close()

    def test_cannot_seal_while_an_exchange_is_pending(self):
        a,b=self.pair()
        s=w.Session(a)
        with s.guard:
            with self.assertRaises(w.Retired): s.finish()
            self.assertEqual(s.state,"RETIRED")
        self.assertEqual(b.recv(192),b"")

if __name__=="__main__":
    main()

from unittest import TestCase, main
from unittest.mock import patch
import io, os, socket, threading
import lint_warm_bridge as w

class Bridge(TestCase):
    def test_strict_connect(self):
        def body(line,heads=b'Host: approved\r\n\r\n'):
            return io.BytesIO(line+b'\r\n'+heads)
        for host in sorted(w.HOSTS):
            self.assertEqual(w.target(body(b'CONNECT '+host+b':443 HTTP/1.1')),host)
        for line in (b'GET dl.google.com:443 HTTP/1.1',b'CONNECT 127.0.0.1:443 HTTP/1.1',
                     b'CONNECT dl.google.com:80 HTTP/1.1',b'CONNECT dl.google.com.:443 HTTP/1.1',
                     b'CONNECT dl.google.com/../other:443 HTTP/1.1',b'CONNECT maven.google.com:443  HTTP/1.1',
                     b'CONNECT dl.google.com:443 HTTP/2',b'CONNECT user@dl.google.com:443 HTTP/1.1',
                     b'CONNECT dl.google.com:443 HTTP/1.1 extra',b'CONNECT dl.google.com.evil:443 HTTP/1.1'):
            with self.subTest(line=line),self.assertRaises(w.Gate):w.target(body(line))
        for heads in (b'', b'x: '+b'a'*11000+b'\r\n\r\n', b'x: a\r\n'*40+b'\r\n'):
            with self.assertRaises(w.Gate):w.target(body(b'CONNECT dl.google.com:443 HTTP/1.1',heads))

    def test_no_private_destinations(self):
        for addr in ('127.0.0.1','169.254.169.254','10.0.0.1','::1','fe80::1','::ffff:127.0.0.1','224.0.0.1'):
            self.assertFalse(w.public(addr))
        for addr in ('8.8.8.8','2001:4860:4860::8888'):
            self.assertTrue(w.public(addr))

    def test_broker_rejects_bad_envelopes_before_dial(self):
        for req in (b'nobody.invalid',b'CONNECT 0000000000000002 dl.google.com',
                    b'CONNECT 0000000000000001 dl.google.com:443',
                    b'CONNECT 0000000000000001 10.10.0.1',b'x'*256):
            with self.subTest(req=req):
                broker,front=socket.socketpair(socket.AF_UNIX,socket.SOCK_SEQPACKET)
                with broker,front,patch.object(w,"dial") as dial:
                    front.send(req)
                    self.assertFalse(w.Broker(broker).once())
                    dial.assert_not_called()

    def test_ephemeral_loopback_for_client_and_worker(self):
        w.local_worker_round_trip()

if __name__=="__main__":
    main()

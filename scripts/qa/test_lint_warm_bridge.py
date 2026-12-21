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

    def test_descriptor_channel_accepts_only_positive_approved_target(self):
        broker,front=socket.socketpair(socket.AF_UNIX,socket.SOCK_SEQPACKET)
        target,peer=socket.socketpair()
        with broker,front,target,peer:
            def connector(host):
                self.assertEqual(host,b'dl.google.com')
                return target.dup()
            with patch.object(w,"dial",side_effect=connector) as dial:
                for data in (b'nobody.invalid',b'dl.google.com:443',b'10.10.0.1',b'x'*256):
                    t=threading.Thread(target=w.broker_once,args=(broker,));t.start()
                    front.send(data)
                    ans,fds,_,_=socket.recv_fds(front,16,2)
                    t.join(1)
                    self.assertFalse(t.is_alive())
                    self.assertEqual((ans,fds),(b'NO',[]))
                dial.assert_not_called()
                t=threading.Thread(target=w.broker_once,args=(broker,));t.start()
                with w.take_socket(front,b'dl.google.com') as received:
                    received.sendall(b'SYNTHETIC_TUNNEL')
                    self.assertEqual(peer.recv(16),b'SYNTHETIC_TUNNEL')
                    self.assertFalse(os.get_inheritable(received.fileno()))
                t.join(1)
                self.assertFalse(t.is_alive())
                dial.assert_called_once_with(b'dl.google.com')

    def test_ephemeral_loopback_for_client_and_worker(self):
        w.local_worker_round_trip()

if __name__=="__main__":
    main()

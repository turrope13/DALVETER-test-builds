"""Synthetic, dependency-free controller tests; reads no real data, runs no Gradle."""
import hashlib
import io
from email.message import Message
from unittest import TestCase, main

import fetch_sdk_bodies as sdk
import runtime_controller as ctl

class Tests(TestCase):
    def test_sdk_accept(self):
        self.body()

    def body(self, data=b'abcdef', size=6, pin=None, code=200, url='pinned', until=None, lengths=('6',), enc=None, transfer=None):
        class Response(io.BytesIO):
            def geturl(self):
                return url
        r=Response(data)
        r.status=code
        r.headers=Message()
        for length in lengths:
            r.headers.add_header('Content-Length',length)
        if enc:
            r.headers.add_header('Content-Encoding',enc)
        if transfer:
            r.headers.add_header('Transfer-Encoding',transfer)
        out=io.BytesIO()
        sdk.copy_checked(r,out,'pinned',size,pin or hashlib.sha512(b'abcdef').hexdigest(),
                         until if until is not None else float('inf'))
        self.assertEqual(out.getvalue(),data)

    def test_sdk_rejected(self):
        for kwargs in (dict(data=b'abc'),dict(data=b'abcdefg'),dict(data=b'abcdeg'),dict(pin='0'*128),
                       dict(code=302),dict(code=206),dict(code=401),dict(url='other'),dict(until=0),
                       dict(lengths=()),dict(lengths=('6','6')),dict(lengths=('66',)),
                       dict(enc='gzip'),dict(transfer='chunked')):
            with self.subTest(kwargs=kwargs), self.assertRaises(sdk.Stop): self.body(**kwargs)
        with self.assertRaises(sdk.Stop): sdk.NoRedirect().redirect_request(None)

    def test_resources(self):
        gib=1024**3
        both=[(10*gib,100000)]*2
        self.assertEqual(ctl.check_resources("warm",both,5*gib,1200),930)
        self.assertEqual(ctl.check_resources("runtime",both,5*gib,900),630)
        for args in (("warm",[],6*gib,1800),("warm",both,6*gib,1100),("runtime",both,5*gib-1,900),
                     ("runtime",both,5*gib,479),("runtime",[(5*gib-1,100000)]*2,5*gib,900),
                     ("runtime",[(5*gib,49999)]*2,5*gib,900),("bad",both,5*gib,900)):
            with self.subTest(args=args), self.assertRaises(ctl.Stop): ctl.check_resources(*args)

    def test_runtime_markers(self):
        b=b'DV_RUNTIME_V1_BEGIN\n'; ok=b'DV_RUNTIME_V1_END_OK\n'; bad=b'DV_RUNTIME_V1_END_FAILED\n'
        for stream,code in [(b+ok,0),(b+bad,1),(b+b'some private text\n'+bad,1)]:
            ctl.scan_markers(io.BytesIO(stream),code)
        for raw,code in [(b'',0),(ok,0),(b,0),(b+ok,1),(b+bad,0),(ok+b,0),
                         (b+b+ok,0),(b+ok+ok,0),(b+b'DV_RUNTIME_V1_FAKE\n',0),(b+ok,124),
                         (b+b'x'*(1024*1024+1)+ok,0)]:
            with self.subTest(code=code), self.assertRaises(ctl.Stop): ctl.scan_markers(io.BytesIO(raw),code)

    def test_result_gates_and_exact_argv(self):
        gates=dict.fromkeys(ctl.GATES,"success")
        self.assertEqual(ctl.manifest(gates,ctl.ARGV,1)['gradle_exit'],1)
        for gate in ctl.GATES:
            for v in ("failure","skipped","cancelled",None):
                with self.subTest(gate=gate,v=v), self.assertRaises(ctl.Stop):
                    ctl.manifest({**gates,gate:v},ctl.ARGV,0)
        for args in [ctl.ARGV+["--test-dry-run"],ctl.ARGV+["--tests","*"],ctl.ARGV[:-1],list(reversed(ctl.ARGV))]:
            with self.subTest(args=args), self.assertRaises(ctl.Stop): ctl.manifest(gates,args,0)
        for code in (-1,2,124,True):
            with self.subTest(code=code), self.assertRaises(ctl.Stop): ctl.manifest(gates,ctl.ARGV,code)

if __name__=="__main__":
    main()

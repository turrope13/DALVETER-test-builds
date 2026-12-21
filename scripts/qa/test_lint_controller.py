from io import BytesIO
from unittest import TestCase, main

import lint_controller as ctl

class Controller(TestCase):
    def test_exact_arguments(self):
        for mode,options in ctl.EXACT.items():
            ctl.audit_argv(mode,"\n".join(options)+"\n")
            for bad in (options+("--continue",),options[:-1],tuple(reversed(options))):
                with self.assertRaises(ctl.Stop): ctl.audit_argv(mode,"\n".join(bad)+"\n")
        with self.assertRaises(ctl.Stop): ctl.audit_argv("offline","")

    def test_sanitized_stdout_is_not_proof(self):
        b=b'DV_LINT_REPORT_BEGIN\nDV_LINT_REPORT_OK\nDV_LINT_FINAL_BEGIN\n'
        ok=b'DV_LINT_FINAL_OK\n'
        failed=b'DV_LINT_FINAL_PRODUCT_ERRORS\n'
        done=b'DV_LINT_ANALYZE_OK\n'
        for raw,code in [(done+b+ok,0),(done+b+failed,1),(done+b+b'private\n'+failed,1)]:
            ctl.markers(BytesIO(raw),code)
        for raw,code in [(b"",0),(b+ok,0),(done+ok,0),(done+b,0),(done+b+ok,1),
                         (done+b+failed,0),(done+b+b'DV_LINT_FINAL_UNPROVEN_FAILURE\n',1),(done+ok+b,0),(done+b+ok+ok,0),(done+b+ok,2),
                         (done+b+b'DV_LINT_FABRICATED\n'+ok,0),
                         (done+b+b'x'*(1024*1024+1)+ok,0)]:
            with self.assertRaises(ctl.Stop): ctl.markers(BytesIO(raw),code)

    def test_resources(self):
        gib=1024**3
        both=[(10*gib,100000)]*2
        self.assertEqual(ctl.resources(both,5*gib,900),630)
        for stats,mem,left in [(both,5*gib,499),(both,5*gib-1,900),([(10*gib,99999)]*2,5*gib,900),
                              ([(10*gib-1,100000)]*2,5*gib,900),([],5*gib,900)]:
            with self.assertRaises(ctl.Stop): ctl.resources(stats,mem,left)

if __name__ == "__main__":
    main()

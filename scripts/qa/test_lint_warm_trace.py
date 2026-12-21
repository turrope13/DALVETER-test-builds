from io import BytesIO
from unittest import TestCase, main
import lint_warm_trace as w

PRODUCER=b"> Task :app:processDebugResources"
HELPER=b"> Task :app:dalveterPrepareLintDebug"

def fixture(stages=None, rows=(PRODUCER,HELPER), code=0, extra=b''):
    raw=[]
    for s in w.STAGES if stages is None else stages:
        raw.append(w.PREFIX+s)
        if s==b'GRAPH_OK': raw.extend(rows)
    return w.classify(BytesIO(b'\n'.join(raw)+b'\n'+extra),code)

class Trace(TestCase):
    def test_exact_prerequisites_are_not_an_offline_lint_result(self):
        got=fixture()
        self.assertEqual((got['state'],got['reason']),('READY','EXACT_PREREQUISITES_READY'))
        self.assertNotIn('private',str(got))

    def test_every_stage_required_including_producers_and_seal(self):
        for i in range(len(w.STAGES)):
            self.assertEqual(fixture(stages=w.STAGES[:i]+w.STAGES[i+1:])['state'],'BLOCKED',i)
        self.assertEqual(fixture(stages=w.STAGES+(b'SEAL_OK',))['state'],'BLOCKED')

    def test_old_dry_run_and_analysis_or_package_cannot_pass(self):
        for row in (b':app:compileDebugKotlin SKIPPED',b'> Task :app:lintAnalyzeDebug',
                    b'> Task :app:lintAnalyzeDebugAndroidTest',b'> Task :app:lintReportDebug',
                    b'> Task :app:lintDebug',b'> Task :app:assembleDebug',b'> Task :app:packageDebug',
                    b'> Task :app:bundleRelease', b'> Task :foo:produce', b'DV_LINT_FINAL_OK'):
            self.assertEqual(fixture(rows=(PRODUCER,row,HELPER))['state'],'BLOCKED',row)

    def test_real_producer_and_single_real_helper_required(self):
        for rows in [(HELPER,), (PRODUCER,), (PRODUCER+b' UP-TO-DATE',HELPER),
                     (PRODUCER,HELPER+b' SKIPPED'), (PRODUCER,HELPER,HELPER)]:
            self.assertEqual(fixture(rows=rows)['state'],'BLOCKED',rows)

    def test_nonzero_including_timeout_always_blocks(self):
        for rc in (1,2,124,137,255):
            self.assertEqual(fixture(code=rc)['state'],'BLOCKED')
        x=fixture(stages=w.STAGES[:10],code=1,extra=b'Cannot query the mapped value of provider(private) before task X has completed\n')
        self.assertEqual((x['last_proven'],x['hints']),('GRAPH_OK',['PROVIDER_ORDER']))
        self.assertNotIn('private',str(x))

    def test_malformed_private_data_cannot_be_receipt(self):
        for b in (b'a'*(1024*1024+1),b'\0',b'DV_WARM_STAGE_UNKNOWN\n',b'DV_WARM_INPUT_FAILURE 13 PRIVATE\n'):
            self.assertEqual(fixture(extra=b)['state'],'BLOCKED')
        self.assertEqual(fixture(extra=b'> Task :app:unexpected\n')['reason'],'UNEXPECTED_TASK_ROW')

if __name__=='__main__':
    main()

from io import BytesIO
from unittest import TestCase, main
import lint_warm_trace as w

def feed(marks=(), tasks=(), code=0, extra=b''):
    data=b''
    for m in marks:
        data+=b'DV_WARM_STAGE_'+m+b'\n'
        if m==b'INPUTS_OK':
            data+=b''.join(t+b' SKIPPED\n' for t in tasks)
    return w.classify(BytesIO(data+extra),code)

class Trace(TestCase):
    def test_exact_ready_requires_all_stages_and_tasks(self):
        for rc in (0,1,2,124):
            out=feed(w.STAGES,w.TASKS,rc)
            self.assertEqual(out['state'],'READY' if rc==0 else 'BLOCKED')
        for fixture in (w.TASKS[:-1],tuple(reversed(w.TASKS)),()):
            self.assertEqual(feed(w.STAGES,fixture)['reason'],'MISSING_OR_WRONG_DRY_RUN_TASKS')

    def test_duplicate_and_packaging_rows_rejected(self):
        self.assertEqual(feed(w.STAGES,(*w.TASKS,w.TASKS[0]))['reason'],'UNEXPECTED_DRY_RUN_ROWS')
        self.assertEqual(feed(w.STAGES,(*w.TASKS,b':app:packageDebug'))['reason'],'FORBIDDEN_DRY_RUN_TASK')

    def test_classifies_nonzero_without_overclaiming(self):
        got=feed(w.STAGES[:3],code=2)
        self.assertEqual((got['reason'],got['last_proven']),('WARM_EXIT_NONZERO','LAUNCH'))
        self.assertEqual(feed(w.STAGES[:7],code=1)['last_proven'], 'SETTINGS_BEGIN')
        self.assertEqual(feed(w.STAGES[:-1],code=2)['last_proven'], 'GRADLE_ZERO')
        self.assertEqual(feed(w.STAGES[:3],code=0)['reason'],'INCOMPLETE_WARM_TRACE')

    def test_unknown_duplicate_out_of_order_closes_gate(self):
        for items in ((b'BOGUS',),w.STAGES[:2]+(w.STAGES[1],),tuple(reversed(w.STAGES)),
                      w.STAGES[:3]+w.STAGES[4:]):
            self.assertEqual(feed(items,code=2)['reason'],'UNEXPECTED_WARM_TRACE')
        for extra in (b'a'*(1024*1024+1),b'\x00truncated'):
            self.assertEqual(feed((),code=2,extra=extra)['reason'],'TRACE_LIMIT_OR_INVALID_DATA')

    def test_sanitized_failure_shapes_are_classification_not_proof(self):
        extra=(b"Cannot query the mapped value of provider(foo) before task has completed; PRIVATE\n"
               b"/home/secret/path\n")
        out=feed(w.STAGES[:10],code=1,extra=extra)
        self.assertTrue('PROVIDER_ORDER' in out['hints'])
        self.assertNotIn('secret',str(out))
        self.assertNotIn('PRIVATE',str(out))
        self.assertEqual(feed(w.STAGES, w.TASKS,0,extra=extra)['hints'], [])

if __name__=="__main__":
    main()

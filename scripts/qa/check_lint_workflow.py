"""Static audit for the detached DALVETER Lint workflow. Does not launch Gradle."""
import hashlib
from pathlib import Path
import re
import shlex
import subprocess
import sys
import yaml

BRANCH="p0-lint-exact-05c03303-20261221-g-prereqs"
EXPECTED=("prepare","inputs","network","graph","prelint","runtime","post","verify")
PINS=("lint_controller.py","lint-graph.init.gradle","verify_lint_receipt.py","lint_warm_bridge.py","lint_warm_trace.py")

def validate(text,files):
    d=yaml.load(text,Loader=yaml.BaseLoader)
    assert d['on']=={'push':{'branches':[BRANCH]}} and d['permissions']=={}
    assert list(d['jobs'])==['lint']
    job=d['jobs']['lint']; steps=job['steps']
    assert job['runs-on']=='ubuntu-24.04' and job['timeout-minutes']=='55'
    assert job['if'].count("refs/heads/"+BRANCH)==2
    for s in ("event_name == 'push'", "repository_id == '1503109573'", "toJSON(github.event.repository.private) == 'false'",
              "toJSON(github.event.created) == 'true'", "toJSON(github.event.deleted) == 'false'",
              "toJSON(github.event.forced) == 'false'",
              "event.before == '"+"0"*40+"'", "event.after == github.sha", "workflow_sha == github.sha", "run_attempt == '1'"):
        assert s in job['if']
    assert tuple(s['id'] for s in steps)==EXPECTED
    assert all(s['shell']=='bash' and 'uses' not in s and len(s['run'])<=21000 for s in steps)
    run={s['id']:s['run'] for s in steps}
    scripts=0
    inlines=0
    for step in run.values():
        p=subprocess.run(['bash','-n'],input=step.encode(),capture_output=True,check=True)
        assert not p.stderr
        lines=step.splitlines()
        for i,l in enumerate(lines):
            for m in re.finditer(r"<<'([A-Z][A-Z_0-9]*)'",l):
                tag=m[1]
                if tag not in ("SH","DALVETER_PINS","PY"): continue
                body='\n'.join(lines[i+1:lines.index(tag,i+1)])+'\n'
                if tag == 'PY':
                    compile(body,'inline-py','exec');inlines+=1
                else:
                    p=subprocess.run(['bash','-n'],input=body.encode(),capture_output=True,check=True)
                    assert not p.stderr
                    scripts+=1
    assert scripts==3 and inlines==2,(scripts,inlines)
    assert not any(term in text for term in ('GITHUB_TOKEN','upload-artifact','actions/cache','testDebugUnitTest','workflow_dispatch'))
    assert run['network'].count('"$root/gradle-8.9/bin/gradle"')==2
    assert 'unshare --net --pid' in run['network']
    assert 'args+=(:app:dalveterPrepareLintDebug)' in run['network'] and 'args=(--offline "${args[@]}" :app:lintDebug)' in run['network']

    assert '/lint_warm_bridge.py" launch' in run['network']
    assert run['network'].count('__DV_PORT__')==2
    assert '__DV_PORT__' not in run['network'].split('args=(--offline "${args[@]}" :app:lintDebug)')[-1]
    assert 'iptables' not in text and 'ip6tables' not in text
    bridge=files['lint_warm_bridge.py']
    assert all(term in bridge for term in ('socket.SOCK_SEQPACKET','socket.send_fds','LINT_WARM_CHANNEL_RETIRED',
         'reply==b"OK "+tag+b" "+host','reply==b"SEALED "+tag','return supervise(proxy,launch)',
         'need(proxy.stdout.readline(8)==b"SEALED\\n" and proxy.wait(timeout=4)==0)'))

    assert 'DV_LINT_FINAL_PRODUCT_ERRORS' in files['lint-graph.init.gradle']
    assert 'DV_LINT_FINAL_UNPROVEN_FAILURE' in files['lint-graph.init.gradle']
    assert 'DV_LINT_FINAL_UNPROVEN_FAILURE' not in files['lint_controller.py']
    assert "AndroidLintWorkAction$Companion" in files['lint-graph.init.gradle']
    assert "abortOnError.get()" in files['lint-graph.init.gradle']
    assert "returnValueInputFile" in files['lint-graph.init.gradle']
    assert '"$P0/runlint" warm >"$P0/lint.warm.log" 2>&1 || rc=$?' in run['graph']
    assert 'lint_warm_trace.py" "$P0/lint.warm.log" "$rc"' in run['graph']
    assert 'limit=960' in run['network']
    assert steps[3]['timeout-minutes']=='19'
    assert 'lint.runtime.log' in run['runtime']
    assert 'DV_WARM_STAGE_GRAPH_OK' in files['lint-graph.init.gradle']
    graph=files['lint-graph.init.gradle']
    assert 'DV_WARM_STAGE_INPUTS_OK' in graph
    assert 'DV_WARM_STAGE_PRODUCERS_OK' in graph
    assert 't.taskDependencies.getDependencies(t)' in graph
    assert 'paths.toSet() != ((plan.producers.collect { it.path } + [warm]) as Set)' in graph
    assert 'paths.any { it in withheld }' in graph
    assert graph.count('inputs.files.files')==1
    assert graph.index('t.doLast {') < graph.index('DV_WARM_STAGE_PRODUCERS_OK') < graph.index('a.inputs.files.files') < graph.index('gradle.taskGraph.whenReady')
    assert all(v not in graph for v in ('onlyIf', 'enabled = false', 'catch (Exception failure)'))
    assert '--dry-run' not in run['network']
    assert 'lint.exit' in run['runtime'] and 'verify_lint_receipt.py" arm' in run['runtime']
    assert 'integrity" after' in run['post'] and 'pkill' in run['post']
    assert 'lint_controller.py" attest' in run['verify'] and 'verify_lint_receipt.py" verify' in run['verify']
    assert all(hashlib.sha256(files[n].encode()).hexdigest()+'  '+n in run['prepare'] for n in PINS)
    ctl={}
    exec(compile(files[PINS[0]],PINS[0],'exec'),ctl)
    root=re.search(r'^args=\((.*)\)$',run['network'],re.M)
    args=tuple(shlex.split(root[1]))
    assert ctl['EXACT']['warm']==args+(':app:dalveterPrepareLintDebug',)
    assert ctl['EXACT']['runtime']==('--offline',)+args+(':app:lintDebug',)
    print("BASH_YAML_AND_LOCKS_PASS steps=%d nested_shell=%d inline_python=%d" % (len(steps),scripts,inlines))

if __name__=="__main__":
    here=Path(__file__).resolve().parent
    workflow=here.parents[1]/'.github/workflows/p0-lint-exact-05c03303.yml'
    validate(workflow.read_text(),{p:(here/p).read_text() for p in PINS})

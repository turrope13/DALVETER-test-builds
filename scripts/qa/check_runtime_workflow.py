def validate(yaml_text):
 import yaml, subprocess, ast, hashlib
 doc=yaml.load(yaml_text,Loader=yaml.BaseLoader)
 assert doc['permissions']=={} and len(doc['jobs'])==1 and doc['on']=={'push':{'branches':['p0-full-junit-runtime-05c03303-20261221-a']}},'SCOPE'
 j=doc['jobs']['runtime']; assert j['runs-on']=='ubuntu-24.04' and j['timeout-minutes']=='55'
 steps=j['steps']; ids=[s['id'] for s in steps]
 assert ids==['prepare','inputs','network','graph','robo','warm','preoffline','discover','discovery_receipt','arm','runtime','post','verify'],'ORDER'
 assert max(len(s['run']) for s in steps)<21001
 assert all('uses' not in s and s['shell']=='bash' for s in steps)
 for s in steps:
  p=subprocess.run(['bash','-n'],input=s['run'].encode(),capture_output=True)
  assert p.returncode==0,(s['id'],p.stderr.decode())
 stages={s['id']:s for s in steps}
 assert 'fetch_sdk_bodies.py' in stages['robo']['run'] and '--head' not in stages['robo']['run']
 assert 'verify_full_discovery.py" verify' in stages['discovery_receipt']['run']
 assert 'quarantine' in stages['arm']['run'] and 'verify_full_runtime.py" arm' in stages['arm']['run']
 assert 'unshare --net' in stages['runtime']['run'] and '--test-dry-run' not in stages['runtime']['run']
 assert 'offline' in stages['runtime']['run'] and ' --rerun)' in stages['runtime']['run']
 assert 'pkill' in stages['post']['run'] and 'integrity' in stages['post']['run']
 assert 'verify_full_runtime.py" verify' in stages['verify']['run']
 return 'STRUCTURE_AND_BASH_OK'

def thorough(y,files,lock):
 import yaml, subprocess, re, hashlib, ast
 from shlex import split
 d=yaml.load(y,Loader=yaml.BaseLoader);job=d['jobs']['runtime'];s={x['id']:x['run'] for x in job['steps']}
 checked=[]
 def h(b):return hashlib.sha256(b.encode()).hexdigest()
 for name,src in files.items():
  if name.endswith('.py'): compile(src,name,'exec')
  assert h(src)+'  '+name in s['prepare']
 pinstep=s['prepare']; gradle=s['network']
 # Extract and syntax-check every nested shell or Python heredoc. Groovy receives
 # API/source review only: this check does NOT compile a Gradle script.
 def inner(text):
  lines=text.splitlines()
  for i,l in enumerate(lines):
   for match in re.finditer(r"<<'([A-Z][A-Z_0-9]*)'",l):
    tag=match[1]
    if tag not in lines[i+1:]: continue
    body='\n'.join(lines[i+1:lines.index(tag,i+1)])+'\n'
    if tag=='SH' or tag=='DALVETER_PINS':
     p=subprocess.run(['bash','-n'],input=body.encode(),capture_output=True);assert p.returncode==0
     checked.append('bash')
    elif tag=='PY':
     compile(body,'inline-py','exec');checked.append('python')
 for val in s.values():inner(val)
 start=re.search(r'^args=\((.*)\)$',s['runtime'],re.M)
 actual=split(start[1]); sy=ast.parse(files['verify_full_runtime.py'])
 argv=next(ast.literal_eval(n.value) for n in sy.body if isinstance(n,ast.Assign) and isinstance(n.targets[0],ast.Name) and n.targets[0].id=='ARGV')
 assert list(argv)==actual and s['runtime'].count('"${envs[@]}" "$P0/gradle-8.9/bin/gradle" "${args[@]}"')==1
 assert 'case "$rc" in 0|1)' in s['runtime'] and 'timeout --kill-after' in s['runtime']
 assert '--no-build-cache' in actual and '--offline' in actual and '--max-workers=1' in actual and '--test-dry-run' not in actual
 assert all('uses:' not in v and 'GITHUB_TOKEN' not in v and 'upload-artifact' not in v for v in s.values())
 must=["event_name == 'push'", "repository_id == '1503109573'", "repository.private == false","event.created == true", "event.deleted == false","event.forced == false", "event.before == '"+"0"*40+"'",'event.after == github.sha', "run_attempt == '1'"]
 assert all(v in job['if'] for v in must)
 assert job['if'].count("refs/heads/p0-full-junit-runtime-05c03303-20261221-a")==2
 assert d['concurrency']['cancel-in-progress']=='false'
 sdk=files['fetch_sdk_bodies.py'];assert h(lock) in sdk and h(lock) in files['verify_full_runtime.py']
 assert checked.count("bash")==3 and checked.count("python")==4,(checked,len(checked))
 return dict(steps=len(job['steps']),longest=max(map(len,s.values())),inner=checked,exact_argv=len(actual))

if __name__=="__main__":
 import sys
 from pathlib import Path
 here=Path(__file__).resolve().parent
 if len(sys.argv)!=2: raise SystemExit("usage: python3 check_runtime_workflow.py <pinned-app-robolectric-lock.json>")
 files={n:(here/n).read_text() for n in ('fetch_sdk_bodies.py','runtime-serial.init.gradle','runtime_controller.py','verify_full_runtime.py','verify_full_discovery.py')}
 y=(here.parents[1]/'.github/workflows/p0-full-junit-runtime-05c03303.yml').read_text()
 print(validate(y));print(thorough(y,files,Path(sys.argv[1]).read_text()))

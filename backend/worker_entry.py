"""Select frozen runtime before importing tau2/common or any plugin code."""
import os,pathlib,runpy,sys,json,hashlib

def select_runtime(run):
    runtime=run/'runtime'
    if not runtime.is_dir():return
    files={p.relative_to(runtime).as_posix():hashlib.sha256(p.read_bytes()).hexdigest()
           for p in sorted(runtime.rglob('*')) if p.is_file() and '__pycache__' not in p.parts and p!=runtime/'version.json'}
    actual=hashlib.sha256(json.dumps(files,sort_keys=True,default=str).encode()).hexdigest()
    expected=json.loads((run/'runtime.json').read_text(encoding='utf-8'))['fingerprint']
    if expected!=actual:raise ValueError('独立运行环境快照已变化，拒绝执行')
    os.environ['TAU_PLATFORM_RUNTIME_SOURCE']=str(runtime)
    os.environ['TAU2_DATA_DIR']=str(runtime/'data')

if __name__=='__main__':
    root=pathlib.Path(__file__).resolve().parents[1]
    run=root/'runs'/sys.argv[1]
    if not run.resolve().is_relative_to((root/'runs').resolve()):raise ValueError('无效运行路径')
    select_runtime(run)
    runpy.run_path(str(root/'backend/worker.py'),run_name='__main__')

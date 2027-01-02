"""Validate requirement closure of exact wheel files, offline. Uses an already trusted packaging installation."""
import argparse, json, pathlib, zipfile, email.parser
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name
from packaging.version import Version
from packaging.specifiers import SpecifierSet

def verify(registry, lock, wheelhouse):
    p=json.loads(registry.read_text(encoding='UTF-8')); lk=json.loads(lock.read_text(encoding='UTF-8')); env=lk['target']['marker_environment']; checks=[]; metadata={}
    for name in lk['wheels']:
        with zipfile.ZipFile(wheelhouse/name) as z:
            ds=[f for f in z.namelist() if f.count('/')==1 and f.endswith('.dist-info/METADATA')]
            if len(ds)!=1: raise ValueError(f'ambiguous metadata {name}')
            metadata[name]=email.parser.BytesParser().parsebytes(z.read(ds[0]))
    for q in p:
        for section in ('build_lock','test_runtime_lock'):
            ds=q[section]
            for n,d in ds.items():
                m=metadata[d['wheel']]; extras=['']+d['requested_extras']
                if m.get('Requires-Python') and Version(env['python_full_version']) not in SpecifierSet(m['Requires-Python']): raise ValueError(f'incompatible Python {n}')
                for r in m.get_all('Requires-Dist',[]):
                    req=Requirement(r); active=not req.marker or any(req.marker.evaluate(env|{'extra':x}) for x in extras)
                    if not active:continue
                    dep=canonicalize_name(req.name)
                    if dep not in ds: raise ValueError(f'{q["project"]}:{section}:{n}: missing {r}')
                    if Version(ds[dep]['version']) not in req.specifier: raise ValueError(f'{q["project"]}:{section}:{n}: incompatible {r} -> {ds[dep]["version"]}')
                    if not set(req.extras)<=set(ds[dep]['requested_extras']): raise ValueError(f'{q["project"]}:{section}:{n}: missing extra for {r}')
                    checks.append((q['project'],section,n,str(req),ds[dep]['version']))
    return checks

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for x in ('registry','lock','wheelhouse'):p.add_argument('--'+x,type=pathlib.Path,required=True)
    p.add_argument('--receipt',type=pathlib.Path);a=p.parse_args();checks=verify(a.registry,a.lock,a.wheelhouse)
    if a.receipt:a.receipt.write_text(json.dumps(checks,indent=2)+'\n',encoding='UTF-8')
    print(f'Verified active dependency edges: {len(checks)}')
if __name__=='__main__':main()

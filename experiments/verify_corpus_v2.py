"""Offline corpus metadata verifier: stdlib only. Never executes, imports or extracts package code."""
import argparse, hashlib, json, pathlib, re, zipfile
from email.parser import BytesParser
from urllib.parse import urlparse

def require(ok, message):
    if not ok: raise ValueError(message)

def unique(pairs):
    result={}
    for k,v in pairs:
        require(k not in result, 'duplicate JSON key '+k); result[k]=v
    return result

def load(p): return json.loads(p.read_bytes(), object_pairs_hook=unique)
def sha(b): return hashlib.sha256(b).hexdigest()
def canon(s): return re.sub(r'[-_.]+','-',s).lower()
def valid_sha(s): return isinstance(s,str) and re.fullmatch(r'[a-f0-9]{64}',s) is not None

def verify(original_registry, frozen_zip, registry, lock, wheelhouse, metadata_dir):
    original=load(original_registry); corrected=load(registry); package_lock=load(lock)
    require(len(original)==len(corrected)==16,'wrong corpus count')
    require(package_lock['target']['name']=='linux-cpython312-x86_64','wrong target')
    require(package_lock['target']['marker_environment']['python_version']=='3.12','wrong Python')
    wheels=package_lock['wheels']; require(len(wheels)==package_lock['wheel_count'],'wrong wheel count')
    sha_original=sha(original_registry.read_bytes()); refs={}; verified=[]
    with zipfile.ZipFile(frozen_zip) as z:
        for p,q in zip(original,corrected):
            for k in ('project','version','url','sha256','metadata','native','adapter','requires','license'):
                require(p[k]==q[k],f'changed frozen field {p["project"]}:{k}')
            require(q['original_registry_sha256']==sha_original,'registry receipt mismatch')
            require(q['native_argv']==p['native'].split(),'native argv diverged')
            require(q['native_spec']['framework']==p['adapter'],'framework diverged')
            require(q['native_spec']['args']==q['native_argv'][3:],'native args diverged')
            filename=p['url'].rsplit('/',1)[1]; x=z.read('archives/'+filename)
            require(sha(x)==p['sha256'],'sdist hash mismatch '+p['project'])
            meta=load(metadata_dir/f'{canon(p["project"])}--{p["version"]}.json')
            require(canon(meta['info']['name'])==canon(p['project']),'sdist metadata name mismatch')
            require(meta['info']['version']==p['version'],'sdist metadata version mismatch')
            require(any(a['packagetype']=='sdist' and a['url']==p['url'] and a['digests']['sha256']==p['sha256'] and a['size']==len(x) for a in meta['urls']),'sdist official metadata receipt mismatch')
            if p['project']=='tomli': require(q['status']=='BLOCKED_NO_TESTS' and q['test_files_audit']==0,'testless archive not blocked')
            else: require(q['status']=='PREPARED_NOT_EXECUTED','static lock cannot claim executed')
            allpins={}
            for key in ('build_lock','test_runtime_lock'):
                for name,dep in q[key].items():
                    require(name==canon(name),'non-canonical dependency name')
                    require(name not in allpins or allpins[name]==dep['version'],'conflicting build/test pin')
                    allpins[name]=dep['version']; f=dep['wheel']
                    require(f in wheels,'wheel reference absent');
                    require(f not in refs or refs[f]==(name,dep['version']),'wheel reference version mismatch')
                    refs[f]=(name,dep['version'])
            verified.append(q['project'])
    require(set(wheels)==set(refs),'unused/unreferenced wheel in lock')
    for filename,info in wheels.items():
        require(filename==info['filename'] and pathlib.Path(filename).name==filename and '/' not in filename and '\\' not in filename,'unsafe wheel name')
        require(valid_sha(info['sha256']),'invalid wheel SHA'); b=(wheelhouse/filename).read_bytes()
        require(sha(b)==info['sha256'] and len(b)==info['bytes'],'wheel bytes mismatch '+filename)
        n,v=refs[filename]; u=urlparse(info['url']); mu=urlparse(info['metadata'])
        require(u.scheme=='https' and u.hostname=='files.pythonhosted.org','nonofficial wheel URL')
        require(mu.scheme=='https' and mu.hostname=='pypi.org' and mu.path==f'/pypi/{n}/{v}/json','nonofficial metadata URL')
        m=load(metadata_dir/f'{n}--{v}.json'); require(canon(m['info']['name'])==n and m['info']['version']==v,'metadata name/version mismatch')
        require(any(x['filename']==filename and x['url']==info['url'] and x['digests']['sha256']==info['sha256'] and x['size']==len(b) and not x.get('yanked') for x in m['urls']),'wheel official receipt mismatch '+filename)
        # Inspect text METADATA within archive; no extraction/import/install.
        with zipfile.ZipFile(wheelhouse/filename) as z:
            entries=[x for x in z.namelist() if x.count('/')==1 and x.endswith('.dist-info/METADATA')]
            require(len(entries)==1,'ambiguous wheel metadata '+filename)
            meta=BytesParser().parsebytes(z.read(entries[0])); require(canon(meta['Name'])==n and meta['Version']==v,'wheel internal metadata mismatch '+filename)
    return {'projects':len(verified),'wheel_count':len(wheels),'bytes':sum(x['bytes'] for x in wheels.values()),'native_control_status':'NOT_EXECUTED','blocked_no_tests':['tomli']}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('original-registry','frozen-zip','registry','lock','wheelhouse','metadata-dir'):p.add_argument('--'+name,required=True,type=pathlib.Path)
    a=p.parse_args();print(json.dumps(verify(a.original_registry,a.frozen_zip,a.registry,a.lock,a.wheelhouse,a.metadata_dir),indent=2))
if __name__=='__main__':main()


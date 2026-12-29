"""Offline consistency checks. No NAS, writes or network access."""
import ast
import csv
import json
import re
import subprocess
from hashlib import sha256
from pathlib import Path

root = Path(__file__).resolve().parents[1]
data = root / 'data'
def read(name):
    return json.loads((data / name).read_text())
def rows(name):
    with (data / name).open(newline='') as f:
        return list(csv.DictReader(f))
if not __debug__:
    raise SystemExit('Run without -O')
links = 0
for md in root.rglob('*.md'):
    s = md.read_text()
    assert s.count('```') % 2 == 0, md
    for link in re.findall(r'\]\(([^)]+)\)|<img src="([^"]+)"', s):
        target = ''.join(link)
        if target.startswith(('https:', 'http:')):
            continue
        path, _, anchor = target.partition('#')
        p = (md.parent / path).resolve() if path else md
        assert p.is_relative_to(root), target
        assert p.exists(), (md, target)
        if anchor:
            headings = re.findall(r'^#+ (.+)$', p.read_text(), re.M)
            assert anchor in {re.sub(r'[^\w -]', '', h.lower()).replace(' ', '-') for h in headings}, target
        links += 1
    for code in re.findall(r"<<'PY'\n(.*?)^PY$", s, re.M | re.S):
        ast.parse(code)
    for lang, src in re.findall(r'^```(sh|bash)\n(.*?)^```', s, re.M | re.S):
        subprocess.run([lang, '-n'], input=src, text=True, check=True)
for p in root.glob('scripts/*py'):
    ast.parse(p.read_text())
for p in [*root.glob('scripts/*.sh'), root/'config/nas-mediauser-readahead']:
    subprocess.run(['bash' if 'bash' in p.read_text().splitlines()[0] else 'sh','-n',str(p)],check=True)
for p in data.rglob('*.json'):
    json.loads(p.read_text())
for path, digest in {
    'config/media-nas-01.mount.txt':'504c90b2c1ac90237b3657f2266bb4c2eb8ba780839e9cf3fe4c1bcdbdb6aeb7',
    'config/media-nas-01.automount.txt':'0594c982ef7a3c75c0ab22065a7b89ecfabacddba081f4b3d6193fe1512dc645',
    'config/nas-mediauser-readahead.service':'0bfd3eb314820e2b2702b7c92816b4facf49a8e481079b289882cda7c52dff33',
    'config/nas-mediauser-readahead':'d00a7a99435fda168611e25552aea95baf783af9879a43cfb61aeb3bf2ec97d9',
    'scripts/ds920-r8126-boot.sh':'036f0fd9d4916e5075bf6da10258a7469a912d7a678c26ab278dd9db1f1a3a12',
    'scripts/ds920-r8126-ipv4.sh':'9f85ee8876c8a0a6868c68f205540b02f3a5ac732b9c5deb31975c31d6970452',
    'scripts/nas-copy.py':'954e653a1154d98c9b7a2cf7bc79de254876c3196e437f09ca444bce918af6f2'
}.items():
    assert sha256((root/path).read_bytes()).hexdigest() == digest, path
for name, count, size, elapsed, rate in [
    ('nfs.csv',11,'NFS_bytes','elapsed_s','MB_per_s'),
    ('copy.csv',5,'bytes','seconds','MBps'),
    ('wgbs.csv',5,'bytes','seconds','MBps'),
    ('photos.csv',3,None,'seconds','MBps')]:
    points = rows(name)
    assert len(points)==count
    for r in points:
        n = int(r[size]) if size else 5_000_000_000
        assert abs(n/float(r[elapsed])/1e6 - float(r[rate])) < .01, r
rates = rows('tcp.csv')
raw = [json.loads(line) for line in (data/'tcp-20261224.jsonl').read_text().splitlines()]
assert len(rates)==7 and len(raw)==4
for i,r in enumerate(rates):
    if i < 3:
        a = read('iperf3/result'+r['streams']+'.json')
        v, t = a['rx']['bits_per_second']/8e6, a['tx']['retransmits']
    else:
        a = raw[i-3]
        assert (a['direction'],a['streams']) == (r['direction'],int(r['streams']))
        v, t = a['receiver_MBps'], a['retransmits']
    assert abs(float(r['receiver_MBps']) - v)<.0001 and int(r['retransmits'])==t
a = read('write32.json')
peak = max(r[a['seconds_fields'].index('md2_wr_MBps')] for r in a['seconds'])
assert peak == read('write32-summary.json')['md2']['peak'][0] == 502.522
for key, entry in read('footage.json').items():
    a = entry['result']
    n = a.get('bytes',a.get('total'))
    assert n == (30978688937 if key=='cp_smb' else 30978696215)
    assert abs(n/1e6/a.get('seconds_all',a.get('seconds'))-a.get('MBps_all',a.get('MBps'))) < .001
assert len(read('footage.json')) == 5
assert round(read('footage.json')['nas_copy']['result']['MBps'],2)==273.05
print('PASS',links,'local links, shell/Python syntax, 7 template digests, 31 data rows, 5 footage paths, md2 peak',peak)

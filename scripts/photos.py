import os, time, json, tempfile, random, shutil, statistics, socket, signal
from pathlib import Path
base=Path('/volume1/@tmp')
n=100
size=50_000_000
total=n*size
clock=time.monotonic
def emit(event,**data):
    print(json.dumps(dict(event=event,at=time.strftime('%Y-%m-%dT%H:%M:%S%z'),**data)),flush=True)
def check():
    assert Path('/sys/block/md2/md/degraded').read_text().strip()=='0'
    assert Path('/sys/block/md2/md/sync_action').read_text().strip()=='idle'
    assert shutil.disk_usage(base).free>total*5
def counters():
    a={}
    for line in Path('/proc/diskstats').read_text().splitlines():
        p=line.split()
        if p[2] in ('md2','sata1','sata2','sata3','sata4'):
            a[p[2]]=[int(p[5])*512,int(p[9])*512]
    assert len(a)==5
    return a
def diff(a):
    return {k:[x-y for x,y in zip(v,a[k])] for k,v in counters().items()}
def report(event,start,end,times,before,**kw):
    s=end-start
    emit(event,seconds=s,MBps=total/s/1e6,files_s=n/s,ms_each=s/n*1000,median_ms=statistics.median(times)*1000,p95_ms=sorted(times)[94]*1000,rd_wr_bytes=diff(before),individual_ms=[round(v*1000,3) for v in times],**kw)
def stopped(*args):raise InterruptedError()
for sig in (signal.SIGHUP,signal.SIGTERM):signal.signal(sig,stopped)
assert socket.gethostname().split('.')[0]=='media-nas-01'
assert base.resolve()==base and base.stat().st_dev==Path('/volume1').stat().st_dev
check()
os.umask(0o077)
payload=bytearray(os.urandom(size))
buf=bytearray(os.urandom(size))
heads=[os.urandom(4096) for i in range(n)]
a=counters()
time.sleep(1)
with tempfile.TemporaryDirectory(dir=base,prefix='photos-50MB-') as td:
    d=Path(td)
    paths=[d/('%03d.bin'%i) for i in range(n)]
    emit('start',path=td,files=n,bytes_per_file=size,free=shutil.disk_usage(d).free,baseline=diff(a))
    times=[]
    a=counters()
    start=clock()
    for i,p in enumerate(paths):
        payload[:4096]=heads[i]
        t=clock()
        with p.open('xb',buffering=0) as f:
            if f.write(payload)!=size:raise IOError('short write')
        times.append(clock()-t)
    last=clock()
    for p in paths:
        with p.open('rb+') as f:os.fsync(f.fileno())
    fd=os.open(td,os.O_RDONLY|os.O_DIRECTORY)
    try:os.fsync(fd)
    finally:os.close(fd)
    end=clock()
    report('write',start,end,times,a,buffered_s=last-start,buffered_MBps=total/(last-start)/1e6,fsync_s=end-last)
    assert all(p.stat().st_size==size for p in paths)
    order=list(range(n))
    for name in ['sequential','shuffled']:
        check()
        if name=='shuffled':random.Random(20261224).shuffle(order)
        for p in paths:
            with p.open('rb') as f:os.posix_fadvise(f.fileno(),0,0,os.POSIX_FADV_DONTNEED)
        times=[]
        a=counters()
        start=clock()
        for i in order:
            t=clock()
            with paths[i].open('rb',buffering=0) as f:
                if f.readinto(buf)!=size:raise IOError('short read')
            times.append(clock()-t)
            if buf[:4096]!=heads[i] or buf[-4096:]!=payload[-4096:]:raise IOError('sample mismatch')
        end=clock()
        report(name,start,end,times,a,checked='size, first and last 4096 bytes of each')
check()
emit('cleanup',removed=not d.exists(),array='healthy',free=shutil.disk_usage(base).free)

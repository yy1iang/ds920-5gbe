#!/usr/bin/env bash
# Run on ThinkCentre or T5810. Both endpoints must already trust their SSH aliases.
# Data stays on the NAS (.5) <-> T5810 (.222) path. Each test saturates the link.
set -euo pipefail
run_on_t5810() {
    if [[ $(hostname -s) == t5810 ]]; then
        python3 -I -u -
    else
        ssh -T -o BatchMode=yes -o StrictHostKeyChecking=yes -o ConnectTimeout=6 \
            lab-t5810 'python3 -I -u -'
    fi
}

display_rates() {
    python3 -I -u -c '
import json, sys
print("Direction          TCP streams     Gbps       MB/s    TCP retransmits")
count = 0
for line in sys.stdin:
    r = json.loads(line)
    print("{direction:18} {streams:>10} {receiver_Gbps:>10.3f} {receiver_MBps:>10.2f} {retransmits:>12}".format(**r))
    count += 1
if count != 4:
    sys.exit("Incomplete test: expected four results.")
'
}

run_on_t5810 <<'PYTHON' | display_rates
import json, socket, time, threading, concurrent.futures as cf,os
from pathlib import Path
nas='192.0.2.5'
t5='192.0.2.222'
clock=time.monotonic
def counters(dev):
    p=Path('/sys/class/net')/dev/'statistics'
    return {k:int((p/k).read_text()) for k in ['rx_bytes','tx_bytes','rx_errors','tx_errors','rx_dropped','tx_dropped','rx_missed_errors','rx_crc_errors'] if (p/k).exists()}
def each(sock,sending,counts,num):
    data=bytearray(262144)
    if sending:
        sock.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
        deadline=clock()+18
        while clock()<deadline:sock.sendall(data)
        sock.shutdown(socket.SHUT_WR)
        return int.from_bytes(sock.getsockopt(socket.IPPROTO_TCP,socket.TCP_INFO,104)[100:104],"little")
    total=0
    while True:
        n=sock.recv_into(data)
        if not n:break
        total+=n
        counts[num]=total
    return total
def bench(socks,sending,dev,remote):
    cur=counters(dev)
    if remote:
        for s in socks:assert s.recv(1)==b'R'
    else:
        for s in socks:s.sendall(b'R')
    with cf.ThreadPoolExecutor(len(socks)) as pool:
        counts=[0]*len(socks)
        workers=[pool.submit(each,s,sending,counts,i) for i,s in enumerate(socks)]
        t=clock()
        points=[]
        for i in range(2,18):
            time.sleep(max(0,t+i-clock()))
            pts=counters(dev)
            points.append([clock()-t,pts['tx_bytes' if sending else 'rx_bytes'],sum(counts)])
        vals=[w.result(timeout=9) for w in workers]
    end=counters(dev)
    result=dict(interface=dev,sending=sending,stats={k:end[k]-cur[k] for k in cur},windows=points,total_retransmits=sum(vals) if sending else None,received=sum(vals) if not sending else None)
    for s in socks:s.close()
    return result

import secrets, subprocess as sp, shlex
remote_code="import json, socket, time, threading, concurrent.futures as cf,os\nfrom pathlib import Path\nnas='192.0.2.5'\nt5='192.0.2.222'\nclock=time.monotonic\ndef counters(dev):\n    p=Path('/sys/class/net')/dev/'statistics'\n    return {k:int((p/k).read_text()) for k in ['rx_bytes','tx_bytes','rx_errors','tx_errors','rx_dropped','tx_dropped','rx_missed_errors','rx_crc_errors'] if (p/k).exists()}\ndef each(sock,sending,counts,num):\n    data=bytearray(262144)\n    if sending:\n        sock.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)\n        deadline=clock()+18\n        while clock()<deadline:sock.sendall(data)\n        sock.shutdown(socket.SHUT_WR)\n        return int.from_bytes(sock.getsockopt(socket.IPPROTO_TCP,socket.TCP_INFO,104)[100:104],\"little\")\n    total=0\n    while True:\n        n=sock.recv_into(data)\n        if not n:break\n        total+=n\n        counts[num]=total\n    return total\ndef bench(socks,sending,dev,remote):\n    cur=counters(dev)\n    if remote:\n        for s in socks:assert s.recv(1)==b'R'\n    else:\n        for s in socks:s.sendall(b'R')\n    with cf.ThreadPoolExecutor(len(socks)) as pool:\n        counts=[0]*len(socks)\n        workers=[pool.submit(each,s,sending,counts,i) for i,s in enumerate(socks)]\n        t=clock()\n        points=[]\n        for i in range(2,18):\n            time.sleep(max(0,t+i-clock()))\n            pts=counters(dev)\n            points.append([clock()-t,pts['tx_bytes' if sending else 'rx_bytes'],sum(counts)])\n        vals=[w.result(timeout=9) for w in workers]\n    end=counters(dev)\n    result=dict(interface=dev,sending=sending,stats={k:end[k]-cur[k] for k in cur},windows=points,total_retransmits=sum(vals) if sending else None,received=sum(vals) if not sending else None)\n    for s in socks:s.close()\n    return result\n\nimport sys\nport,n,send,nonce=json.load(sys.stdin)\nsocks=[]\nfor i in range(n):\n    s=socket.socket()\n    s.settimeout(8)\n    s.bind((nas,0))\n    s.connect((t5,port))\n    s.sendall(bytes.fromhex(nonce))\n    socks.append(s)\nprint(json.dumps(bench(socks,send,'eth2',True)))\n"
for n in [1,4]:
 for down in [True,False]:
    nonce=secrets.token_bytes(24)
    with socket.socket() as listener:
        listener.bind((t5,0))
        listener.listen(6)
        port=listener.getsockname()[1]
        listener.settimeout(13)
        with sp.Popen(['ssh','-T','-oBatchMode=yes','-oConnectTimeout=6','-oStrictHostKeyChecking=yes','media-nas-01','python3 -I -u -c '+shlex.quote(remote_code)],stdin=sp.PIPE,stdout=sp.PIPE,text=True) as proc:
            proc.stdin.write(json.dumps([port,n,down,nonce.hex()]))
            proc.stdin.close()
            socks=[]
            for i in range(n):
                s,addr=listener.accept()
                s.settimeout(8)
                assert addr[0]==nas and s.recv(24,socket.MSG_WAITALL)==nonce
                socks.append(s)
            listener.close()
            local=bench(socks,not down,'ens1f0',False)
            assert proc.wait(12)==0
            peer=json.loads(proc.stdout.read())
            recv,send=(local,peer) if down else (peer,local)
            pts=recv['windows']
            mbs=(pts[-1][2]-pts[0][2])/(pts[-1][0]-pts[0][0])/1e6
            print(json.dumps(dict(at=time.strftime('%FT%T%z'),direction='NAS_to_T5810' if down else 'T5810_to_NAS',streams=n,port=port,receiver_MBps=mbs,receiver_Gbps=mbs*.008,retransmits=send['total_retransmits'],client=peer,server=local)),flush=True)
PYTHON

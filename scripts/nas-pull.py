#!/usr/bin/env python3
"""Pull one large file from media-nas-01 to an existing local directory."""
import argparse
import os
from pathlib import Path, PurePosixPath
import shlex
import subprocess
import tempfile
import time


SENDER = """
import os, queue, stat, sys, threading
q = queue.Queue(16)
def read_ahead():
    try:
        with open(sys.argv[1], 'rb', buffering=0) as f:
            before = os.fstat(f.fileno())
            if not stat.S_ISREG(before.st_mode):
                raise ValueError('Expected a regular file')
            os.posix_fadvise(f.fileno(), 0, 0, os.POSIX_FADV_SEQUENTIAL)
            remaining = before.st_size
            while remaining:
                data = f.read(min(2 << 20, remaining))
                if not data:
                    raise IOError('Source truncated')
                remaining -= len(data)
                q.put(data)
            after = os.fstat(f.fileno())
            if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
                raise IOError('Source changed while copying')
            q.put(before.st_size)
    except Exception as error:
        q.put(error)
threading.Thread(target=read_ahead, daemon=True).start()
while True:
    item = q.get()
    if isinstance(item, Exception):
        raise item
    if isinstance(item, int):
        sys.stdout.buffer.flush()
        print('NAS-PULL-SIZE', item, file=sys.stderr)
        break
    sys.stdout.buffer.write(item)
"""


def pull(source, directory):
    if not source.is_absolute() or not source.name or '..' in source.parts:
        raise ValueError('Supply an absolute NAS file path')
    target = directory / source.name
    if os.path.lexists(target):
        raise FileExistsError(target)
    remote = 'python3 -I -c ' + shlex.quote(SENDER) + ' ' + shlex.quote(str(source))
    cmd = ['ssh', '-T', '-o', 'BatchMode=yes', '-o', 'StrictHostKeyChecking=yes',
           '-o', 'Compression=no', '-o', 'ConnectTimeout=8', '-c', 'aes128-gcm@openssh.com',
           'media-nas-01', remote]
    with tempfile.NamedTemporaryFile(dir=directory, prefix='.nas-pull-') as tmp:
        start = time.monotonic()
        proc = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=tmp, stderr=subprocess.PIPE)
        elapsed = time.monotonic() - start
        size = os.fstat(tmp.fileno()).st_size
        if proc.returncode or b'NAS-PULL-SIZE %d' % size not in proc.stderr.splitlines():
            raise IOError(proc.stderr.decode(errors='replace').strip() or 'Size check failed')
        os.fsync(tmp.fileno())
        os.link(tmp.name, target)
        synced = time.monotonic() - start
    print(f'{target}  {size} bytes  transfer {size / elapsed / 1e6:.2f} MB/s'
          f'  including fsync {size / synced / 1e6:.2f} MB/s')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=PurePosixPath)
    parser.add_argument('directory', type=Path)
    args = parser.parse_args()
    try:
        pull(args.source, args.directory)
    except (OSError, ValueError) as error:
        parser.exit(1, f'{error}\n')

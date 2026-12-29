#!/usr/bin/python3 -I
"""Copy files or directories from media-nas-01 to T5810's array."""
import argparse
import ctypes
import hashlib
import hmac
import inspect
import json
import os
from pathlib import Path, PurePosixPath
import queue
import secrets
import shlex
import shutil
import socket
import ssl
import stat
import subprocess
import sys
import tempfile
import threading
import time

NAS = '192.0.2.5'
HOST = '192.0.2.222'
DRIVE = '/volume1/homes/mediauser/Drive'
MOUNT = PurePosixPath('/media-nas-01')
ARRAY = Path('/array')


def nas_source(raw):
    """Translate NAS mount paths without asking NFS to walk the tree."""
    path = PurePosixPath(raw)
    if not path.parts or '..' in path.parts:
        raise ValueError('Supply a NAS file or folder without ".."')
    if not path.is_absolute():
        cwd = Path.cwd()
        if cwd.is_relative_to(MOUNT):
            path = cwd / path
        elif path.parts[0] in ('Drive', 'Photos', 'data'):
            path = MOUNT / path
    if path == MOUNT or not path.is_relative_to(MOUNT):
        raise ValueError('Use /media-nas-01/<path>, Drive/…, Photos/… or data/…')
    return path


def copy_target(source, raw):
    dest = Path(raw)
    if not dest.is_absolute():
        dest = Path.cwd() / dest
    if not dest.is_relative_to(ARRAY) or '..' in dest.parts or '.zfs' in dest.parts:
        raise ValueError('Destination must be under /array')
    if dest.is_symlink():
        raise ValueError('Destination cannot be a symbolic link')
    if dest.is_dir():
        dest /= source.name
    elif raw.endswith('/'):
        raise NotADirectoryError('Create the destination directory first: ' + raw)
    if os.path.lexists(dest):
        raise FileExistsError(17, 'Destination already exists', str(dest))
    if dest.parent.resolve(strict=True) != dest.parent:
        raise ValueError('Destination parent must not contain symbolic links')
    return dest


def progress(copied, size, seconds):
    rate = copied / max(seconds, 0.001)
    eta = int((size - copied) / rate) if rate else 0
    percent = 100 * copied / size if size else 100
    return (f'{percent:5.1f}%  {copied/1e9:.3f}/{size/1e9:.3f} GB  '
            f'{rate/1e6:.1f} MB/s  ETA {eta//3600:02}:{eta//60%60:02}:{eta%60:02}')


def inventory(root):
    files, dirs = [], []
    first = root.lstat()
    if stat.S_ISREG(first.st_mode):
        return [[root.name, first.st_size, first.st_mtime_ns]], []
    if not stat.S_ISDIR(first.st_mode):
        raise ValueError("Expected a directory or regular file")
    pending = [root]
    while pending:
        for path in pending.pop().iterdir():
            s = path.lstat()
            name = str(path.relative_to(root))
            if stat.S_ISREG(s.st_mode):
                files.append([name, s.st_size, s.st_mtime_ns])
            elif stat.S_ISDIR(s.st_mode):
                dirs.append([name, s.st_mtime_ns])
                pending.append(path)
            else:
                raise ValueError("Links and special files are unsupported: " + name)
    return files, dirs


def ahead(items, depth):
    """Bound RAM while keeping disk, hashing and TLS on separate threads."""
    q = queue.Queue(depth)
    stopped = threading.Event()

    def put(item):
        while not stopped.is_set():
            try:
                q.put(item, timeout=0.5)
                return True
            except queue.Full:
                pass
        return False

    def worker():
        try:
            for item in items:
                if not put(item):
                    return
            put(None)
        except Exception as exc:
            put(exc)

    threading.Thread(target=worker, daemon=True).start()
    try:
        while True:
            item = q.get()
            if item is None:
                return
            if isinstance(item, Exception):
                raise item
            yield item
    finally:
        stopped.set()


def hashed(chunks, digest):
    """SHA-256 of ordered 1 MiB block digests, starting new blocks at each file."""
    from collections import deque
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(max_workers=2) as pool:
        pending = deque()
        for data in chunks:
            pending.append((data, pool.submit(hashlib.sha256, data)))
            if len(pending) >= 8:
                block, job = pending.popleft()
                digest.update(job.result().digest())
                yield block
        for block, job in pending:
            digest.update(job.result().digest())
            yield block


def sender():
    cfg = json.loads(sys.stdin.readline())
    root = Path(cfg['source'])
    if root.resolve(strict=True) != root:
        raise ValueError("Source path must contain no symlinks")
    files, dirs = inventory(root)
    single = root.is_file()
    folder = root.parent if single else root
    if cfg['test']:
        for name, _, _ in files:
            with (folder / name).open('rb', buffering=0) as f:
                os.posix_fadvise(f.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)
    print(json.dumps([files, dirs, root.stat().st_mtime_ns, single]), flush=True)
    if sys.stdin.readline() != 'go\n':
        return

    def chunks():
        for name, size, stamp in files:
            fd = os.open(folder / name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, 'rb', buffering=0) as f:
                s = os.fstat(fd)
                if not stat.S_ISREG(s.st_mode) or (s.st_size, s.st_mtime_ns) != (size, stamp):
                    raise IOError("Source changed: " + name)
                os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_SEQUENTIAL)
                remaining = size
                while remaining:
                    length = min(1048576, remaining)
                    data = f.read(length)
                    if len(data) != length:
                        raise IOError("Short source read")
                    remaining -= len(data)
                    yield data

    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_verify_locations(cadata=cfg['cert'])
    digest = hashlib.sha256()
    with socket.create_connection((cfg['host'], cfg['port']), timeout=15,
                                  source_address=(cfg['nas'], 0)) as raw:
        with ctx.wrap_socket(raw, server_hostname=cfg['host']) as conn:
            conn.settimeout(120)
            conn.sendall(bytes.fromhex(cfg['key']))
            for data in ahead(hashed(ahead(chunks(), 96), digest), 24):
                conn.sendall(data)
            conn.sendall(b'END')
            if conn.recv(1) != b'1':
                raise IOError("Receiver closed early")
    current, folders = inventory(root)
    if sorted(files) != sorted(current) or sorted(dirs) != sorted(folders):
        raise IOError("Source directory changed during transfer")
    print(digest.hexdigest(), flush=True)


def ssh_sender():
    code = 'import hashlib,json,os,queue,socket,ssl,stat,sys,threading\nfrom pathlib import Path\n'
    code += '\n'.join(inspect.getsource(f) for f in (inventory, ahead, hashed, sender))
    return ['ssh', '-T', '-oBatchMode=yes', '-oStrictHostKeyChecking=yes',
            '-oConnectTimeout=8', '-oServerAliveInterval=15', '-oServerAliveCountMax=3',
            'media-nas-01', 'python3 -I -u -c ' + shlex.quote(code + '\nsender()')]


def certificate():
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    with tempfile.TemporaryDirectory(dir='/run') as work:
        key, cert = Path(work)/'key', Path(work)/'cert'
        subprocess.run(['/usr/bin/openssl', 'req', '-new', '-x509', '-nodes',
                        '-newkey', 'ec', '-pkeyopt', 'ec_paramgen_curve:prime256v1',
                        '-not_before', time.strftime('%Y%m%d%H%M%SZ', time.gmtime(time.time()-300)),
                        '-not_after', time.strftime('%Y%m%d%H%M%SZ', time.gmtime(time.time()+3600)),
                        '-subj', '/CN=t5810', '-addext',
                        'subjectAltName=IP:' + HOST, '-keyout', key, '-out', cert],
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        ctx.load_cert_chain(cert, key)
        return ctx, cert.read_text()


def publish(stage, target):
    # Linux RENAME_NOREPLACE protects even a destination created mid-transfer.
    rename = ctypes.CDLL(None, use_errno=True).renameat2
    if rename(-100, os.fsencode(stage), -100, os.fsencode(target), 1):
        err = ctypes.get_errno()
        raise OSError(err, os.strerror(err), target)


def receive(proc, listener, ctx, cert, source, stage, test, cp=False):
    secret = secrets.token_bytes(32)
    cfg = dict(source=source, host=HOST, nas=NAS, port=listener.getsockname()[1],
               key=secret.hex(), cert=cert, test=test)
    proc.stdin.write((json.dumps(cfg) + '\n').encode())
    proc.stdin.flush()
    header = proc.stdout.readline()
    if not header:
        raise IOError("No manifest from NAS")
    files, dirs, mtime, single = json.loads(header)
    if single and (len(files) != 1 or dirs or files[0][0] != PurePosixPath(source).name):
        raise ValueError("Invalid single file manifest")
    for name, *_ in files + dirs:
        path = PurePosixPath(name)
        if path.is_absolute() or '..' in path.parts or not path.parts:
            raise ValueError("Invalid manifest path")
    for name, _ in dirs:
        (stage/name).mkdir(parents=True, exist_ok=True)
    size = sum(f[1] for f in files)
    if shutil.disk_usage(stage).free < size + max(32 << 30, size//10):
        raise IOError("Insufficient free space")
    if cp:
        print(f'{len(files)} files, {size:,} bytes', flush=True)
    else:
        print(f'files={len(files)} bytes={size} target={stage}', flush=True)
    proc.stdin.write(b'go\n')
    proc.stdin.flush()
    listener.settimeout(20)
    raw, peer = listener.accept()
    listener.close()
    digest = hashlib.sha256()
    with raw:
        if peer[0] != NAS:
            raise IOError("Unexpected peer")
        raw.settimeout(10)
        with ctx.wrap_socket(raw, server_side=True) as sock, sock.makefile('rb') as stream:
            if not hmac.compare_digest(stream.read(32), secret):
                raise IOError("Unexpected sender")
            if not cp:
                print('peer', peer[0], sock.cipher()[0], flush=True)
            sock.settimeout(120)

            def packets():
                for _, remaining, _ in files:
                    while remaining:
                        length = min(1048576, remaining)
                        data = stream.read(length)
                        if len(data) != length:
                            raise IOError("Incomplete stream")
                        remaining -= length
                        yield data

            blocks = ahead(hashed(ahead(packets(), 64), digest), 160)
            pending = memoryview(b'')
            start = last = time.monotonic()
            copied = 0
            for name, length, stamp in files:
                left = length
                with (stage/name).open('xb', buffering=0) as out:
                    while left:
                        if not pending:
                            pending = memoryview(next(blocks))
                        n = out.write(pending[:left])
                        if not n:
                            raise IOError("Short local write")
                        pending = pending[n:]
                        left -= n
                        copied += n
                        now = time.monotonic()
                        if cp and now-last >= (1 if sys.stdout.isatty() else 10):
                            print(progress(copied, size, now-start),
                                  end='\r' if sys.stdout.isatty() else '\n', flush=True)
                            last = now
                        elif not cp and now-last >= 15:
                            print(f'{copied/1e9:.2f} GB  {copied/1e6/(now-start):.2f} MB/s', flush=True)
                            last = now
                os.utime(stage/name, ns=(stamp, stamp))
            if pending or next(blocks, None) is not None or stream.read(3) != b'END':
                raise IOError("Bad stream length")
            sock.sendall(b'1')
    if cp:
        print(progress(copied, size, time.monotonic()-start), flush=True)
    if proc.stdout.readline().strip() != digest.hexdigest().encode() or proc.wait(timeout=30):
        raise IOError("Source check or SHA-256 failed")
    for name, stamp in reversed(dirs):
        os.utime(stage/name, ns=(stamp, stamp))
    os.utime(stage, ns=(mtime, mtime))
    actual, folders = inventory(stage)
    if sorted(files) != sorted(actual) or sorted(dirs) != sorted(folders):
        raise IOError("Destination size or timestamp mismatch")
    return files, size, digest.hexdigest(), single


def copy(args, cp=False):
    os.umask(0o077)
    path = PurePosixPath(args.source)
    relative = path.relative_to(MOUNT if cp else MOUNT/'Drive')
    if '..' in relative.parts or not relative.parts:
        raise ValueError("Supply a path beneath /media-nas-01/Drive")
    base = PurePosixPath(DRIVE)
    source = str((base.parent if cp else base)/relative)
    dest = Path(args.destination)
    if not dest.is_absolute() or dest.name in ('', '..') or dest.parent.resolve(strict=True) != dest.parent:
        raise ValueError("Supply a new absolute path under /array with an existing parent")
    dest.relative_to('/array')
    fs = subprocess.check_output(['findmnt','-rn','-T',dest.parent,'-t','zfs','-o','SOURCE'],text=True).strip()
    if fs != 'array' and not fs.startswith('array/'):
        raise ValueError("Destination must be on ZFS pool array")
    if os.path.lexists(dest):
        raise FileExistsError(17, 'File exists', str(dest))
    t0 = time.monotonic()
    ctx, cert = certificate()
    # The private outer directory hides incomplete copies. Its inner tree
    # inherits the destination's default ACL, including named SMB users.
    work = Path(tempfile.mkdtemp(dir=dest.parent, prefix='.nas-copy-'))
    stage = work/'tree' if cp else work
    try:
        if cp:
            stage.mkdir()
        with socket.socket() as listener, subprocess.Popen(
                ssh_sender(), stdout=subprocess.PIPE, stdin=subprocess.PIPE) as proc:
            try:
                listener.bind((HOST, 0))
                listener.listen(1)
                files, size, digest, single = receive(proc, listener, ctx, cert, source, stage, args.test, cp)
            finally:
                if proc.poll() is None:
                    proc.kill()
        if not args.test and not cp:
            publish(stage / files[0][0] if single else stage, dest)
            if not single:
                stage = None
        t1 = time.monotonic()
        subprocess.run(['/usr/sbin/zpool','sync','array'],check=True)
        t2 = time.monotonic()
        if cp:
            print(f'SHA-256 transfer check passed. {size/1e6/(t2-t0):.1f} MB/s including ZFS sync.', flush=True)
        else:
            print(json.dumps(dict(count=len(files),bytes=size,seconds=t2-t0,sync_s=t2-t1,
                                  MBps=size/1e6/(t2-t0),block_manifest_sha256=digest,test=args.test)),flush=True)
        if args.verify:
            if cp:
                print('Verifying local copy…', flush=True)
            check = hashlib.sha256()
            for name, *_ in files:
                path = dest if single and not args.test and not cp else (stage or dest) / name
                with path.open('rb') as f:
                    while data := f.read(1 << 20):
                        check.update(hashlib.sha256(data).digest())
            if check.hexdigest() != digest:
                raise IOError("Readback SHA-256 mismatch")
            print('Readback SHA-256 matches',flush=True)
        if cp:
            publish(stage / files[0][0] if single else stage, dest)
            fd = os.open(dest.parent, os.O_DIRECTORY | os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
            print(f'Copied to {dest}', flush=True)
    finally:
        if cp or stage is not None:
            shutil.rmtree(work)


def nas_cp(argv):
    parser = argparse.ArgumentParser(prog='nas-cp',
        description='Copy files or folders from media-nas-01 to /array. Never overwrite or merge.',
        epilog="Examples: nas-cp 'Drive/Trip 2026' /array/footages/  |  nas-cp --verify /media-nas-01/Photos /array/photos-backup")
    parser.add_argument('-r', '-R', '--recursive', action='store_true',
                        help='copy folders recursively (already the default)')
    parser.add_argument('--verify', action='store_true',
                        help='also read the local copy back before publishing it')
    parser.add_argument('paths', nargs='+', metavar='PATH',
                        help='NAS source(s) then destination. A single source defaults to /array/')
    args = parser.parse_args(argv)
    try:
        raw = args.paths.pop() if len(args.paths) > 1 else '/array/'
        sources = [nas_source(p) for p in args.paths]
        jobs = [(p, copy_target(p, raw)) for p in sources]
        if len(jobs) > 1 and not Path(raw).is_dir():
            parser.error('multiple sources require an existing destination directory')
        if len({dest for _, dest in jobs}) != len(jobs):
            parser.error('multiple sources have the same destination name')
        for source, dest in jobs:
            print(f'{source} -> {dest}', flush=True)
            copy(argparse.Namespace(source=source, destination=dest, verify=args.verify,
                                    test=False), cp=True)
    except KeyboardInterrupt:
        parser.exit(130, '\nCopy interrupted. Completed copies are retained.\n')
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        parser.exit(1, f'nas-cp: {exc}\n')


if __name__ == '__main__':
    if Path(sys.argv[0]).stem == 'nas-cp':
        sys.exit(nas_cp(sys.argv[1:]))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', help='Regular file or directory under /media-nas-01/Drive')
    parser.add_argument('destination', help='New path under /array, including the final name')
    parser.add_argument('--test', action='store_true', help='Use a temporary copy and remove it after measurement')
    parser.add_argument('--verify', action='store_true', help='Also hash the local copy after the timed transfer')
    try:
        copy(parser.parse_args())
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        parser.exit(1, str(exc) + '\n')

"""Local regression tests for nas-copy. No network or ZFS access required."""
import argparse
import contextlib
import io
import hashlib
import importlib.util
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("nas_copy", Path(__file__).with_name("nas-copy.py"))
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)


class NasCopyTests(unittest.TestCase):
    def test_cp_nas_paths(self):
        for name in ('Drive', 'Photos', 'data'):
            path = f'{name}/资料 a'
            self.assertEqual(str(tool.nas_source(path)), '/media-nas-01/' + path)
        with patch.object(Path, 'cwd', return_value=Path('/media-nas-01/Drive/a')):
            self.assertEqual(str(tool.nas_source('sample.mov')), '/media-nas-01/Drive/a/sample.mov')
        for path in ('/media-nas-01', '/tmp/a', 'Drive/../invalid', ''):
            with self.assertRaises(ValueError):
                tool.nas_source(path)

    def test_cp_files_and_folders(self):
        with TemporaryDirectory() as tmp, patch.object(tool, 'ARRAY', Path(tmp)), \
                patch.object(tool, 'copy') as cp, contextlib.redirect_stdout(io.StringIO()):
            target = Path(tmp)
            tool.nas_cp(['-r', '--verify', 'Drive/BBQ RAW/', 'Photos/空', tmp])
            self.assertEqual([call.args[0].destination for call in cp.call_args_list],
                             [target/'BBQ RAW', target/'空'])
            self.assertTrue(cp.call_args.args[0].verify)
            tool.nas_cp(['/media-nas-01/Drive/BBQ RAW', str(target/'renamed')])
            self.assertEqual(cp.call_args.args[0].destination, target/'renamed')
            with patch.object(Path, 'cwd', return_value=target):
                tool.nas_cp(['data/sample', '.'])
                self.assertEqual(cp.call_args.args[0].destination, target/'sample')

    def test_cp_reject_conflicts_before_copy(self):
        with TemporaryDirectory() as tmp, patch.object(tool, 'ARRAY', Path(tmp)), \
                patch.object(tool, 'copy') as cp, contextlib.redirect_stderr(io.StringIO()):
            target = Path(tmp)
            (target/'exists').touch()
            (target/'link').symlink_to(target)
            for args in (['Drive/exists', tmp], ['Drive/a', 'Photos/a', tmp],
                         ['Drive/a', 'Photos/b', str(target/'missing')],
                         ['Drive/a', str(target/'missing') + '/'],
                         ['Drive/a', str(target/'link')], ['Drive/a', '/tmp'],
                         ['Drive/a', str(target/'..'/'other')]):
                with self.assertRaises(SystemExit):
                    tool.nas_cp(args)
            cp.assert_not_called()

    def test_cp_default_and_progress(self):
        with patch.object(tool, 'copy_target', return_value=Path('/array/file')) as target, \
                patch.object(tool, 'copy'), contextlib.redirect_stdout(io.StringIO()):
            tool.nas_cp(['Drive/file'])
            self.assertEqual(target.call_args.args[1], '/array/')
        self.assertIn('100.0%', tool.progress(0, 0, 0))
        self.assertIn('ETA 00:00:02', tool.progress(100, 200, 2))

    def test_unicode_hidden_empty_directory_and_file(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "空目录").mkdir()
            file = root / ".raw file"
            file.write_bytes(b"abc")
            files, dirs = tool.inventory(root)
            self.assertEqual(files, tool.inventory(file)[0])
            self.assertEqual(files[0][:2], [file.name, 3])
            self.assertEqual(dirs[0][0], "空目录")
            (root / "link").symlink_to(file)
            with self.assertRaises(ValueError):
                tool.inventory(root)

    def test_publish_never_replaces_an_existing_directory(self):
        with TemporaryDirectory() as tmp:
            source = Path(tmp) / "stage"
            target = Path(tmp) / "target"
            source.mkdir()
            target.mkdir()
            with self.assertRaises(FileExistsError):
                tool.publish(source, target)
            self.assertTrue(source.exists())
            self.assertTrue(target.exists())
            target.rmdir()
            tool.publish(source, target)
            self.assertTrue(target.is_dir())

    def test_path_restrictions_before_connect(self):
        with patch.object(tool.os, "umask"), patch.object(tool.subprocess, "Popen") as popen:
            for src, dest in [("/media-nas-01/Drive/../.ssh", "/array/out"),
                              ("/media-nas-01/Drive/p", "/tmp/out")]:
                with self.assertRaises(ValueError):
                    tool.copy(argparse.Namespace(source=src, destination=dest))
            popen.assert_not_called()

    def test_pipeline_hash_and_read_failure(self):
        def broken():
            yield b"initial data"
            raise IOError("read failure")

        chunks = [b"a", b"b" * 131071, b"c"]
        digest = hashlib.sha256()
        self.assertEqual(list(tool.ahead(tool.hashed(tool.ahead(chunks, 1), digest), 1)), chunks)
        manifest = b"".join(hashlib.sha256(block).digest() for block in chunks)
        self.assertEqual(digest.digest(), hashlib.sha256(manifest).digest())
        with self.assertRaisesRegex(IOError, "read failure"):
            list(tool.ahead(broken(), 2))

    def test_parallel_hash_preserves_block_order(self):
        chunks = [bytes([i]) * 2048 for i in range(25)]
        digest = hashlib.sha256()
        self.assertEqual(list(tool.hashed(iter(chunks), digest)), chunks)
        reference = hashlib.sha256()
        for chunk in chunks:
            reference.update(hashlib.sha256(chunk).digest())
        self.assertEqual(digest.digest(), reference.digest())


if __name__ == "__main__":
    unittest.main()

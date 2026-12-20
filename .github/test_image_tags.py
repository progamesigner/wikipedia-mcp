import io
import os
import runpy
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch


class ImageTags(unittest.TestCase):
    def tags(self, version, *others):
        sha = 'a' * 40
        ref = 'refs/tags/v' + version
        remote = '\n'.join(f'{sha} refs/tags/v{v}' for v in (version, *others))
        output = io.StringIO()
        with (
            patch.dict(os.environ, GITHUB_REF=ref, GITHUB_SHA=sha, GITHUB_REPOSITORY='a/b'),
            patch('subprocess.check_output', side_effect=[sha, remote]),
            patch('pathlib.Path.read_text', return_value=f'[project]\nversion="{version}"'),
            redirect_stdout(output),
        ):
            runpy.run_path('.github/image_tags.py')
        tags = output.getvalue().split('tags=')[-1].strip().split(',')
        return {tag.removeprefix('ghcr.io/a/b:') for tag in tags}

    def test_branch_push(self):
        sha = '0123456789abcdef' * 2 + '01234567'
        output = io.StringIO()
        with (
            patch.dict(os.environ, GITHUB_REF='refs/heads/main', GITHUB_SHA=sha, GITHUB_REPOSITORY='a/b'),
            patch('subprocess.check_output', side_effect=[sha]),
            redirect_stdout(output),
        ):
            runpy.run_path('.github/image_tags.py')
        self.assertEqual(output.getvalue().strip(), 'tags=ghcr.io/a/b:sha-0123456')

    def test_stable(self):
        self.assertEqual(self.tags('1.2.3'), {'1.2.3', 'latest'})
        self.assertEqual(self.tags('0.2.1'), {'0.2.1', 'latest'})

    def test_older_patch(self):
        self.assertEqual(self.tags('1.2.3', '1.2.4'), {'1.2.3'})

    def test_prerelease(self):
        self.assertEqual(self.tags('1.2.3-rc.1'), {'1.2.3-rc.1'})


if __name__ == '__main__':
    unittest.main()

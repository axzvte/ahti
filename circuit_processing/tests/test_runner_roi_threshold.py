"""Check that the public runner forwards one ROI threshold to both families."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]


class RunnerThresholdTests(unittest.TestCase):
    def run_prepare(self, root, threshold):
        recorder = root / 'python_recorder'
        recorder.write_text(f'#!{sys.executable}\n' + '''import json, os, sys
with open(os.environ['CALL_LOG'], 'a') as output:
    output.write(json.dumps(sys.argv[1:]) + '\\n')
''')
        recorder.chmod(0o755)
        env = dict(os.environ, PYTHON_BIN=str(recorder), CALL_LOG=str(root / 'calls.jsonl'),
                   ROI_RUN=str(root / 'source'), ROI_THRESHOLD=threshold,
                   RUN_DIR=str(root / 'run'), IMAGE_COUNT='850')
        return subprocess.run(['bash', str(ROOT / 'run.sh'), 'prepare'], env=env,
                              capture_output=True, text=True)

    def test_90_reaches_validation_and_both_original_and_changed_freezes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            process = self.run_prepare(root, '90')
            self.assertEqual(process.returncode, 0, process.stderr)
            calls = [json.loads(line) for line in (root / 'calls.jsonl').read_text().splitlines()]
            roi_calls = [args for args in calls if len(args) > 1 and args[1] in ('roi-info', 'freeze')]
            self.assertEqual(len(roi_calls), 3)
            for args in roi_calls:
                self.assertEqual(args[args.index('--threshold') + 1], '90')
            families = [args[args.index('--baseline') + 1] for args in roi_calls if args[1] == 'freeze']
            self.assertEqual(families, ['original', 'changed'])
            images = next(args for args in calls if len(args) > 1 and args[1] == 'images')
            self.assertEqual(images[images.index('--count') + 1], '850')

    def test_invalid_threshold_stops_before_creating_run_or_running_python(self):
        for value in ('0', '101', '90.0', 'abc'):
            with self.subTest(value=value), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                process = self.run_prepare(root, value)
                self.assertNotEqual(process.returncode, 0)
                self.assertIn('ROI_THRESHOLD', process.stderr)
                self.assertFalse((root / 'run').exists())
                self.assertFalse((root / 'calls.jsonl').exists())


if __name__ == '__main__':
    unittest.main()

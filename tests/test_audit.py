import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from at_vnr_validation_claim_audit.audit import audit, claims, evidence, prose


class AuditTests(unittest.TestCase):
    def test_claims(self):
        for subject in ('Austria VNR', 'Austrian VNR', 'SVNR', 'VSNR', 'Versicherungsnummer', 'Austrian social security number'):
            self.assertEqual(claims('We validate ' + subject + '.'), (True, False))
            self.assertEqual(claims(subject + ' verification works.'), (True, False))
            self.assertEqual(claims('We do not check ' + subject + '.'), (False, True))
        self.assertEqual(claims('No VNR checking; verify SVNR.'), (True, True))
        self.assertEqual(claims(prose('```python\nvalidate VNR\n```\n~~~\ncheck SVNR\n~~~')), (False, False))
        self.assertEqual(claims('Check the ice.'), (False, False))

    def test_evidence(self):
        for source in ('import stdnum.at.vnr\nstdnum.at.vnr.validate(x)',
                       'import stdnum.at.vnr as p\np.is_valid(x)',
                       'from stdnum.at import vnr as p\np.is_valid(x)',
                       'from stdnum.at.vnr import validate as check\ncheck(x)',
                       'from custom import is_valid_vnr\nis_valid_vnr(x)',
                       'obj.check_vnr(x)', 'verify_vnr(x)', 'validate_at_vnr(x)',
                       'validate_austrian_vnr(x)', 'validate_versicherungsnummer(x)',
                       'validate_svnr(x)', 'validate_vsnr(x)'):
            self.assertTrue(evidence(source), source)
        for source in ('from stdnum.at.vnr import validate\nvalidate = other\nvalidate(x)',
                       'from stdnum.at import vnr\nvnr: object = other\nvnr.validate(x)',
                       'from stdnum.at.vnr import validate as validate_vnr\nvalidate_vnr = other\nvalidate_vnr(x)',
                       'def validate(x): pass\nvalidate(x)',
                       'import stdnum.de.vnr\nstdnum.de.vnr.validate(x)',
                       'from stdnum.de.vnr import validate_vnr\nvalidate_vnr(x)',
                       'import stdnum.de.vnr as p\np.check_vnr(x)', 'broken !'):
            self.assertFalse(evidence(source), source)

    def test_findings_and_cli(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'README.md').write_text('We validate Austrian VNR.\n')
            self.assertEqual(audit(root)['findings'][0]['severity'], 'HIGH')
            (root / 'tests').mkdir()
            (root / 'tests/test_sample.py').write_text('from stdnum.at.vnr import validate\nvalidate(x)\n')
            self.assertEqual(audit(root)['findings'][0]['severity'], 'MEDIUM')
            cmd = [sys.executable, '-m', 'at_vnr_validation_claim_audit', 'audit', temp]
            env = dict(os.environ, PYTHONPATH=str(ROOT / 'src'))
            def run(*args):
                return subprocess.run(cmd + list(args), env=env, text=True, capture_output=True)
            finding = 'documented-at-vnr-validation-claim-false'
            self.assertEqual(run().returncode, 2)
            self.assertEqual(run('--fail-on', finding).returncode, 1)
            self.assertEqual(run('--ignore', finding).returncode, 0)
            self.assertEqual(json.loads(run('--json', '--verbose').stdout)['findings'][0]['id'], finding)
            (root / 'app.py').write_text('from stdnum.at.vnr import is_valid\nis_valid(x)\n')
            (root / 'README.md').write_text('It does not validate Austrian VNR.\n')
            self.assertEqual(audit(root)['findings'][0]['id'], 'documented-no-at-vnr-validation-claim-false')
            self.assertEqual(audit(root)['findings'][0]['severity'], 'HIGH')
            self.assertEqual(run().returncode, 2)
            self.assertEqual(run('--bad').returncode, 1)
            self.assertEqual(subprocess.run([sys.executable, '-m', 'at_vnr_validation_claim_audit', 'audit', str(root / 'missing')], env=env, capture_output=True).returncode, 1)

    def test_self_audit(self):
        self.assertFalse(audit(ROOT)['findings'])
        self.assertEqual(claims(prose((ROOT / 'README.md').read_text())), (False, False))

    def test_version(self):
        env = dict(os.environ, PYTHONPATH=str(ROOT / 'src'))
        result = subprocess.run([sys.executable, '-m', 'at_vnr_validation_claim_audit', '--version'], env=env, text=True, capture_output=True)
        self.assertEqual((result.returncode, result.stdout.strip()), (0, '0.1.0'))


@unittest.skipUnless(importlib.util.find_spec('stdnum'), 'python-stdnum not installed')
class LiveFacts(unittest.TestCase):
    def test_vnr(self):
        from stdnum.at import vnr
        from stdnum.exceptions import InvalidFormat, InvalidLength, InvalidChecksum
        for name in ('validate', 'is_valid', 'compact', 'clean', 'calc_check_digit'):
            self.assertTrue(callable(getattr(vnr, name)))
        for name in ('format', 'info', 'split', 'mask', 'checksum', 'get_birth_date'):
            self.assertFalse(hasattr(vnr, name))
        for value, expected in (('1237010180', '1237010180'), ('1237 010180', '1237010180'),
                                ('1237  010180', '1237010180'), (' 1237010180 ', '1237010180'),
                                ('１２３７０１０１８０', '1237010180'), ('9999999999', '9999999999'),
                                ('1237311231', '1237311231')):
            with self.subTest(value=value):
                self.assertEqual(vnr.compact(value), expected)
                self.assertEqual(vnr.validate(value), expected)
                self.assertTrue(vnr.is_valid(value))
        for exc, values in ((InvalidFormat, ('', 'abcdefghij', '1237a10180', '12345678a', '1237-010180', '1237.010180', '1237/010180', '0007010180', '000701018')),
                            (InvalidLength, ('123', '123701018', '12370101800')),
                            (InvalidChecksum, ('2237010180', '1238010180', '1234567890'))):
            for value in values:
                with self.subTest(value=value):
                    with self.assertRaises(exc):
                        vnr.validate(value)
                    self.assertFalse(vnr.is_valid(value))
        for value, expected in (('1237010180', '7'), ('1230010180', '7'), ('1239010180', '7'), ('123701018', '7'), ('', '0'), ('123', '0')):
            self.assertEqual(vnr.calc_check_digit(value), expected)
        with self.assertRaises(ValueError):
            vnr.calc_check_digit('123x010180')
        self.assertNotEqual(vnr.calc_check_digit('123010180'), '7')


if __name__ == '__main__':
    unittest.main()

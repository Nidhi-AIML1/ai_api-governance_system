"""Saare tests ek saath chalata hai.
Chalane ke liye (backend folder se):  python run_tests.py
"""
import glob
import os
import subprocess
import sys
import tempfile

BASE = os.path.dirname(os.path.abspath(__file__))
TESTS_DIR = os.path.join(BASE, "tests")
sys.path.insert(0, TESTS_DIR)

from database_fixture import assert_isolated_database_url

files = sorted(glob.glob(os.path.join(BASE, "tests", "test_*.py")))
failed = []

for path in files:
    name = os.path.basename(path)
    with tempfile.TemporaryDirectory(prefix="governance-test-") as test_dir:
        database_url = "sqlite:///" + os.path.join(test_dir, "governance-test.db").replace("\\", "/")
        assert_isolated_database_url(database_url)
        test_env = os.environ.copy()
        test_env["DATABASE_URL"] = database_url
        test_env["GOVERNANCE_TEST_DATABASE_URL"] = database_url
        test_env["GOVERNANCE_TEST_MODE"] = "1"
        test_env["GOVERNANCE_AUTOSCAN"] = "0"
        proc = subprocess.run(
            [sys.executable, path],
            cwd=BASE,
            env=test_env,
            capture_output=True,
            text=True,
        )
    lines = [l for l in (proc.stdout or "").strip().splitlines() if l.strip()]
    ok = proc.returncode == 0
    print(("PASS  " if ok else "FAIL  ") + name + ("" if ok else "   <- " + (lines[-1] if lines else "no output")))
    if not ok:
        failed.append(name)
        print((proc.stderr or "").strip()[-800:])

print()
print(f"{len(files) - len(failed)} of {len(files)} test files passed")
sys.exit(1 if failed else 0)
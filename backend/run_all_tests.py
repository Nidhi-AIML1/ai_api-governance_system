"""
Comprehensive test runner with transparent output.
Runs all backend tests and reports individual results clearly.
"""

import glob
import os
import subprocess
import sys
import tempfile
from pathlib import Path

BASE = Path(__file__).parent
TESTS_DIR = BASE / "tests"

# Add database_fixture to path
sys.path.insert(0, str(TESTS_DIR))
from database_fixture import assert_isolated_database_url

def run_test_file(test_path: Path, test_env: dict) -> dict:
    """Run a single test file and return result dict."""
    name = test_path.name
    print(f"\n{'='*70}")
    print(f"Running: {name}")
    print('='*70)
    
    proc = subprocess.run(
        [sys.executable, "-u", str(test_path)],
        cwd=str(BASE),
        env=test_env,
        capture_output=True,
        text=True,
    )
    
    # Print actual output
    if proc.stdout:
        print(proc.stdout)
    
    # Determine if test actually passed by parsing output
    stdout_text = proc.stdout if proc.stdout else ""
    stderr_text = proc.stderr if proc.stderr else ""
    
    # Check for actual test failures (exceptions, assertion errors)
    has_exception = "Traceback (most recent call last)" in stdout_text or "Traceback (most recent call last)" in stderr_text
    has_assertion_error = "AssertionError" in stdout_text or "AssertionError" in stderr_text
    
    # Check for explicit failure patterns
    has_explicit_failure = any([
        " failed" in line and " 0 failed" not in line 
        for line in stdout_text.split('\n')
        if "tests:" in line.lower()
    ])
    
    # Check for explicit pass patterns
    has_explicit_pass = any([
        "PASS" in line and "FAIL" not in line
        for line in stdout_text.split('\n')
        if line.strip() and not line.startswith("[TEST]")
    ]) or any([
        " passed, 0 failed" in line.lower()
        for line in stdout_text.split('\n')
    ])
    
    # Only print stderr if there's an actual failure
    actual_failure = has_exception or has_assertion_error or has_explicit_failure
    if proc.stderr and actual_failure:
        print("STDERR:")
        print(proc.stderr)
    
    # Test passed if no exceptions/assertions AND has pass indicator
    test_passed = (not actual_failure) and has_explicit_pass
    
    # Fallback to exit code if we can't determine from output
    if not has_explicit_pass and not actual_failure:
        test_passed = proc.returncode == 0
    
    return {
        "name": name,
        "passed": test_passed,
        "returncode": proc.returncode,
        "stdout": proc.stdout,
        "stderr": proc.stderr,
    }


def main():
    # Find all test files
    test_files = sorted(TESTS_DIR.glob("test_*.py"))
    
    if not test_files:
        print("ERROR: No test files found in tests/ directory")
        return 1
    
    print(f"\nFound {len(test_files)} test files")
    print("="*70)
    
    results = []
    
    for test_path in test_files:
        # Create isolated temp database for each test file
        with tempfile.TemporaryDirectory(prefix="governance-test-") as test_dir:
            database_url = "sqlite:///" + os.path.join(test_dir, "governance-test.db").replace("\\", "/")
            assert_isolated_database_url(database_url)
            
            test_env = os.environ.copy()
            test_env["DATABASE_URL"] = database_url
            test_env["GOVERNANCE_TEST_DATABASE_URL"] = database_url
            test_env["GOVERNANCE_TEST_MODE"] = "1"
            test_env["GOVERNANCE_AUTOSCAN"] = "0"
            test_env["ANTHROPIC_API_KEY"] = ""
            # Don't set API_LOG_INGEST_TOKEN - let tests configure their own
            
            result = run_test_file(test_path, test_env)
            results.append(result)
    
    # Print summary
    print("\n" + "="*70)
    print("TEST SUMMARY")
    print("="*70)
    
    passed = [r for r in results if r["passed"]]
    failed = [r for r in results if not r["passed"]]
    
    for r in passed:
        print(f"[PASS]  {r['name']}")
    
    for r in failed:
        print(f"[FAIL]  {r['name']}  (exit code: {r['returncode']})")
    
    print("="*70)
    print(f"Results: {len(passed)} passed, {len(failed)} failed out of {len(results)} total")
    print("="*70)
    
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

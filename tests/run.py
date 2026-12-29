"""Runs the Python tests side by side. Usage: python tests/run.py [part of a name ...]"""
import os
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]


def cases(suite):
    for item in suite:
        yield from cases(item) if isinstance(item, unittest.TestSuite) else [item]


def run(case):
    result, started = unittest.TestResult(), time.perf_counter()
    unittest.TestSuite([case]).run(result)
    return case, result, time.perf_counter() - started


def main():
    os.environ["STUDIO_LOCAL"] = tempfile.mkdtemp(prefix="studio-local-")       # no test may change which folder the real program opens
    wanted = sys.argv[1:]
    found = [case for case in cases(unittest.defaultTestLoader.discover(HERE)) if not wanted or any(part in case.id() for part in wanted)]
    started, failed, skipped = time.perf_counter(), 0, 0
    with ThreadPoolExecutor(12) as pool:
        for case, result, seconds in pool.map(run, found):
            bad = result.errors + result.failures
            failed, skipped = failed + bool(bad), skipped + len(result.skipped)
            if bad or seconds > 15:
                print(f"{'FAILED' if bad else 'slow'} {case.id()} {seconds:.1f} s", *(text for _, text in bad), sep="\n")
    print(f"{len(found)} tests, {failed} failed, {skipped} skipped, {time.perf_counter() - started:.1f} s")
    sys.exit(bool(failed or not found))


if __name__ == "__main__":      # a process that a test starts reads this file too
    main()

"""Minimal runtime harness copied into the independent test container."""
import contextlib
import io
import json
import sys
import time
import unittest
import urllib.error
import urllib.request


class Result(unittest.TestResult):
    def __init__(self):
        super().__init__()
        self.passed = []

    def addSuccess(self, test):
        super().addSuccess(test)
        self.passed.append(test.id())


def healthy():
    for _ in range(30):
        try:
            with urllib.request.urlopen("http://127.0.0.1:8080/health", timeout=0.5) as response:
                if response.status == 200:
                    return True
        except (OSError, urllib.error.URLError):
            pass
        time.sleep(0.2)
    return False


def main():
    report = {"passed": [], "failures": {}, "health": healthy()}
    if report["health"]:
        result = Result()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            unittest.defaultTestLoader.discover("/suite").run(result)
        report["passed"] = result.passed
        report["failures"] = {case.id(): detail[-3000:] for case, detail in
                              result.failures + result.errors + result.skipped}
        for case in result.unexpectedSuccesses:
            report["failures"][case.id()] = "unexpected success"
    else:
        report["failures"]["startup"] = "No HTTP 200 from /health before the readiness deadline"
    print(json.dumps(report))
    return int(bool(report["failures"]) or not report["passed"])


if __name__ == "__main__":
    sys.exit(main())

import csv
import tempfile
import unittest
from pathlib import Path

from campinfo import cli

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "examples"
US_IDS = ["232805", "10124502", "234039"]   # Mono Hot Springs, Azalea, Manzanita Lake
CA_IDS = ["797", "453", "1119"]             # Bidwell Canyon, D.L. Bliss Lower Pine, Millerton Rocky Point


def run_cli(*argv):
    logs = []
    code = cli.main([str(a) for a in argv], log=logs.append)
    return code, logs


def read_rows(path):
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


class TmpDirTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def write(self, name, text):
        path = self.tmp / name
        path.write_text(text)
        return path

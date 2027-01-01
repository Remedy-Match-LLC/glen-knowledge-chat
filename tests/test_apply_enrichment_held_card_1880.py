"""Card 1880 (Glen, approved 2027-01-01): apply_enrichment.py refuses to write the real
catalogue until its 61 drifted ingredient lists are reconciled. Tests that point the
script at a temporary copy still run it."""
import hashlib
import os
import shutil
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import apply_enrichment as ae  # noqa: E402

REAL = os.path.join(ROOT, "data", "products.json")


def _md5(path):
    return hashlib.md5(open(path, "rb").read()).hexdigest()


def test_the_hold_is_on():
    assert ae.HELD_CARD_1880 is True


def test_running_the_script_refuses_and_writes_nothing():
    before = _md5(REAL)
    r = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "apply_enrichment.py")],
                       capture_output=True, text=True, cwd=ROOT)
    assert r.returncode != 0
    assert "card 1880" in (r.stderr + r.stdout)
    assert _md5(REAL) == before


def test_main_refuses_on_the_real_catalogue():
    before = _md5(REAL)
    with pytest.raises(SystemExit) as e:
        ae.main()
    assert "card 1880" in str(e.value)
    assert _md5(REAL) == before


def test_a_temporary_copy_still_runs(tmp_path, monkeypatch):
    for name, attr in (("products.json", "PRODUCTS"), ("products-enrich-clean.json", "CLEAN"),
                       ("products-manual-corrections.json", "CORRECTIONS")):
        shutil.copy(os.path.join(ROOT, "data", name), tmp_path / name)
        monkeypatch.setattr(ae, attr, str(tmp_path / name))
    ae.main()

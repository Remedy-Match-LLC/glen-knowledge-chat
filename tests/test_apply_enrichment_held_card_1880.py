"""Card 1880 (Glen, approved 2027-01-01): apply_enrichment.py refuses to write the real
catalogue until its 61 drifted ingredient lists are reconciled. Tests that point the
script at a temporary copy still run it.

The two refusal tests block every write at open() first, so a regression of the hold fails the test
without rewriting the real data/products.json."""
import hashlib
import json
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


def _no_writes(monkeypatch):
    # Block at open(): opening for "w" truncates the file before json.dump is reached.
    import builtins
    real_open = builtins.open

    def guarded(path, mode="r", *a, **k):
        if "w" in mode or "a" in mode or "+" in mode:
            raise AssertionError("apply_enrichment tried to write %s" % path)
        return real_open(path, mode, *a, **k)
    monkeypatch.setattr(ae, "open", guarded, raising=False)


def test_running_the_script_refuses_and_writes_nothing(tmp_path):
    # Run it as a person would, but through a wrapper that blocks every write at open().
    wrapper = tmp_path / "run.py"
    wrapper.write_text(
        "import builtins, runpy, sys\n"
        "_open = builtins.open\n"
        "def _guard(path, mode='r', *a, **k):\n"
        "    if any(c in mode for c in 'wa+'):\n"
        "        raise SystemExit('WROTE: hold is off')\n"
        "    return _open(path, mode, *a, **k)\n"
        "builtins.open = _guard\n"
        f"sys.argv = [{os.path.join(ROOT, 'scripts', 'apply_enrichment.py')!r}]\n"
        f"runpy.run_path({os.path.join(ROOT, 'scripts', 'apply_enrichment.py')!r}, run_name='__main__')\n")
    before = _md5(REAL)
    r = subprocess.run([sys.executable, str(wrapper)], capture_output=True, text=True, cwd=ROOT)
    out = r.stderr + r.stdout
    assert r.returncode != 0
    assert "card 1880" in out and "WROTE" not in out
    assert _md5(REAL) == before


def test_main_refuses_on_the_real_catalogue(monkeypatch):
    _no_writes(monkeypatch)
    before = _md5(REAL)
    with pytest.raises(SystemExit) as e:
        ae.main()
    assert "card 1880" in str(e.value)
    assert _md5(REAL) == before


def test_a_temporary_copy_still_runs_and_writes(tmp_path, monkeypatch):
    for name, attr in (("products.json", "PRODUCTS"), ("products-enrich-clean.json", "CLEAN"),
                       ("products-manual-corrections.json", "CORRECTIONS")):
        shutil.copy(os.path.join(ROOT, "data", name), tmp_path / name)
        monkeypatch.setattr(ae, attr, str(tmp_path / name))
    seed = json.load(open(tmp_path / "products.json", encoding="utf-8"))
    seed.pop("_enriched", None)
    json.dump(seed, open(tmp_path / "products.json", "w", encoding="utf-8"))
    ae.main()
    assert "_enriched" in json.load(open(tmp_path / "products.json", encoding="utf-8"))

"""A sincronização do motor não apaga o que só existe nele (21/12/2026, sincronização #20)."""
import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts' / 'montar_repo_publico.py'


def test_acusa_arquivo_que_so_o_motor_tem(tmp_path):
    if not SCRIPT.exists():
        pytest.skip('o montador só existe no repositório dos dados')
    spec = importlib.util.spec_from_file_location('montar', SCRIPT)
    montar = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(montar)
    for base, nomes in (('arvore', ['a.py']), ('motor', ['a.py', 'scripts/podcast.py', '.git/config'])):
        for n in nomes:
            (tmp_path / base / n).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / base / n).write_text('x')
    assert montar.so_no_motor(tmp_path / 'arvore', tmp_path / 'motor') == ['scripts/podcast.py']

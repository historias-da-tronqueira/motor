"""No motor público, números do canal não vão para o log (que qualquer pessoa lê)."""
from tronqueira import config


def test_repositorio_dos_dados_imprime_o_detalhe(monkeypatch, capsys):
    monkeypatch.setenv('GITHUB_REPOSITORY', 'dono/dados')
    monkeypatch.setenv('TRONQUEIRA_REPO_DADOS', 'dono/dados')
    assert not config.em_repositorio_publico()
    config.registrar('CTR 2,1%', 'omitido')
    assert capsys.readouterr().out.strip() == 'CTR 2,1%'


def test_motor_publico_omite_o_detalhe(monkeypatch, capsys):
    monkeypatch.setenv('GITHUB_REPOSITORY', 'org/motor')
    monkeypatch.setenv('TRONQUEIRA_REPO_DADOS', 'dono/dados')
    assert config.em_repositorio_publico()
    config.registrar('CTR 2,1%', 'omitido')
    assert capsys.readouterr().out.strip() == 'omitido'


def test_fora_do_actions_imprime(monkeypatch, capsys):
    monkeypatch.delenv('GITHUB_REPOSITORY', raising=False)
    assert not config.em_repositorio_publico()
    config.registrar('custo R$ 5,15', 'omitido')
    assert capsys.readouterr().out.strip() == 'custo R$ 5,15'

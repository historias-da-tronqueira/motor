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


def test_motor_publico_sem_o_secret_dos_dados_continua_publico(monkeypatch):
    monkeypatch.setenv('GITHUB_REPOSITORY', 'historias-da-tronqueira/motor')
    monkeypatch.setenv('TRONQUEIRA_REPO_DADOS', 'historias-da-tronqueira/motor')   # REPO_DADOS ausente
    assert config.em_repositorio_publico()


def test_testes_dos_workflows_rodam_sem_token():
    """R2: a etapa de testes não recebe o token dos dados (o job inteiro tem GH_TOKEN)."""
    from pathlib import Path
    for wf in ('produzir.yml', 'cortes_extras_lote.yml'):
        texto = Path('.github/workflows', wf).read_text()
        bloco = texto.split('- name: Testes', 1)[1].split('- name:', 1)[0]
        assert "GH_TOKEN: ''" in bloco and "GITHUB_TOKEN: ''" in bloco, wf

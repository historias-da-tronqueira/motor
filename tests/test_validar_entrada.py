"""Zip incompleto vira relatório de ERROS, não exceção que derruba o workflow (auditoria S03-11)."""
import zipfile

from scripts.validar_entrada import relatorio


def test_zip_sem_arquivos_obrigatorios_gera_relatorio_de_erros(tmp_path):
    z = tmp_path / 'lote42_pesquisa.zip'
    with zipfile.ZipFile(z, 'w') as f:
        f.writestr('LEIA-ME.txt', 'incompleto')
    lote, texto, ok = relatorio(z)
    assert lote == '42' and ok is False
    assert 'Lote 42' in texto

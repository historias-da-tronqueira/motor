"""Verificação diária da saúde do META_PAGE_TOKEN (só leitura). Chamada por verificar_contas.yml.

    python3 scripts/saude_meta.py [--solicitacao arquivo.md]

Saída 0: funcionando, ou falha temporária da Meta (tenta de novo no dia seguinte, sem acionar o titular).
Saída 3: precisa do titular. O texto da solicitação única vai para --solicitacao, e o workflow abre ou atualiza
o aviso no repositório dos dados. Nenhum token, chave ou ID de conta aparece na saída.
"""
import argparse
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tronqueira import saude_meta  # noqa: E402


def main(argv=None, env=None, espera=time.sleep):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--solicitacao', type=Path, help='onde gravar a solicitação ao titular, se houver')
    args = p.parse_args(argv)
    env = os.environ if env is None else env
    resultado = saude_meta.diagnosticar(env)
    if resultado['estado'] == 'transitorio':
        espera(5)
        resultado = saude_meta.diagnosticar(env)
    texto = saude_meta.relatorio(resultado)
    print(texto)
    if env.get('GITHUB_STEP_SUMMARY'):
        with open(env['GITHUB_STEP_SUMMARY'], 'a', encoding='utf-8') as arquivo:
            arquivo.write(texto)
    pedido = saude_meta.solicitacao(resultado)
    if args.solicitacao:
        if pedido:
            args.solicitacao.write_text(pedido, encoding='utf-8')
        elif args.solicitacao.exists():
            args.solicitacao.unlink()
    return 3 if pedido else 0


if __name__ == '__main__':
    raise SystemExit(main())

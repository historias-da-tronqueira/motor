"""Backup do banco de estado e teste de restauração (auditoria S17-13, S20-18, S20-34).

    backup_estado.py fotografar --banco estado/tronqueira.db --destino backup/ [--origem SHA]
    backup_estado.py testar --arquivo backup/estado-X.db.gz --manifesto backup/estado-X.json [--atual estado/tronqueira.db]

`testar` sai com código 1 se a restauração falhar: o workflow fica vermelho e o alerta aparece."""
import argparse
import json
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
from tronqueira import backup as B  # noqa: E402


def main():
    a = argparse.ArgumentParser()
    sub = a.add_subparsers(dest='acao', required=True)
    f = sub.add_parser('fotografar')
    f.add_argument('--banco', required=True)
    f.add_argument('--destino', required=True)
    f.add_argument('--origem', default='')
    t = sub.add_parser('testar')
    t.add_argument('--arquivo', required=True)
    t.add_argument('--manifesto', required=True)
    t.add_argument('--atual')
    args = a.parse_args()
    if args.acao == 'fotografar':
        m = B.fotografar(Path(args.banco), Path(args.destino), args.origem)
        print(f"backup {m['arquivo']}: {m['bytes']} bytes, sha256 {m['sha256'][:16]}…, "
              f"{sum(m['contagens'].values())} linhas em {len(m['contagens'])} tabelas")
        return
    manifesto = json.loads(Path(args.manifesto).read_text(encoding='utf-8'))
    r = B.testar_restauracao(Path(args.arquivo), manifesto)
    print(('RESTAURAÇÃO OK' if r['ok'] else 'RESTAURAÇÃO FALHOU') + f" — {manifesto['arquivo']}")
    for e in r['erros']:
        print('  ERRO', e)
    if args.atual:
        for av in B.comparar_com_atual(manifesto, Path(args.atual)):
            print('  AVISO', av)
    if not r['ok']:
        sys.exit(1)


if __name__ == '__main__':
    main()

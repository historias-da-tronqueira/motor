"""Junta duas versões do banco de estado que saíram da mesma leitura.

    fundir_estado.py <lido.db> <local.db> <remoto.db>      → grava a junção em <local.db>

A produção leva até 1 hora entre ler e gravar; os Reels gravam de hora em hora. Antes, quem chegava por último parava e
perdia tudo o que tinha registrado, gasto inclusive (visto o risco em 25/12/2026). Aqui o que este processo mudou desde
a leitura é aplicado sobre o que está na branch. Se os dois mudaram a MESMA linha de modos diferentes, não há junção
segura: sai com código 3 e nada é escrito."""
import shutil
import sqlite3
import sys


class Conflito(Exception):
    pass


def _q(nome: str) -> str:
    return '"' + nome.replace('"', '""') + '"'


def _tabelas(con) -> dict:
    return {n: s for n, s in con.execute("SELECT name, sql FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}


def _ler(con, tabela: str, colunas: list, chave: list) -> dict:
    """{chave: linha}. Sem chave primária, a própria linha é a chave, com a contagem de repetidas."""
    saida = {}
    for r in con.execute(f"SELECT {', '.join(_q(c) for c in colunas)} FROM {_q(tabela)}"):
        if chave:
            saida[tuple(r[colunas.index(c)] for c in chave)] = tuple(r)
        else:
            saida[tuple(r)] = saida.get(tuple(r), 0) + 1
    return saida


def fundir(lido: str, local: str, remoto: str) -> dict:
    """Altera o arquivo `remoto` com as mudanças locais. Devolve {tabela: linhas aplicadas}."""
    a, b, c = (sqlite3.connect(x) for x in (lido, local, remoto))
    feitas, base, atual = {}, _tabelas(a), _tabelas(c)
    try:
        for t, sql in _tabelas(b).items():
            info = b.execute(f'PRAGMA table_info({_q(t)})').fetchall()
            cols, chave = [i[1] for i in info], [i[1] for i in sorted((i for i in info if i[5]), key=lambda i: i[5])]
            if t not in atual:
                c.execute(sql)
            tem = [i[1] for i in c.execute(f'PRAGMA table_info({_q(t)})')]
            for i in info:
                if i[1] not in tem:
                    c.execute(f'ALTER TABLE {_q(t)} ADD COLUMN {_q(i[1])} {i[2]}')
            col_base = [i[1] for i in a.execute(f'PRAGMA table_info({_q(t)})')] if t in base else []
            antes = _ler(a, t, cols, chave) if col_base == cols else {}
            if t in base and col_base != cols:
                raise Conflito(f'{t}: colunas mudaram durante a execução')
            meu, dele = _ler(b, t, cols, chave), _ler(c, t, cols, chave)
            inserir = f"INSERT INTO {_q(t)} ({', '.join(_q(x) for x in cols)}) VALUES ({', '.join('?' * len(cols))})"
            n = 0
            if not chave:
                for linha, q in meu.items():
                    for _ in range(q - antes.get(linha, 0)):
                        c.execute(inserir, linha)
                        n += 1
                feitas[t] = n
                continue
            onde = ' AND '.join(f'{_q(x)} IS ?' for x in chave)
            auto = 'AUTOINCREMENT' in (sql or '').upper()
            for k, linha in meu.items():
                if antes.get(k) == linha:
                    continue
                if k not in antes and auto:        # número sequencial: os dois criaram o mesmo número para coisas diferentes
                    livres = [x for x in cols if x not in chave]
                    c.execute(f"INSERT INTO {_q(t)} ({', '.join(_q(x) for x in livres)}) VALUES ({', '.join('?' * len(livres))})",
                              [linha[cols.index(x)] for x in livres])
                elif dele.get(k) == linha:
                    continue
                elif dele.get(k) != antes.get(k):
                    raise Conflito(f'{t} {k}: mudou aqui e na branch')
                else:
                    c.execute(f'DELETE FROM {_q(t)} WHERE {onde}', k)
                    c.execute(inserir, linha)
                n += 1
            for k in antes.keys() - meu.keys():
                if k in dele and dele[k] != antes[k]:
                    raise Conflito(f'{t} {k}: apagado aqui e mudado na branch')
                c.execute(f'DELETE FROM {_q(t)} WHERE {onde}', k)
                n += 1
            feitas[t] = n
        if c.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
            raise Conflito('a junção não passou no integrity_check')
        c.commit()
    except BaseException:
        c.rollback()
        raise
    finally:
        for x in (a, b, c):
            x.close()
    return {t: n for t, n in feitas.items() if n}


if __name__ == '__main__':
    lido, local, remoto = sys.argv[1:4]
    try:
        r = fundir(lido, local, remoto)
    except Conflito as e:
        print(f'estado: não dá para juntar: {e}', file=sys.stderr)
        sys.exit(3)
    shutil.copyfile(remoto, local)
    print('estado: juntado com o que outra tarefa gravou no meio: ' + (', '.join(f'{t} {n}' for t, n in r.items()) or 'nada a aplicar'))

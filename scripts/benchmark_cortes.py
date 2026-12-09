"""Benchmark local e cego. Nunca usa rede, banco de produção ou credenciais."""
import argparse
import hashlib
import json
import secrets
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tronqueira import selecao_cortes as S  # noqa: E402


def ler(p):
    return json.loads(Path(p).read_text(encoding="utf-8"))


def gravar(p, obj):
    # Não sobrescrever pacote/chave/resultado previamente selados.
    with Path(p).open("x", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2, allow_nan=False)
        f.write("\n")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sp = p.add_subparsers(dest="acao", required=True)
    prep = sp.add_parser("preparar")
    prep.add_argument("--pasta", action="append", required=True, help="pasta de release local; repetir")
    prep.add_argument("--pacote", required=True)
    prep.add_argument("--chave", required=True)
    av = sp.add_parser("avaliar")
    for k in ("pacote", "chave", "pareceres", "saida"):
        av.add_argument("--" + k, required=True)
    av.add_argument("--lote-muse")
    av.add_argument("--vinculos")
    a = p.parse_args()
    if a.acao == "preparar":
        todos, exclusoes, fontes = [], [], []
        for pasta in map(Path, a.pasta):
            rot = ler(pasta / "roteiro.json")
            tl = ler(pasta / "video_1080p.timeline.json")
            arq = pasta / "cortes" / "cortes.json"
            if not arq.is_file():
                arq = pasta / "cortes__cortes.json"
            fontes.append({'episodio': rot['episode_id'], 'arquivos': {
                str(f.relative_to(pasta)): hashlib.sha256(f.read_bytes()).hexdigest()
                for f in (pasta / 'roteiro.json', pasta / 'video_1080p.timeline.json', arq)}})
            r = S.catalogar(rot, tl, ler(arq))
            todos.extend(r["candidatos"])
            exclusoes.extend({"episodio": rot["episode_id"], **x} for x in r["excluidos"])
        if Path(a.pacote).resolve() == Path(a.chave).resolve() or Path(a.pacote).exists() or Path(a.chave).exists():
            p.error("destinos devem ser distintos e novos")
        pacote, chave = S.pacote_cego(todos, secrets.token_hex(16))
        gravar(a.pacote, pacote)
        gravar(a.chave, S.selar(pacote, chave, fontes, exclusoes))
        print(f"{len(todos)} candidatos; {len(exclusoes)} exclusões. Chave privada separada.")
    else:
        if bool(a.lote_muse) != bool(a.vinculos):
            p.error("--lote-muse e --vinculos devem vir juntos")
        pacote = ler(a.pacote)
        chave = S.conferir_pacote(pacote, ler(a.chave))
        r = S.pontuar(pacote, ler(a.pareceres))
        out = {"rubrica": S.RUBRICA, "avaliacoes": r, "selecao": S.recomendar(chave, r)}
        if a.lote_muse:
            out["calibracao"] = S.calibrar(ler(a.lote_muse), chave, r, ler(a.vinculos))
        gravar(a.saida, out)


if __name__ == "__main__":
    main()

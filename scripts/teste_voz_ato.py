"""Teste da voz de um ato com a direção separada do texto (API Interactions) e alinhamento pelo Whisper.

Mede o que importa para o roteiro e para o corte:
  - se a voz leu alguma coisa que não é do roteiro (instrução, etiqueta de pausa);
  - a velocidade real da narração (palavras do roteiro por minuto de fala);
  - a duração de cada bloco depois do corte.

Uso: python scripts/teste_voz_ato.py --roteiro docs/piloto/roteiro_I05.json --ato 1 --estilos "pausado|..." --saida saida
Cada estilo é um pedido de voz (~R$ 0,15 por ato de 160 palavras). Teto: 4 pedidos.
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
from tronqueira import alinhamento, midia   # noqa: E402

MAX_PEDIDOS = 4


def main():
    a = argparse.ArgumentParser()
    a.add_argument('--roteiro', default='docs/piloto/roteiro_I05.json')
    a.add_argument('--ato', type=int, default=1)
    a.add_argument('--estilos', default='', help='estilos separados por |; vazio = o estilo do canal')
    a.add_argument('--saida', default='saida_voz_ato')
    args = a.parse_args()
    saida = Path(args.saida)
    saida.mkdir(parents=True, exist_ok=True)
    rot = json.loads((RAIZ / args.roteiro).read_text(encoding='utf-8'))
    blocos = [b for b in rot['blocos'] if b.get('ato', 1) == args.ato]
    texto = midia.VOZ_PAUSA_ENTRE_BLOCOS.join(b['narracao'] for b in blocos)
    npal = sum(len(b['narracao'].split()) for b in blocos)
    estilos = [e.strip() for e in args.estilos.split('|') if e.strip()] or [midia.VOZ_ESTILO]
    resumo = []
    for i, estilo in enumerate(estilos[:MAX_PEDIDOS], 1):
        midia.VOZ_ESTILO = estilo
        wav = saida / f'estilo{i}.wav'
        resp = midia._post('interactions', midia._pedido_voz(texto))
        midia._gravar_wav(*midia._audio_da_resposta(resp), wav)
        total = midia._duracao(wav)
        transc = alinhamento.transcrever(wav)
        r = alinhamento.alinhar([b['narracao'] for b in blocos], transc, total)
        c = r['cortes']
        fala_s = transc[-1][2] - transc[r['sobras_inicio']][1] if transc else total
        item = {'estilo': estilo, 'arquivo': wav.name, 'duracao_s': round(total, 1),
                'tokens': midia._tokens_audio(resp, total),
                'palavras_roteiro': npal, 'ppm_fala': round(npal / fala_s * 60) if fala_s else None,
                'casadas': r['casadas'], 'leu_antes_do_texto': r['texto_sobras_inicio'],
                'palavras_fora_do_roteiro': r['sobras'],
                'blocos': [{'ordem': b['ordem'], 'inicio': round(c[k], 2), 'dur_s': round(c[k + 1] - c[k], 1),
                            'palavras': len(b['narracao'].split())} for k, b in enumerate(blocos)],
                'transcricao': ' '.join(w[0] for w in transc)}
        resumo.append(item)
        subprocess.run(['ffmpeg', '-y', '-v', 'error', '-i', str(wav), '-b:a', '96k', str(wav.with_suffix('.mp3'))], check=True)
        print(json.dumps({k: v for k, v in item.items() if k not in ('blocos', 'transcricao')}, ensure_ascii=False), flush=True)
    (saida / 'resumo.json').write_text(json.dumps(resumo, ensure_ascii=False, indent=1), encoding='utf-8')


if __name__ == '__main__':
    main()

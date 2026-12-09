# GROWTH-01.2 — Planejamento antecipado dos microarcos (sombra)

## Decisão e evidência
O lote retrospectivo do Muse sugere autonomia, conflito e retenção, sem comprovar causalidade. O motor já tem seleção por blocos, revisão cega narrativa (`revisao_corte.py`) e validação audiovisual. Este incremento atua antes da mídia: planeja candidatos na mesma chamada de escaleta, marca os blocos no mesmo pedido dos atos, valida o contrato e observa a realização após reescritas. Não duplica a revisão cega nem impõe pesos sem calibração.

## Contrato e integração
- Ativação explícita futura por `TRONQUEIRA_MICROARCOS=shadow` em ambiente autorizado, **desativado por padrão**. Resposta inesperada do modelo não ativa o recurso. Não alterar modo durante episódio/lote em andamento; nenhum workflow foi ativado ou alterado.
- Escaleta `microarcos_v1`: 0–3 candidatos com IDs M1–M3, ato, tipo de gancho, contexto, conflito, consequência, virada, desfecho e claim_ids utilizáveis. Plano inválido fica vazio no contexto dos atos; diagnóstico persistido. Nenhum candidato obrigatório, sem alteração da quantidade efetiva de cortes.
- Cada bloco pode marcar `microarco: {id, papel}` (abertura, progressao, recompensa), ou null. A marca é autodeclaração do modelo, não prova de qualidade. Verificar faixa contígua, ato, ordem, ausência de ritual, narração e sequência. Estimativa em palavras/minuto é apenas diagnóstico; janela final 61–90 s calculada com timeline real.
- Relatório `microarcos_v1` no roteiro: modo, versão, plano validado, mapeamentos, avisos. Recalcula após renumeração e reescrita da revisão, inclusive reaproveitamento. Roteiros legados não recebem rótulos inventados.
- Em `producao._cortar`, observa as faixas na timeline após seleção/revisão cega; escreve vínculo `microarco_planejado_v1` somente quando faixa é exata e a duração satisfaz os limites. Não muda o seletor, publicadores, CTA, agenda, regras de extras ou IDs de cortes. Desacordos ficam observáveis; não aproximar vínculo.
- Portão de fontes, continuidade, revisão narrativa e revisão cega continuam independentes; plano/mark não são aprovação factual. As marcações não entram em narração, imagens ou publicações.

## Validação
`python -m pytest -q tests/test_microarcos.py tests/test_roteiro.py tests/test_revisao.py tests/test_producao.py` (suíte existente e testes sintéticos). Nenhuma chamada extra ao modelo: as quatro operações do roteiro são preservadas; um pequeno aumento de tokens é esperado **somente em futura execução autorizada**, sem quantificação ainda.
Teste retrospectivo real e comparação D+1/D+7 dependem de identificação de cortes e contrato GROWTH-01.1. Não alimentar a aprendizagem, nem decidir limiares, antes de revisão e dados prospectivos. CI e revisão independente obrigatórias. PR independente de 01.1, sem merge automático; ativação posterior condicionada ao aceite de ambos.

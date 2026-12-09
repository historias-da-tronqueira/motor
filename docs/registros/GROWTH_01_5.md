# GROWTH-01.5 — Candidato integrado de homologação (não autorização)

## Consolidação e achados
Candidato sobre #4 com #1 como segundo pai. #2 e #3 já são ancestrais de #4. Comparação a main: cinco arquivos de #1 não se sobrepõem aos 19 arquivos de #2–#4; incorporação explícita dos blobs. Quatro CI anteriores concluídas com sucesso em 09/12/2026; nenhuma revisão independente registrada na consulta. Não mesclar automaticamente, não substituir os PRs de origem nem fechar suas discussões.

QA desta etapa detectou escape ASS duplicado (barra literal após a primeira linha; fade inválido), corrigido para um único escape no texto emitido. Variante parceiro identifica publicidade no vídeo além da legenda. O pacote cego agora confere também vínculo do texto/duração à identidade de faixa da chave e usa a validação completa do lote antes da calibração; evita aceitar chaves trocadas ou lote fora do contrato. Não torna hashes assinaturas nem comprova independência. Nenhuma integração produtiva de CTA ativada.

## Testes e evidências
- `python -m pytest -q tests/` no candidato consolidado (CI existente, sem alteração de workflow).
- `tests/test_homologacao_growth.py`: quarentena, validação de microarco, catálogo, blindagem, seleção, CTA, recibos, D+1/D+7, limites de promoção; fixtures identificadas, sem API. Cinco renders de quadro por FFmpeg/libass com fontes do motor em CI, verificação de escape e caixa visível. Não substitui teste audiovisual com trilha, imagens e narração reais.
- Prévia local conferida visualmente com fundo sintético e fonte substituta: antes com barra indevida, cinco variantes corrigidas. Não declarar aprovação visual de arquivos de produção.
- Lote real Muse de 17 registros (privado #251) e inventário de releases (#252) continuam fora do motor. Não inserir textos privados, mídia, chaves ou analytics no PR público. Download de releases privados não disponível no ambiente do conector; não inventar pareceres.
- `python scripts/homologar_growth.py --candidate-sha <sha> --evidencias <atestacoes.json> --lote <muse.json> --saida <novo.json>`. Lote descritivo entra apenas em SQLite :memory:; reexecução idempotente e exclusão D+1/D+7. Evidências começam como {}, cada chave dos portões pode receber {kind:"observed", status:"pass", candidate_sha:"<sha>", source_ref:"<referência verificável>"}. Atestações devem ser auditadas por humano; não basta preencher campos. Nenhum resultado autoriza gasto ou execução. Rodar local no ambiente privado para testar releases via benchmark_cortes.py conforme #252; recuperar narração/corte/timeline e validar identidade por recibo, não por título. Re-renderizar cópia de um ativo histórico com CTA, nunca substituir estoque. Conferir fonte real, enquadramento, legibilidade, contraste, fade, ausência de colisão com legenda e interface, áudio e duração, e comparar SHA/identidade antes/depois. Render completo e benchmark histórico pendentes.

## Portões de decisão (ordem, sem autorização automática)
| Fase | Evidências mínimas | Condição |
|---|---|---|
| técnico | CI do SHA consolidado, revisão Claude com resolução de apontamentos, compatibilidade legado, isolamento de custos | apenas candidato revisável |
| sombra | reconciliação dos IDs e versões de cortes, dois pareceres cegos independentes, QA visual em ativos reais, integração offline de manifestos/recibos do publicador vigente, rollback preservando estoque | observação sem alterar decisão |
| piloto | plano prospectivo selado, teto financeiro específico aprovado, consentimento explícito do titular, contas e rotas funcionais | um lote limitado autorizado separadamente; máximo três novos cortes por episódio conforme diretriz do titular, sem mexer nos extras já produzidos |
| comercial | MONET-01 H0/H1 e caminho válido, atribuição por destino comprovável, custos e divulgação comercial | só oferta homologada; publicidade sem promessa espiritual; não criar checkout nem reordenar bio automaticamente |
| promoção | coortes comparáveis D+1/D+7, custos e economia maduros, critérios/amostra definidos antes, revisão pós-piloto | decisão independente de manter, ajustar, reverter; nunca só por 17 Reels |

Ativar TRONQUEIRA_MICROARCOS=shadow e TRONQUEIRA_SELECAO_CORTES=shadow exclusivamente após aceite e consentimento; não ligar agora. Controlar orçamento e preservar identificadores e programação. Abortos: regressão de portões/fontes, incompatibilidade de publicação, ausência de rastreabilidade, efeito visual reprovado, gasto sem autorização ou oferta sem homologação. Reverter configuração/branch candidata, preservar releases/recibos e não reenviar. A seleção e comercial não podem ser promovidas por esta CLI. A ausência de dados é pendência, não zero nem aprovação.

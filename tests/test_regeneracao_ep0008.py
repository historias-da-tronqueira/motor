"""Teste local de contrato. Na raiz do projeto: python -m pytest -q tests/test_regeneracao_ep0008.py
A implementação anterior à correção deve falhar nas quatro transições.
"""
import copy
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import MagicMock, patch

from tronqueira import midia
from tronqueira.montagem import prompt_imagem


# EP-0008, roteiro v1 e pareceres r1/r2 do snapshot de 30/11/2026.
CASOS = {
    17: (
        "O homem de joelhos no meio da rua, as mãos abertas, gritando para o céu escuro. "
        "Portas fechadas ao redor, ninguém aparecendo. A poeira levantando em volta dele.",
        [
            ("A imagem mostra o homem de joelhos gritando na rua com poeira, mas há um poste de luz elétrico moderno ao fundo.", ["poste"]),
            ("A imagem retrata fielmente a cena pedida, mas apresenta um poste elétrico e fios ao fundo que configuram anacronismo.", ["poste", "fio"]),
        ],
    ),
    28: (
        "O homem de pé, de frente para a mulher, a poucos passos dela, os ombros caídos, "
        "a cabeça baixa. Ela imóvel, de braços junto ao corpo. Entre os dois, só a névoa e o chão de terra.",
        [
            ("A imagem mostra o homem e a mulher frente a frente com ombros caídos e braços ao longo do corpo na névoa, mas inclui um poste de luz e fios elétricos anacrônicos na rua.", ["poste", "fio"]),
            ("A imagem mostra o homem de cabeça baixa diante da mulher com névoa e chão de terra, mas há postes de luz modernos e bicicletas ao fundo que configuram anacronismo.", ["poste", "bicicleta"]),
        ],
    ),
}

# Vocabulário aceito para a instrução de exclusão em português ou inglês.
OBJETOS = {"poste": r"\b(?:postes?|poles?)\b", "fio": r"\b(?:fios?|cabos?|wires?|cables?)\b",
           "bicicleta": r"\b(?:bicicletas?|bicycles?|bikes?)\b"}
EXCLUIR = r"\b(?:remov\w*|retir\w*|exclu\w*|omit\w*|sem|evit\w*|without|avoid|no|não inclua|do not include)\b"


class RegeneracaoEP0008(unittest.TestCase):
    def test_retomada_le_apenas_o_ultimo_parecer_concluido_do_bloco(self):
        parecer = {"ok": False, "motivos": ["anacronismo"], "motivo": "há fios elétricos"}
        with closing(sqlite3.connect(":memory:")) as con:
            con.execute("CREATE TABLE operations (op_id TEXT, status TEXT, result_ref TEXT)")
            con.executemany("INSERT INTO operations VALUES (?, ?, ?)", [
                ("EP-0008:visao:b17:r9", "ok", "legado"),
                ("EP-0008:visao:b17:r10", "ok", json.dumps(parecer)),
                ("EP-0008:visao:b28:r11", "ok", json.dumps({"ok": True})),
            ])
            self.assertIn("fios elétricos", midia._correcao_guardada(con, "EP-0008", 17))
            self.assertEqual(midia._correcao_guardada(con, "EP-0008", 28), "")
            con.execute("UPDATE operations SET result_ref='legado' WHERE op_id LIKE '%:r10'")
            self.assertEqual(midia._correcao_guardada(con, "EP-0008", 17), "")

    def test_pedido_seguinte_preserva_cena_e_exclui_objetos_do_parecer(self):
        blocos = [{"ordem": ordem, "tela": {"imagem": cena}} for ordem, (cena, _) in CASOS.items()]
        originais = copy.deepcopy(blocos)
        pedidos = []

        def capturar(_endpoint, corpo):
            pedidos.append(corpo["contents"][0]["parts"][0]["text"])
            return {"inlineData": {"data": "AA=="}}  # um byte fictício, sem imagem

        def simular_tratamento(_origem, destino):
            destino.touch()
            return {"ok": True}

        def conferir(_con, op_id, _arquivo, bloco):
            rodada = int(op_id.rsplit(":r", 1)[1])
            if rodada == 3:
                return {"ok": True, "motivos": [], "motivo": ""}
            motivo = CASOS[bloco["ordem"]][1][rodada - 1][0]
            return {"ok": False, "motivos": ["anacronismo"], "motivo": motivo}

        with tempfile.TemporaryDirectory() as pasta, closing(sqlite3.connect(":memory:")) as con:
            con.execute("CREATE TABLE operations (op_id TEXT, status TEXT)")
            caixa = MagicMock()
            caixa.return_value.__enter__.return_value.resultado_existente = False
            with patch.object(midia, "operacao", caixa), patch.object(midia, "tratar_imagem", simular_tratamento):
                resultado = midia.gerar_imagens_avulsas(con, "EP-0008", blocos, "Umbanda", Path(pasta),
                                                        post=capturar, conferir=conferir)

        self.assertEqual(set(resultado["imagens"]), set(CASOS))
        self.assertEqual(blocos, originais)
        self.assertEqual(len(pedidos), 6)
        for indice, bloco in enumerate(originais):
            ordem = bloco["ordem"]
            base = prompt_imagem(bloco, "Umbanda")
            primeiro, *seguintes = pedidos[indice * 3:indice * 3 + 3]
            self.assertEqual(primeiro, base)
            for rodada, (pedido, (_, objetos)) in enumerate(zip(seguintes, CASOS[ordem][1]), 2):
                with self.subTest(bloco=ordem, rodada=rodada):
                    self.assertIn(base, pedido, "O pedido perdeu a instrução original")
                    extra = pedido.replace(base, "", 1).lower().strip()
                    self.assertTrue(extra, "O parecer não acrescentou instrução ao pedido")
                    for objeto in objetos:
                        self.assertRegex(extra, EXCLUIR + r"[^.!?\n]{0,160}" + OBJETOS[objeto],
                                         f"Falta exclusão explícita de {objeto}")

if __name__ == "__main__":
    unittest.main()

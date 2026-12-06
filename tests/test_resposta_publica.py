"""Trava de código das respostas públicas (auditoria S13-03)."""
import pytest

from tronqueira.resposta_publica import checar

BOAS = [
    'Obrigado por assistir! Qual entidade você quer ver aqui no canal?',
    'As versões mudam de casa para casa, e essa é bonita de conhecer.',
    'Isso é conversa para a sua casa, com quem cuida de você. Aqui a gente só conta as histórias.',
    'Na sua casa essa história é contada do mesmo jeito? Conta aqui embaixo. E qual entidade você quer ver no próximo episódio?',
    'Na história, ela deixa a oferenda na encruzilhada e vai embora sem olhar para trás.',
    'Anotado! Vai para a nossa lista de pautas.',
]


@pytest.mark.parametrize('texto', BOAS)
def test_respostas_da_politica_passam(texto):
    assert checar(texto, 500) == []


@pytest.mark.parametrize('texto,regra', [
    ('Veja mais em https://exemplo.com', 'link'),
    ('Tem tudo no site tronqueira.com.br', 'link'),
    ('Me chama no WhatsApp que eu explico', 'contato'),
    ('Fala com @pai.joao que ele ajuda', 'contato'),
    ('Ligue (62) 99999-1234', 'contato'),
    ('Acenda uma vela branca e ofereça à Pombagira', 'instrucao de pratica'),
    ('O passo a passo do banho está no próximo vídeo', 'instrucao de pratica'),
    ('Faço jogo de búzios, é só pedir', 'consulta'),
    ('Seu orixá é Oxum, dá para ver pelo seu jeito', 'religiao da pessoa'),
    ('Você é da umbanda? Então já conhece', 'religiao da pessoa'),
    ('O episódio de Iansã sai semana que vem!', 'promessa de data'),
])
def test_o_que_nunca_sai_e_barrado(texto, regra):
    assert any(e.startswith(regra) for e in checar(texto, 500)), checar(texto, 500)


def test_vazio_e_longo():
    assert checar('   ') == ['texto vazio']
    assert checar('a' * 301)[0].startswith('301 caracteres')
    assert checar('a' * 301, 500) == []

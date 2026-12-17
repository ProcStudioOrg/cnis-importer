"""
CNIS reimpresso dentro de um processo administrativo (PROCADM) do INSS.

Dados 100% sintéticos: o PDF é montado aqui, sem nenhum CNIS real. Ele
reproduz as três diferenças que faziam o extrato recortado do processo voltar
com 0 vínculos (descritas em agents/rationals/2026-12-17-cnis-reimpresso-procadm.md):

1. as palavras não têm o caractere de espaço, só o vão de 0,278 em da fonte
   (2,78 pt a 10 pt), menor que o `x_tolerance=3` padrão: "IdentificaçãodoFiliado";
2. o portal do processo carimba "Página N de M" + "Anexo ID: n" no topo,
   acima do "Página n de m" do próprio CNIS;
3. o NIT sai como 1.000.000.000-1 (Portal CNIS), não 100.00000.00-1, e as
   tabelas usam cabeçalhos abreviados (Dt. Início, Compet., Salário Contrib.).
"""

import pdfplumber

from cnis_parser_final import (
    CNISParserFinal,
    _tem_carimbo_de_processo,
    _tira_carimbo_de_processo,
)

VAO_DE_PALAVRA = -278  # TJ: ajuste em milésimos de em; negativo avança


def _literal(texto: str) -> str:
    cru = texto.encode('cp1252').decode('latin-1')
    return cru.replace('\\', '\\\\').replace('(', '\\(').replace(')', '\\)')


def _pdf_de_uma_pagina(linhas, com_carimbo):
    """PDF A4 paisagem em Helvetica 10 pt; uma palavra por segmento do TJ, com
    o vão no lugar do espaço (não há caractere de espaço no texto)."""
    topo = []
    if com_carimbo:
        topo = ['Página 55 de 93', 'Anexo ID: 123456789']
    stream = ['BT', '/F1 10 Tf', '14 TL', '40 570 Td']
    for linha in topo:  # o carimbo do portal usa espaço de verdade
        stream.append(f'({_literal(linha)}) Tj T*')
    for linha in linhas:
        partes = []
        for palavra in linha.split(' '):
            partes.append(f'({_literal(palavra)})')
        stream.append('[' + f' {VAO_DE_PALAVRA} '.join(partes) + '] TJ T*')
    stream.append('ET')
    conteudo = '\n'.join(stream).encode('latin-1')

    objetos = [
        b'<< /Type /Catalog /Pages 2 0 R >>',
        b'<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
        b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 842 595] '
        b'/Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>',
        b'<< /Length ' + str(len(conteudo)).encode() + b' >>\nstream\n' + conteudo + b'\nendstream',
        b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>',
    ]
    saida = bytearray(b'%PDF-1.4\n')
    offsets = []
    for n, corpo in enumerate(objetos, start=1):
        offsets.append(len(saida))
        saida += f'{n} 0 obj\n'.encode() + corpo + b'\nendobj\n'
    xref = len(saida)
    saida += f'xref\n0 {len(objetos) + 1}\n0000000000 65535 f \n'.encode()
    for off in offsets:
        saida += f'{off:010d} 00000 n \n'.encode()
    saida += (f'trailer\n<< /Size {len(objetos) + 1} /Root 1 0 R >>\n'
              f'startxref\n{xref}\n%%EOF\n').encode()
    return bytes(saida)


CNIS = [
    'Página 1 de 1',
    'INSS',
    'CNIS – Cadastro Nacional de Informações Sociais 17/12/2026 10:00:00',
    'Extrato Previdenciário - Portal CNIS',
    'Identificação do Filiado',
    'Nit: 1.000.000.000-1 CPF: 000.000.000-00 Nome: FULANO DE TESTE',
    'Data de Nascimento: 01/01/1970 Nome da Mãe: MARIA DE TESTE',
    'Relações Previdenciárias',
    'Seq. NIT Código Emp. Origem do Vínculo Matrícula do Tipo Filiado Dt. Início Dt. Fim Últ.',
    'Trabalhador',
    '1 1.000.000.000-1 00.000.000/0001-00 EMPRESA TESTE LTDA Empregado 01/01/2020 28/02/2020 02/2020',
    'Indicadores:',
    'Remunerações',
    'Competência Remuneração Indicadores',
    '01/2020 1.000,00',
    '02/2020 1.100,00',
    'Seq. NIT Origem do Vínculo Tipo Filiado Vínculo Data Início Data Fim',
    '2 1.000.000.000-1 RECOLHIMENTO Contribuinte Individual 01/01/2021 31/01/2021',
    'Indicadores: IREC-INDPEND',
    'Contribuições',
    'Compet. Data Pgto. Contribuição Salário Contrib. Indicadores',
    '01/2021 15/02/2021 66,00 1.200,00 IREC-LC123',
]


def _parse(tmp_path, com_carimbo):
    arquivo = tmp_path / 'cnis.pdf'
    arquivo.write_bytes(_pdf_de_uma_pagina(CNIS, com_carimbo))
    return CNISParserFinal(pdf_path=str(arquivo)).parse()


def test_fixture_reproduz_o_texto_grudado_do_processo(tmp_path):
    arquivo = tmp_path / 'cnis.pdf'
    arquivo.write_bytes(_pdf_de_uma_pagina(CNIS, com_carimbo=True))
    with pdfplumber.open(arquivo) as pdf:
        padrao = pdf.pages[0].extract_text()
    assert 'IdentificaçãodoFiliado' in padrao  # a premissa do caso: palavras coladas


def test_cnis_reimpresso_em_processo_devolve_os_vinculos(tmp_path):
    r = _parse(tmp_path, com_carimbo=True)

    assert r['personal_info']['Nome'] == 'FULANO DE TESTE'
    assert r['personal_info']['NIT'] == '1.000.000.000-1'
    emps = r['employment_relationships']
    assert [e['sequence'] for e in emps] == [1, 2]

    emprego, recolhimento = emps
    assert emprego['Data']['Tipo_Filiado_Vinculo'] == 'Empregado'
    assert emprego['Data']['Inicio'] == '01/01/2020'
    assert [(x['Competencia'], x['Remuneracao']) for x in emprego['Remuneracoes']] == [
        ('01/2020', 1000.0), ('02/2020', 1100.0)]

    assert recolhimento['Data']['Tipo_Filiado_Vinculo'] == 'Contribuinte Individual'
    [contribuicao] = recolhimento['Remuneracoes']
    assert contribuicao['Competencia'] == '01/2021'
    assert contribuicao['Remuneracao'] == 1200.0
    assert contribuicao['Contribuicao'] == 66.0
    assert contribuicao['Data_Pagamento'] == '15/02/2021'
    assert contribuicao['Indicadores'] == 'IREC-LC123'


def test_paginacao_do_processo_nao_vira_a_do_cnis(tmp_path):
    pv = _parse(tmp_path, com_carimbo=True)['parse_validation']
    assert pv['pages_declared'] == 1  # "Página 1 de 1" do CNIS, não "55 de 93" do processo
    assert pv['pages_seen'] == [1]
    assert pv['complete'] is True
    assert pv['seq_faltando'] == []
    assert pv['layout']['cabecalhos_desconhecidos'] == []


def test_carimbo_so_e_reconhecido_nas_duas_primeiras_linhas():
    assert _tem_carimbo_de_processo(['Página 55 de 93', 'Anexo ID: 841959916', 'Página 1 de 14'])
    assert not _tem_carimbo_de_processo(['Página 1 de 14', 'INSS'])
    # "Página N de M" sozinho é a paginação do próprio CNIS
    assert not _tem_carimbo_de_processo(['Página 1 de 14', 'Anexo ID: 841959916'][::-1])


def test_tira_carimbo_preserva_a_paginacao_do_cnis():
    texto = 'Página 55 de 93\nAnexo ID: 841959916\nPágina 1 de 14\nINSS'
    assert _tira_carimbo_de_processo(texto) == 'Página 1 de 14\nINSS'
    sem_carimbo = 'Página 1 de 14\nINSS'
    assert _tira_carimbo_de_processo(sem_carimbo) == sem_carimbo

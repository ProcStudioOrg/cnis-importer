"""
Regressões achadas na validação contra o Tramitação Inteligente (dez/2026).

Dados 100% sintéticos (nenhum CNIS real): as linhas imitam o texto que o
pdfplumber devolve e, para a passada por coordenadas, as palavras com x/y.
O caso real de cada teste está descrito em agents/rationals/
2026-12-15-validacao-tramitacao.md (sem dado pessoal).
"""

from app.services.planilha_transformer import transform_to_planilha
from app.utils.type_mapper import map_tipo_filiado
from cnis_parser_final import CNISParserFinal, _layout_do_texto, _repara_fffd

NIT = "100.00000.00-1"


def _parser():
    p = CNISParserFinal.__new__(CNISParserFinal)  # sem PDF: teste de unidade
    p.debug = False
    p.personal_info = {"NIT": NIT}
    p.employment_relationships = []
    return p


def _parse_texto(linhas):
    p = _parser()
    p._extract_employment_relationships("\n".join(linhas))
    return p.employment_relationships


# --- A. linha de recolhimento depois de um benefício ----------------------

def test_recolhimento_depois_de_beneficio_nao_vira_beneficio():
    linhas = [
        "Seq. NIT NB Origem do Vínculo Espécie Data Início Data Fim Situação",
        f"2 {NIT} 1234567890 Benefício 91 - AUXILIO DOENCA POR ACIDENTE DO 16/09/2019 31/10/2019 2 - CESSADO",
        "TRABALHO",
        "Seq. NIT Origem do Vínculo Tipo Filiado no Vínculo Data Início Data Fim Indicadores",
        f"3 {NIT} RECOLHIMENTO Contribuinte Individual 01/07/2022 30/09/2026 IREC-INDPEND",
        "Contribuições",
        "Competência Data Pgto. Contribuição Salário Contribuição Indicadores Competência Data Pgto. Contribuição Salário Contribuição Indicadores",
        "07/2022 15/08/2022 133,32 1.212,00 IREC-LC123 08/2022 15/09/2022 133,32 1.212,00 IREC-LC123",
    ]
    emps = _parse_texto(linhas)
    assert [e["sequence"] for e in emps] == [2, 3]
    beneficio, recolhimento = emps
    assert beneficio["Data"]["Is_Beneficio"] is True
    d = recolhimento["Data"]
    assert d["Is_Beneficio"] is False
    assert d["Tipo_Filiado_Vinculo"] == "Contribuinte Individual"
    assert d["Indicadores"] == "IREC-INDPEND"
    assert (d["Inicio"], d["Fim"]) == ("01/07/2022", "30/09/2026")
    assert [r["Competencia"] for r in recolhimento["Remuneracoes"]] == ["07/2022", "08/2022"]

    planilha = transform_to_planilha({"personal_info": {}, "employment_relationships": emps})
    periodo = [p for p in planilha["tabs"][0]["periodos"] if p["inicio"] == "01/07/2022"][0]
    assert periodo["beneficio"] is False
    assert periodo["atividadeTipo"] == "contribuinte_individual"


# --- B/C. tipos antigos e acento corrompido -------------------------------

def test_repara_palavras_do_layout_com_u_fffd():
    texto = "AUT�NOMO Aut�nomo Empregado ou Agente P�blico Empregado Dom�stico Empres�rio"
    assert _repara_fffd(texto) == "AUTÔNOMO Autônomo Empregado ou Agente Público Empregado Doméstico Empresário"
    # Nome próprio não é palavra do layout: fica como veio.
    assert _repara_fffd("JO�O") == "JO�O"


def test_autonomo_empresario_e_avulso_tem_tipo():
    linhas = [
        "Seq. NIT Origem do Vínculo Tipo Filiado no Vínculo Data Início Data Fim Indicadores",
        f"2 {NIT} AUTÔNOMO Autônomo 01/12/1986 31/01/1987",
        "Contribuições",
        "Seq. NIT Origem do Vínculo Tipo Filiado no Vínculo Data Início Data Fim Indicadores",
        f"5 {NIT} EMPRESÁRIO / EMPREGADOR Empresário / Empregador 01/03/1999 30/11/1999",
        "Contribuições",
        "Seq. NIT Origem do Vínculo Tipo Filiado no Vínculo Data Início Data Fim Indicadores",
        f"6 {NIT} SINDICATO DOS ESTIVADORES Trabalhador Avulso 01/03/2008 30/04/2008",
    ]
    tipos = {e["sequence"]: e["Data"]["Tipo_Filiado_Vinculo"] for e in _parse_texto(linhas)}
    assert tipos == {2: "Autônomo", 5: "Empresário / Empregador", 6: "Trabalhador Avulso"}


def test_autonomo_e_empresario_contam_como_contribuinte_individual():
    assert map_tipo_filiado("Autônomo") == "contribuinte_individual"
    assert map_tipo_filiado("Empresário / Empregador") == "contribuinte_individual"
    assert map_tipo_filiado("Contribuinte em Dobro") == "contribuinte_individual"
    assert map_tipo_filiado("Empregado Doméstico") == ""


# --- D/E. passada por coordenadas -----------------------------------------

class _Page:
    width = 842

    def __init__(self, words):
        self._words = words

    def extract_words(self):
        return self._words


class _Pdf:
    def __init__(self, *pages):
        self.pages = list(pages)


def _w(top, x0, text):
    return {"top": top, "x0": x0, "x1": x0 + 6 * len(text), "text": text}


HEADER_3COL = [
    (42.7, "Competência"), (100, "Remuneração"), (220.7, "Indicadores"),
    (305.7, "Competência"), (365, "Remuneração"), (483.7, "Indicadores"),
    (566.7, "Competência"), (625, "Remuneração"), (746.7, "Indicadores"),
]


def _cabecalho(top):
    return [_w(top, x, t) for x, t in HEADER_3COL]


def _emp(seq, remus):
    return {"sequence": seq, "Data": {"NIT": NIT, "Indicadores": ""},
            "Remuneracoes": [{"Competencia": c, "Remuneracao": v, "Indicadores": i} for c, v, i in remus]}


def test_indicador_de_uma_linha_nao_vaza_para_outra_da_mesma_competencia():
    # 06/2023 aparece duas vezes: 281,74 (IUTILIZ-EXC-EC103) e 2,12
    # (IREM-ACD, IUTILIZ-EXC-EC103), cada uma na sua coluna.
    words = [_w(370, 87, NIT)] + _cabecalho(383.2) + [
        _w(394.9, 488.8, "IREM-ACD,"), _w(395.0, 222.2, "IUTILIZ-EXC-"),
        _w(398.2, 55.4, "06/2023"), _w(398.2, 148.0, "281,74"),
        _w(398.2, 318.4, "06/2023"), _w(398.2, 416.1, "2,12"),
        _w(404.2, 485.2, "IUTILIZ-EXC-"), _w(404.4, 234.1, "EC103"),
        _w(413.5, 497.1, "EC103"),
    ]
    p = _parser()
    p.employment_relationships = [_emp(1, [("06/2023", 281.74, ""), ("06/2023", 2.12, "IREM-ACD")])]
    p._enriquece_indicadores_por_coordenadas(_Pdf(_Page(words)))
    r1, r2 = p.employment_relationships[0]["Remuneracoes"]
    assert r1["Indicadores"] == "IUTILIZ-EXC-EC103"
    assert set(r2["Indicadores"].split()) == {"IREM-ACD", "IUTILIZ-EXC-EC103"}


def test_celula_de_tres_linhas_alinhada_pelo_topo():
    # "ICOMPL-VR-SM-" / "EC103, IVLR-" / "DARF-LIMITADO": a 3a linha fica mais
    # perto da competência de baixo do que da própria.
    words = [_w(208, 87, NIT)] + _cabecalho(261.2)
    for top in (276.2, 303.2):
        comp = "04/2021" if top < 300 else "07/2021"
        words += [
            _w(top - 3.3, 216.0, "ICOMPL-VR-SM-"),
            _w(top, 55.4, comp), _w(top, 148.0, "443,18"),
            _w(top + 6.0, 221.2, "EC103,"), _w(top + 6.0, 252.1, "IVLR-"),
            _w(top + 15.3, 215.2, "DARF-LIMITADO"),
        ]
    p = _parser()
    p.employment_relationships = [_emp(9, [("04/2021", 443.18, ""), ("07/2021", 443.18, "")])]
    p._enriquece_indicadores_por_coordenadas(_Pdf(_Page(words)))
    for r in p.employment_relationships[0]["Remuneracoes"]:
        assert set(r["Indicadores"].split()) == {"ICOMPL-VR-SM-EC103", "IVLR-DARF-LIMITADO"}, r


def test_celula_cortada_pela_quebra_de_pagina():
    pagina1 = [_w(370, 87, NIT)] + _cabecalho(480) + [
        _w(513.2, 55.4, "10/2020"), _w(513.2, 144.2, "3.259,12"),
        _w(513.2, 318.4, "11/2020"), _w(513.2, 407.2, "1.040,70"), _w(513.2, 483.0, "PSC-MEN-SM-"),
        # rodapé: "...de acordo com o § 14 do art.195 da CF/1988 e art.29 da EC 103/2019"
        _w(544.6, 25.0, "O"), _w(544.6, 35.0, "INSS"), _w(544.6, 60.0, "poderá"),
        _w(563.0, 490.0, "EC"),
    ]
    pagina2 = [
        # cabeçalho repetido da página: o sobrenome cai na banda de indicadores
        _w(60, 40, "Nome:"), _w(60, 490, "SOBRENOME"),
        _w(36, 490, "INSS"),  # texto do logotipo, sozinho na linha
        _w(90, 483.0, "EC103"),
        _w(120, 87, "100.00000.00-2"),  # próximo vínculo
    ]
    p = _parser()
    p.employment_relationships = [
        _emp(13, [("10/2020", 3259.12, ""), ("11/2020", 1040.70, "")]),
        {"sequence": 14, "Data": {"NIT": "100.00000.00-2", "Indicadores": ""}, "Remuneracoes": []},
    ]
    p._enriquece_indicadores_por_coordenadas(_Pdf(_Page(pagina1), _Page(pagina2)))
    r = p.employment_relationships[0]["Remuneracoes"]
    assert r[0]["Indicadores"] == ""
    assert r[1]["Indicadores"] == "PSC-MEN-SM-EC103"


def test_tipo_em_branco_e_inferido_pela_origem():
    # Layout 2019-2021: coluna "Tipo Filiado no Vínculo" vazia no próprio CNIS.
    linhas = [
        "Seq. NIT Código Emp. Origem do Vínculo Data Início Data Fim Tipo Filiado no Vínculo Últ. Remun. Indicadores",
        f"1 {NIT} 00.000.000/0001-91 BANCO FICTICIO SA 01/07/1985 04/11/1985 11/1985",
        "Remunerações",
        "Seq. NIT Origem do Vínculo Data Início Data Fim Tipo Filiado no Vínculo Indicadores",
        f"2 {NIT} AUTÔNOMO 01/05/1986 31/08/1990",
        "Contribuições",
        "Seq. NIT Origem do Vínculo Data Início Data Fim Tipo Filiado no Vínculo Indicadores",
        f"6 {NIT} RECOLHIMENTO 01/12/1999 30/04/2007",
        "Contribuições",
        "Seq. NIT Código Emp. Origem do Vínculo Data Início Data Fim Tipo Filiado no Vínculo Últ. Remun. Indicadores",
        f"7 {NIT} 00.000.000/0001-91 EMPRESA FICTICIA LTDA 01/09/2007 30/09/2007",
        "CONTRATANTES/COOPERATIVAS",
        "Remunerações",
    ]
    emps = {e["sequence"]: e["Data"] for e in _parse_texto(linhas)}
    assert (emps[1]["Tipo_Filiado_Vinculo"], emps[1]["Tipo_Inferido"]) == ("Empregado", True)
    assert (emps[2]["Tipo_Filiado_Vinculo"], emps[2]["Tipo_Inferido"]) == ("Autônomo", True)
    assert map_tipo_filiado(emps[2]["Tipo_Filiado_Vinculo"]) == "contribuinte_individual"
    assert emps[6]["Tipo_Filiado_Vinculo"] == "Contribuinte Individual"
    assert emps[7]["Tipo_Filiado_Vinculo"] == "Contribuinte Individual"


def test_tipo_depois_das_datas_layout_2019_2021():
    # O tipo vem depois das datas; antes, o parser só juntava palavras do tipo
    # enquanto não houvesse data e perdia o tipo inteiro.
    linhas = [
        "Seq. NIT Origem do Vínculo Data Início Data Fim Tipo Filiado no Vínculo Indicadores",
        f"10 {NIT} RECOLHIMENTO 01/10/1999 31/10/1999 Empregado Doméstico",
        "Contribuições",
        "Seq. NIT Código Emp. Origem do Vínculo Data Início Data Fim Tipo Filiado no Vínculo Últ. Remun. Indicadores",
        f"15 {NIT} 00.000.000/0001-91 EMPRESA FICTICIA LTDA 01/04/2003 31/12/2017 Contribuinte Individual",
        "Remunerações",
        "Seq. NIT Origem do Vínculo Data Início Data Fim Tipo Filiado no Vínculo Indicadores",
        f"16 {NIT} FULANO FICTICIO 31/12/2007 Segurado Especial ISE-CVU *",
        "Seq. NIT Origem do Vínculo Data Início Data Fim Tipo Filiado no Vínculo Indicadores",
        f"17 {NIT} FACULTATIVO 01/01/2019 31/12/2019 Facultativo",
        "Contribuições",
    ]
    emps = {e["sequence"]: e["Data"] for e in _parse_texto(linhas)}
    assert emps[10]["Tipo_Filiado_Vinculo"] == "Empregado Doméstico"
    assert (emps[15]["Tipo_Filiado_Vinculo"], emps[15]["Tipo_Inferido"]) == ("Contribuinte Individual", False)
    assert emps[16]["Tipo_Filiado_Vinculo"] == "Segurado Especial"
    assert "ISE-CVU" in emps[16]["Indicadores"]
    assert emps[17]["Tipo_Filiado_Vinculo"] == "Facultativo"


def test_valor_em_formato_americano():
    p = CNISParserFinal.__new__(CNISParserFinal)
    assert p._parse_currency("1,187.72") == 1187.72
    assert p._parse_currency("408.40") == 408.40
    assert p._parse_currency("1.187,72") == 1187.72
    assert p._parse_currency("408,40") == 408.40
    assert p._parse_currency("1.187") == 1187.0
    assert "valores:formato_us" in _layout_do_texto(["01/2010 1,187.72 02/2010 1,187.72"])["familias"]
    assert "valores:formato_us" not in _layout_do_texto(["01/2010 1.187,72 02/2010 408,40"])["familias"]


def test_vinculo_reimpresso_no_topo_da_pagina_nao_duplica():
    p = CNISParserFinal.__new__(CNISParserFinal)
    beneficio = {"Is_Beneficio": True, "NB": "0000000000", "Especie": "42", "Situacao": "INDEFERIDO"}
    p.employment_relationships = [
        {"sequence": 17, "Data": {"Inicio": "01/11/2021"}, "Remuneracoes": [{"Competencia": "11/2022"}]},
        {"sequence": 18, "Data": dict(beneficio), "Remuneracoes": []},
        {"sequence": 18, "Data": dict(beneficio), "Remuneracoes": []},
    ]
    p._remove_vinculo_repetido_na_quebra()
    assert [e["sequence"] for e in p.employment_relationships] == [17, 18]
    # Seq. igual com cabeçalho diferente não é repetição: fica (e o alerta de layout aparece)
    p.employment_relationships.append({"sequence": 18, "Data": {"Inicio": "01/01/2023"}, "Remuneracoes": []})
    p._remove_vinculo_repetido_na_quebra()
    assert len(p.employment_relationships) == 3


def test_indicadores_do_cabecalho_quebrados_em_duas_linhas():
    linhas = [
        "Seq. NIT Código Emp. Origem do Vínculo Data Início Data Fim Tipo Filiado no Vínculo Últ. Remun. Indicadores",
        f"2 {NIT} 00.000.000/0001-91 EMPRESA FICTICIA LTDA 30/09/1988 09/07/1992 Empregado PEXT, PADM-EMPR,",
        "PRES-EMPR",
        "Remunerações",
    ]
    d = _parse_texto(linhas)[0]["Data"]
    assert set(d["Indicadores"].replace(",", " ").split()) == {"PEXT", "PADM-EMPR", "PRES-EMPR"}
    assert d["Origem_Vinculo"] == "EMPRESA FICTICIA LTDA"


def test_mesma_competencia_e_valor_em_linhas_diferentes():
    # Quadro de contratantes: 01/2004 com R$ 240,00 para dois tomadores;
    # só a segunda linha tem PREM-EXT. Com a chave (seq, competência, valor)
    # o indicador ia para as duas.
    words = [_w(200, 87, NIT)] + _cabecalho(230) + [
        _w(243.9, 55.4, "01/2004"), _w(243.9, 148.0, "240,00"),
        _w(258.9, 55.4, "01/2004"), _w(258.9, 148.0, "240,00"), _w(258.9, 222.0, "PREM-EXT"),
    ]
    p = _parser()
    p.employment_relationships = [_emp(13, [("01/2004", 240.0, ""), ("01/2004", 240.0, "")])]
    p._enriquece_indicadores_por_coordenadas(_Pdf(_Page(words)))
    r1, r2 = p.employment_relationships[0]["Remuneracoes"]
    assert (r1["Indicadores"], r2["Indicadores"]) == ("", "PREM-EXT")

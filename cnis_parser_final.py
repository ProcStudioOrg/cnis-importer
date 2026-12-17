"""
CNIS PDF Parser - Final Version
Robust text-based parsing with proper handling of all employment types
"""

import pdfplumber
import collections
import re
from pathlib import Path
from typing import Dict, List, Optional
import json
import unicodedata
from datetime import datetime
from dateutil.relativedelta import relativedelta


# Indicadores de vínculo/competência do CNIS — famílias oficiais do Anexo V
# da Portaria DIRBEN/INSS 990/2022 (ver docs/cnis-indicadores.ts). Um token é
# indicador quando é MAIÚSCULAS/dígitos/hífens E pertence a uma família
# conhecida: ou é um código exato sem hífen (IREC, IEAN, PEXT...), ou começa
# com "FAMILIA-" (IREC-LC123, PSE-POS...). Exigir o hífen após o prefixo
# evita falsos positivos em nomes de empresa ("PRECO" não casa com "PREC").
_INDICADOR_EXATOS = frozenset({
    'IREC', 'IRECOL', 'IEAN', 'IDT', 'GFIP', 'NDET', 'PEXT', 'PRPPS',
    'PRPSE', 'ACNISVR', 'ISALMIN', 'IMEI', 'ILEI123',
})
_INDICADOR_FAMILIAS = (
    'IREM-', 'IREC-', 'IVIN-', 'ISE-', 'IAGRUP-', 'IUTILIZ-', 'ICED-',
    'ICOMPL-', 'IVLR-', 'IREL-', 'IGFIP-', 'IEAN-',
    'PREC-', 'PREM-', 'PVIN-', 'PADM-', 'PRES-', 'PEMP-', 'PSC-', 'PSE-',
    'PDT-', 'PNIT-', 'PDIV-', 'PCTC-', 'PCEI-', 'PMOV-', 'PDESFAZ-', 'PSUC-',
    'AEXT-', 'AVRC-', 'ASE-', 'ASEF-', 'ADIV-',
)
_INDICADOR_TOKEN_RE = re.compile(r'^[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)*$')


def _eh_indicador(token: str) -> bool:
    return bool(_INDICADOR_TOKEN_RE.match(token)) and (
        token in _INDICADOR_EXATOS or token.startswith(_INDICADOR_FAMILIAS))


def _coleta_indicadores(parts: List[str]) -> str:
    """Junta os tokens que são indicadores, tolerando pontuação colada
    (ex.: "AEXT-VT," em cabeçalhos de vínculo)."""
    achados = []
    for p in parts:
        p = p.strip('.,;')
        if _eh_indicador(p):
            achados.append(p)
    return ' '.join(achados)


def _normaliza_linha_indicadores(texto: str) -> str:
    """Normaliza o conteúdo de uma linha 'Indicadores: ...' para tokens
    validados, separados por espaço. Se nada validar (layout inesperado),
    preserva o texto bruto para não perder informação."""
    tokens = _coleta_indicadores(texto.split())
    return tokens if tokens else texto.strip()


# Competência (MM/AAAA) que não é pedaço de uma data DD/MM/AAAA.
_COMPETENCIA_RE = re.compile(r'(?<![\d/])\d{2}/\d{4}(?![\d/])')
_VALOR_RE = re.compile(r'[\d\.,]+$')
_DATA_RE = re.compile(r'\d{2}/\d{2}/\d{4}$')


def _segmentos_por_competencia(line: str) -> List[List[str]]:
    """Quebra uma linha de tabela em um segmento por competência.

    O extrato imprime as tabelas de recolhimento em uma ou duas colunas lado
    a lado; no texto linear as duas colunas saem na MESMA linha:

        11/2011 17/11/2011 27,25 545,00 12/2011 21/12/2011 27,25 545,00

    Cada segmento começa numa competência e vai até a próxima. Tratar a linha
    inteira como uma competência só perdia a coluna da direita e colava os
    indicadores dela na da esquerda."""
    inicios = [m.start() for m in _COMPETENCIA_RE.finditer(line)]
    return [line[a:b].split() for a, b in zip(inicios, inicios[1:] + [len(line)])]


def _eh_valor(token: str) -> bool:
    return bool(_VALOR_RE.match(token)) and (',' in token or '.' in token)


def _merge_indicadores(atual: str, novo: str) -> str:
    """Acumula indicadores sem duplicar (vínculos podem ter mais de uma
    linha 'Indicadores:', ex.: uma por matrícula)."""
    toks = atual.split() if atual else []
    for t in novo.split():
        if t and t not in toks:
            toks.append(t)
    return ' '.join(toks)


# CNIS antigos saem do pdfplumber com a letra acentuada trocada por U+FFFD
# ("Aut\ufffdnomo", "P\ufffdblico", "Dom\ufffdstico"). As palavras do próprio
# layout que o parser usa como âncora são restauradas; nomes de pessoa e de
# empresa ficam como vieram (não dá para adivinhar a letra).
_FFFD_PALAVRAS = (
    'Autônomo', 'AUTÔNOMO', 'Público', 'Doméstico', 'DOMÉSTICO', 'Empresário', 'EMPRESÁRIO',
    'Benefício', 'Espécie', 'Situação', 'Remunerações', 'Contribuições', 'Competência',
    'Remuneração', 'Contribuição', 'Salário', 'Início', 'Últ.', 'Código', 'Vínculo', 'Matrícula',
    'Relações', 'Previdenciárias', 'Previdenciário', 'Página', 'Informações', 'mãe',
)
_FFFD_RE = [(re.compile(r'(?<!\w)' + ''.join(
    '[' + re.escape(c) + '\ufffd]' if not c.isascii() else re.escape(c) for c in w) + r'(?!\w)'), w)
    for w in _FFFD_PALAVRAS]


def _repara_fffd(texto: str) -> str:
    if '\ufffd' not in texto:
        return texto
    for rx, palavra in _FFFD_RE:
        texto = rx.sub(palavra, texto)
    return texto


_MOBILIA_DE_PAGINA = (
    'CPF:', 'Nome:', 'NIT:', 'Nome da mãe', 'Data de nascimento', 'Cadastro Nacional',
    'Extrato Previdenciário', 'Relações Previdenciárias', 'Identificação do Filiado',
    'O INSS poderá', 'Página ', 'Valores Consolidados',
)


# Famílias de cabeçalho de tabela conhecidas (levantadas em 370 CNIS reais de
# 2018 a 2026, ver agents/rationals/2026-12-15-validacao-tramitacao.md). O INSS
# não versiona o layout de forma visível; a combinação de famílias presentes é
# a "versão" que dá para observar. Cabeçalho fora desta lista = layout novo,
# PDF escaneado (OCR) ou outro documento: o ProcStudio monitora isso.
_LAYOUT_FAMILIAS = (
    ('vinculo:cod_emp+matricula', r'^Seq\. NIT Código Emp\. Origem do Vínculo Trabalhador Vínculo Data Início Data Fim Últ\. Remun\.$'),
    ('vinculo:datas_antes_do_tipo', r'^Seq\. NIT Código Emp\. Origem do Vínculo Data Início Data Fim Tipo Filiado no Vínculo Últ\. Remun\. Indicadores$'),
    ('vinculo:cnpj_cei_cpf', r'^Seq\. NIT CNPJ/CEI/CPF Origem do Vínculo Data Início Data Fim Tipo Filiado no Vínculo Últ\. Remun\. Indicadores$'),
    ('vinculo:cod_emp_nb', r'^Seq\. NIT Código Emp\./NB Origem do Vínculo Vínculo Trabalhador Data Início Data Fim Últ\. Remun\. Indicadores$'),
    ('vinculo:portal_dt_inicio', r'^Seq\. NIT Código Emp\. Origem do Vínculo Matrícula do Tipo Filiado Dt\. Início Dt\. Fim Últ\.$'),
    ('recolhimento:sem_indicadores', r'^Seq\. NIT Origem do Vínculo Tipo Filiado Vínculo Data Início Data Fim$'),
    ('beneficio', r'^Seq\. NIT NB Origem do Vínculo Espécie Data Início Data Fim Situação$'),
    ('recolhimento:tipo_antes_das_datas', r'^Seq\. NIT Origem do Vínculo Tipo Filiado no Vínculo Data Início Data Fim Indicadores$'),
    ('recolhimento:datas_antes_do_tipo', r'^Seq\. NIT Origem do Vínculo Data Início Data Fim Tipo Filiado no Vínculo Indicadores$'),
    ('remuneracao:colunas', r'^(Competência Remuneração Indicadores ?)+$'),
    ('contribuicao:colunas', r'^(Competência Data Pgto\. Contribuição Salário Contribuição Indicadores ?)+$'),
    ('contribuicao:colunas_abreviadas', r'^(Compet\. Data Pgto\. Contribuição Salário Contrib\. Indicadores ?)+$'),
    ('ci:contratante', r'^Competência Contrat(\.|\./Cooperat\.) Estabelecimento Tomador Forma Prestação Serviço Remuneração( Indicadores)?$'),
    ('_matricula', r'^Matrícula do Tipo Filiado no$'),
    ('_legenda', r'^Competência pode ser passível de complementação,$'),
)
_LAYOUT_RE = [(nome, re.compile(rx)) for nome, rx in _LAYOUT_FAMILIAS]
_VALOR_US_RE = re.compile(r'(?<![\d/])\d{2}/\d{4} \d{1,3}(?:,\d{3})*\.\d{2}(?![\d,])')


def _layout_do_texto(linhas: List[str]) -> Dict:
    """Classifica os cabeçalhos de tabela ("Seq. ...", "Competência ...")."""
    familias, desconhecidos = set(), []
    for bruta in linhas:
        linha = re.sub(r'\s+', ' ', bruta.strip())
        if not (linha.startswith(('Seq.', 'Competência', 'Compet. ', 'Matrícula do'))):
            continue
        nome = next((n for n, rx in _LAYOUT_RE if rx.match(linha)), None)
        if nome is None:
            if linha not in desconhecidos:
                desconhecidos.append(linha[:160])
        elif not nome.startswith('_'):
            familias.add(nome)
    # Número no formato americano ("01/2010 1,187.72"): o leitor aceita, mas
    # o alerta de deriva precisa ver que o PDF não é o padrão do INSS.
    if any(_VALOR_US_RE.search(linha) for linha in linhas):
        familias.add('valores:formato_us')
    return {'familias': sorted(familias), 'cabecalhos_desconhecidos': desconhecidos[:20]}


# CNIS reimpresso dentro de um processo administrativo (PROCADM): o portal do
# processo carimba duas linhas no topo de cada página, "Página N de M" (a
# numeração do PROCESSO) e "Anexo ID: <n>", acima do "Página n de m" do próprio
# CNIS. Nessas páginas o texto sai sem o caractere de espaço (a palavra só tem
# o vão entre as letras), e com `x_tolerance=3` as palavras grudam
# ("IdentificaçãodoFiliado"). Ver agents/rationals/2026-12-17-cnis-reimpresso-procadm.md.
_CARIMBO_PAGINA_RE = re.compile(r'^Página\s+\d+\s+de\s+\d+$')
_CARIMBO_ANEXO_RE = re.compile(r'^Anexo ID:\s*\d+$')
# Vão que separa palavra em fração do corpo da fonte: o espaço mede ~0,28 em, a
# folga entre letras do mesmo termo fica abaixo de 0,1 em.
_REIMPRESSO_X_TOLERANCE_RATIO = 0.15


def _tem_carimbo_de_processo(linhas: List[str]) -> bool:
    """True quando as duas primeiras linhas da página são o carimbo do processo
    ("Página N de M" seguida de "Anexo ID: n")."""
    topo = [l.strip() for l in linhas if l.strip()][:2]
    return (len(topo) == 2 and bool(_CARIMBO_PAGINA_RE.match(topo[0]))
            and bool(_CARIMBO_ANEXO_RE.match(topo[1])))


def _tira_carimbo_de_processo(texto: str) -> str:
    linhas = texto.split('\n')
    if not _tem_carimbo_de_processo(linhas):
        return texto
    idx = [i for i, l in enumerate(linhas) if l.strip()][:2]
    return '\n'.join(l for i, l in enumerate(linhas) if i not in idx)


def _e_cnis_reimpresso_em_processo(pdf) -> bool:
    """O PDF é o extrato recortado de um processo administrativo quando alguma
    página abre com o carimbo do processo. Decide pelo carimbo, nunca pelo
    resultado da leitura."""
    for page in pdf.pages:
        topo = page.crop((0, 0, page.width, min(page.height, 80)), strict=False)
        if _tem_carimbo_de_processo(
                (topo.extract_text(x_tolerance_ratio=_REIMPRESSO_X_TOLERANCE_RATIO) or '').split('\n')):
            return True
    return False


class CNISParserFinal:
    def __init__(self, pdf_path: str, debug: bool = False):
        self.pdf_path = Path(pdf_path)
        self.debug = debug
        self.personal_info = {}
        self.employment_relationships = []
        
    def parse(self) -> Dict:
        print(f"[INFO] Parsing CNIS: {self.pdf_path}")
        
        with pdfplumber.open(self.pdf_path) as pdf:
            full_text = ""
            pages_text = []
            # CNIS reimpresso dentro de processo administrativo: texto sem
            # espaço e carimbo de paginação do processo (ver o helper acima).
            self._reimpresso = _e_cnis_reimpresso_em_processo(pdf)
            for page in pdf.pages:
                t = page.extract_text(**self._tolerancia_de_texto()) or ""  # None on a page that fails OCR/extraction
                if self._reimpresso:
                    t = _tira_carimbo_de_processo(t)
                # Normaliza acentos (NFC): alguns PDFs trazem ô/ã como caractere
                # base + marca combinante, o que quebra comparações ("Autônomo").
                t = unicodedata.normalize('NFC', t)
                t = _repara_fffd(t)
                pages_text.append(t)
                full_text += t + "\n"

            self.parse_validation = self._validate_page_completeness(pages_text)
            self._extract_personal_info(full_text)
            self._extract_employment_relationships(full_text)
            self._remove_vinculo_repetido_na_quebra()
            self.parse_validation['layout'] = _layout_do_texto(full_text.split('\n'))
            self._valida_sequencia_de_vinculos()

            # Segunda passada, por coordenadas: células de "Indicadores" que
            # quebram em duas linhas visuais saem do extract_text() como
            # fragmentos órfãos acima/abaixo da linha da competência (e o
            # texto linear não diz a qual coluna pertencem). Reconstrói cada
            # célula pela posição x/y das palavras e enriquece as remunerações.
            self._enriquece_indicadores_por_coordenadas(pdf)

        for emp in self.employment_relationships:
            # Derive missing Fim date from last remuneration if available.
            # Skip benefits: an INDEFERIDO/CESSADO benefit may have remunerações
            # that predate or overlap it, so the last competência is not a
            # reliable end-date for the benefit itself.
            if (not emp['Data'].get('Fim')
                    and emp.get('Remuneracoes')
                    and not emp['Data'].get('Is_Beneficio')):
                last_remu = emp['Remuneracoes'][-1]
                comp = last_remu.get('Competencia', '')
                if re.match(r'\d{2}/\d{4}', comp):
                    try:
                        month, year = int(comp[:2]), int(comp[3:])
                        if month == 12:
                            last_day = datetime(year + 1, 1, 1) - relativedelta(days=1)
                        else:
                            last_day = datetime(year, month + 1, 1) - relativedelta(days=1)
                        emp['Data']['Fim'] = last_day.strftime('%d/%m/%Y')
                    except:
                        pass
            emp['Metadata'] = self._calculate_metadata(emp)
            
        return {
            'personal_info': self.personal_info,
            'employment_relationships': self.employment_relationships,
            'parse_validation': getattr(self, 'parse_validation', None),
        }

    def _tolerancia_de_texto(self) -> Dict:
        """Argumentos de extração do pdfplumber: o padrão, salvo no CNIS
        reimpresso em processo (palavras sem o caractere de espaço)."""
        if getattr(self, '_reimpresso', False):
            return {'x_tolerance_ratio': _REIMPRESSO_X_TOLERANCE_RATIO}
        return {}

    def _remove_vinculo_repetido_na_quebra(self) -> None:
        """O INSS reimprime a linha do vínculo no topo da página seguinte
        quando ela cai no pé da anterior (visto num benefício INDEFERIDO sem
        datas). Duas entradas seguidas com o mesmo Seq. e o mesmo cabeçalho são
        uma só: a repetida sairia como vínculo extra na planilha."""
        def cabecalho(e):
            return {k: v for k, v in e.get('Data', {}).items() if k != 'Indicadores'}
        unicos = []
        for e in self.employment_relationships:
            ant = unicos[-1] if unicos else None
            if ant and ant.get('sequence') == e.get('sequence') and cabecalho(ant) == cabecalho(e):
                ant['Remuneracoes'] = ant.get('Remuneracoes', []) + e.get('Remuneracoes', [])
                ind = e['Data'].get('Indicadores')
                if ind:
                    ant['Data']['Indicadores'] = _merge_indicadores(ant['Data'].get('Indicadores', ''), ind)
                continue
            unicos.append(e)
        self.employment_relationships = unicos

    def _valida_sequencia_de_vinculos(self) -> None:
        """O CNIS numera os vínculos 1..N sem buraco. Seq. que falta na saída
        é uma linha que o parser não reconheceu (layout novo, linha quebrada):
        o vínculo e as remunerações dele sumiriam do cálculo sem erro."""
        seqs = sorted({e.get('sequence') for e in self.employment_relationships if e.get('sequence')})
        faltando = [n for n in range(1, seqs[-1] + 1) if n not in set(seqs)] if seqs else []
        self.parse_validation['seq_faltando'] = faltando
        if faltando:
            self.parse_validation['complete'] = False
            self.parse_validation['warnings'].append(
                f"Os vínculos de número {faltando} do CNIS não foram reconhecidos; "
                f"confira o extrato, eles não entraram na planilha."
            )

    def _validate_page_completeness(self, pages_text: List[str]) -> Dict:
        """
        Fallback safety net: verify EVERY page of the CNIS was extracted before
        we trust the parsed contributions. The INSS stamps "Página X de Y" on
        each page; we cross-check the declared total (Y) against the pages
        pdfplumber actually returned and the page numbers visible in the text.

        Any mismatch means the parse is INCOMPLETE — a page failed text
        extraction (scanned/image CNIS), the PDF was truncated, or a page was
        dropped — and downstream tempo de contribuição / carência counts would
        be silently wrong. We surface this as `complete=False` + human-readable
        `warnings` so the ProcStudio frontend can warn the user instead of
        showing numbers built on partial data. When everything lines up,
        `complete=True` and `warnings` is empty (no false alarms).
        """
        full = "\n".join(pages_text)
        markers = re.findall(r'P[áa]gina\s+(\d+)\s+de\s+(\d+)', full)
        seen = sorted({int(x) for x, _ in markers})
        declared_total = max((int(y) for _, y in markers), default=None)
        pages_in_pdf = len(pages_text)
        empty_pages = [i + 1 for i, t in enumerate(pages_text) if not (t or '').strip()]

        warnings: List[str] = []
        complete = True

        # We trust the page COUNT, not per-page header visibility: pdfplumber
        # does not reliably re-extract the "Página X de Y" stamp on every page,
        # so counting visible markers gives false alarms. The reliable signals
        # are (a) declared total vs pages pdfplumber actually returned and
        # (b) pages that yielded no text at all.
        if declared_total is None:
            complete = False
            warnings.append(
                "Não foi possível localizar a numeração de páginas (Página X de Y) "
                "do CNIS; não dá para confirmar se todas as páginas foram lidas."
            )
        elif pages_in_pdf < declared_total:
            complete = False
            warnings.append(
                f"O CNIS declara {declared_total} páginas, mas o arquivo contém "
                f"apenas {pages_in_pdf}. O documento pode estar truncado — "
                f"as contribuições das páginas faltantes não foram importadas."
            )
        if empty_pages:
            complete = False
            warnings.append(
                f"Falha ao extrair texto das páginas {empty_pages} "
                f"(CNIS escaneado/imagem?). Essas páginas não foram processadas."
            )

        return {
            'complete': complete,
            'pages_declared': declared_total,
            'pages_in_pdf': pages_in_pdf,
            'pages_seen': seen,
            'empty_pages': empty_pages,
            'warnings': warnings,
        }

    def _extract_personal_info(self, text: str):
        patterns = {
            'NIT': r'NIT:\s*([\d\.\-]+)',
            'CPF': r'CPF:\s*([\d\.\-]+)',
            'Nome': r'Nome:\s*([A-ZÇÃÕÁÉÍÓÚÂÊÔÀ\s]+?)(?:Data de nascimento|$)',
            'Data_Nascimento': r'Data de nascimento:\s*(\d{2}/\d{2}/\d{4})',
            'Nome_Mae': r'Nome da mãe:\s*([A-ZÇÃÕÁÉÍÓÚÂÊÔÀ\s]+?)(?:\n|Relações)',
            'Data_Extracao': r'Extrato Previdenciário\s+(\d{2}/\d{2}/\d{4}\s+\d{2}:\d{2}:\d{2})',
        }
        
        for field_name, pattern in patterns.items():
            match = re.search(pattern, text, re.IGNORECASE | re.MULTILINE)
            if match:
                self.personal_info[field_name] = match.group(1).strip()
            else:
                self.personal_info[field_name] = None
    
    def _extract_employment_relationships(self, text: str):
        lines = text.split('\n')
        i = 0

        while i < len(lines):
            line = lines[i]

            match = re.match(r'^(\d+)\s+((?:\d{3}\.\d{5}\.\d{2}-\d|\d\.\d{3}\.\d{3}\.\d{3}-\d))\s+(.+)', line)
            if match:
                seq_num = int(match.group(1))
                nit = match.group(2)
                rest_of_line = match.group(3)

                if self._seq_row_is_beneficio(lines, i):
                    employment_data = self._parse_beneficio_header(
                        seq_num, nit, rest_of_line, lines, i
                    )
                else:
                    employment_data = self._parse_employment_header(
                        seq_num, nit, rest_of_line, lines, i
                    )

                if employment_data:
                    self.employment_relationships.append(employment_data)

                    i = self._parse_remuneracoes_after_header(
                        employment_data, lines, i + 1
                    )
                else:
                    i += 1
            else:
                i += 1

    @staticmethod
    def _seq_row_is_beneficio(lines: List[str], idx: int) -> bool:
        """Classify a seq row by looking back to the nearest Seq. header line.

        Benefit header has 'Espécie'/'Situação'; employment header has
        'Código Emp.'/'Últ. Remun.'/'Matrícula'. We scan backwards because the
        remunerações helper may advance past the header before the main loop
        re-examines surrounding state.
        """
        for j in range(idx - 1, max(-1, idx - 40), -1):
            ln = lines[j]
            if 'Seq.' in ln and 'NIT' in ln:
                # O cabeçalho mais próximo decide. Há três: benefício
                # (Espécie/Situação), vínculo de emprego (Código Emp./Últ.
                # Remun.) e recolhimento ("Origem do Vínculo / Tipo Filiado
                # no Vínculo / ... / Indicadores", sem Código Emp.). Seguir
                # procurando para trás num cabeçalho de recolhimento achava o
                # cabeçalho de benefício anterior e virava benefício.
                return 'Espécie' in ln or 'Situação' in ln
        return False

    # Known INSS benefit statuses. Expand as new ones are observed.
    _SITUACAO_KEYWORDS = {
        'CESSADO', 'DEFERIDO', 'INDEFERIDO', 'CONCEDIDO',
        'ATIVO', 'SUSPENSO', 'CANCELADO',
    }

    def _parse_beneficio_header(self, seq: int, nit: str, rest_of_line: str,
                                 lines: List[str], line_idx: int) -> Optional[Dict]:
        """Parse a benefit row. Format:
            NB  Benefício  <especie words ...>  [Data Início  Data Fim]  Situação
        Espécie may wrap to a continuation line (e.g. 'CONTRIBUICAO' alone).
        INDEFERIDO benefits typically have no dates.
        """
        try:
            parts = rest_of_line.split()
            if not parts:
                return None

            # NB is the first token (numeric, ~10 digits)
            nb = parts[0] if re.match(r'^\d{6,}$', parts[0]) else ''
            if nb:
                parts = parts[1:]

            # Skip the literal "Benefício" marker if present
            if parts and parts[0].startswith('Benefíc'):
                parts = parts[1:]

            # Walk parts: accumulate Espécie tokens until we hit a date or a
            # known Situação keyword.
            especie_parts: List[str] = []
            data_inicio = None
            data_fim = None
            situacao = ''

            for part in parts:
                if re.match(r'\d{2}/\d{2}/\d{4}$', part):
                    if not data_inicio:
                        data_inicio = part
                    elif not data_fim:
                        data_fim = part
                elif part in self._SITUACAO_KEYWORDS:
                    situacao = part
                else:
                    # Everything else is part of Espécie (pre-date or pre-situação)
                    if not data_inicio and not situacao:
                        especie_parts.append(part)

            # Pull Espécie continuation from the next line if it looks like one
            next_idx = line_idx + 1
            if next_idx < len(lines):
                next_line = lines[next_idx].strip()
                if next_line and self._looks_like_especie_continuation(next_line):
                    especie_parts.append(next_line)

            especie = ' '.join(especie_parts).strip()

            return {
                'sequence': seq,
                'Data': {
                    'NIT': nit,
                    'Codigo_Empresa': '',
                    'Origem_Vinculo': 'Benefício',
                    'Matricula_Trabalhador': '',
                    'Tipo_Filiado_Vinculo': '',
                    'Inicio': data_inicio,
                    'Fim': data_fim,
                    'Ultima_Remu': None,
                    'Indicadores': '',
                    'Is_Beneficio': True,
                    'NB': nb,
                    'Especie': especie,
                    'Situacao': situacao,
                },
                'Remuneracoes': [],
            }

        except Exception as e:
            if self.debug:
                print(f"[ERROR] Failed to parse benefit header: {e}")
            return None

    @staticmethod
    def _looks_like_especie_continuation(line: str) -> bool:
        """Espécie wraps onto a short all-caps/alphabetic line — not a new
        section, new seq row, or boilerplate."""
        if not line or len(line) > 60:
            return False
        if re.match(r'^\d+\s+(?:\d{3}\.\d{5}|\d\.\d{3}\.\d{3}\.\d{3})', line):
            return False
        banned_starts = (
            'Seq.', 'Remunerações', 'Competência', 'Indicadores:', 'Matrícula',
            'O INSS', 'Página', 'Tipo', 'NIT', 'CPF', 'Nome', 'Data de',
            'Extrato', 'CNIS', 'Relações', 'Identificação',
        )
        if line.startswith(banned_starts):
            return False
        # Must be mostly letters (allow spaces, dashes, slashes)
        if re.search(r'\d', line):
            return False
        return bool(re.match(r'^[A-ZÇÃÕÁÉÍÓÚÂÊÔÀ\s\-/]+$', line))
    
    def _parse_employment_header(self, seq: int, nit: str, rest_of_line: str,
                                  lines: List[str], line_idx: int) -> Optional[Dict]:
        try:
            parts = rest_of_line.split()

            codigo_emp = ""
            origem_vinculo = []
            matricula = ""
            tipo_filiado = ""
            data_inicio = None
            data_fim = None
            ultima_remu = None
            indicadores = ""

            # First part is usually the CNPJ/CEI code
            if parts and re.match(r'[\d\./\-]+', parts[0]):
                codigo_emp = parts[0]
                parts = parts[1:]

            # "Indeterminado" é o valor da coluna "Código Emp." quando o
            # empregador é pessoa física sem CNPJ — captura como código e tira
            # do nome (não faz parte do Origem do Vínculo).
            if parts and parts[0].lower() == 'indeterminado':
                if not codigo_emp:
                    codigo_emp = 'Indeterminado'
                parts = parts[1:]


            # Known employment type keywords
            TIPO_KEYWORDS = ['Empregado', 'Contribuinte', 'Facultativo', 'Segurado', 'Autônomo', 'Autonomo',
                             'Empresário', 'Trabalhador']

            tipo_found_at = None
            for idx, part in enumerate(parts):
                if part in TIPO_KEYWORDS or 'Agente' in part or 'Benefício' in part:
                    tipo_found_at = idx
                    break

            if tipo_found_at is not None:
                # Tudo antes do tipo é o nome — MAS em alguns layouts as datas
                # (Data Início/Fim) aparecem antes do tipo; nesses casos elas
                # pertencem às datas, não ao nome.
                origem_vinculo = []
                for part in parts[:tipo_found_at]:
                    if re.match(r'\d{2}/\d{2}/\d{4}', part):
                        if not data_inicio:
                            data_inicio = part
                        elif not data_fim:
                            data_fim = part
                    elif re.match(r'\d{2}/\d{4}$', part):
                        if not ultima_remu:
                            ultima_remu = part
                    else:
                        origem_vinculo.append(part)

                # Collect type words (stop at the first date or indicator
                # AFTER the type starts). No layout 2019-2021 as datas vêm
                # antes do tipo ("... 01/04/2003 31/12/2017 Contribuinte
                # Individual"): parar em `data_inicio` já preenchida perdia o
                # tipo inteiro.
                tipo_parts = []
                tipo_aberto = True
                remaining_parts = parts[tipo_found_at:]
                for part in remaining_parts:
                    if re.match(r'\d{2}/\d{2}/\d{4}', part):
                        tipo_aberto = False
                        if not data_inicio:
                            data_inicio = part
                        elif not data_fim:
                            data_fim = part
                    elif re.match(r'\d{2}/\d{4}$', part):
                        tipo_aberto = False
                        ultima_remu = part
                    elif _eh_indicador(part.strip('.,;')):
                        tipo_aberto = False
                        indicadores = _merge_indicadores(indicadores, part.strip('.,;'))
                    elif tipo_aberto and part != '*':
                        tipo_parts.append(part)

                tipo_filiado = ' '.join(tipo_parts)
            else:
                # No type keyword found - everything before dates is the name
                for idx, part in enumerate(parts):
                    if re.match(r'\d{2}/\d{2}/\d{4}', part):
                        if not data_inicio:
                            data_inicio = part
                        elif not data_fim:
                            data_fim = part
                    elif re.match(r'\d{2}/\d{4}$', part):
                        ultima_remu = part
                    elif not data_inicio:
                        origem_vinculo.append(part)
                    elif _eh_indicador(part.strip('.,;')):
                        indicadores = _merge_indicadores(indicadores, part.strip('.,;'))

            origem_str = ' '.join(origem_vinculo)

            # Extract matrícula from company name if present
            if re.search(r'\d{10,}', origem_str):
                clean_name = []
                matricula_parts = []
                for word in origem_vinculo:
                    if re.match(r'\d{10,}', word.replace('.', '').replace('/', '').replace('-', '')):
                        matricula_parts.append(word)
                    elif matricula_parts:
                        matricula_parts.append(word)
                    else:
                        clean_name.append(word)

                origem_str = ' '.join(clean_name)
                if matricula_parts:
                    matricula = ' '.join(matricula_parts)

            # Handle next line: may contain "Público", "S.A.", "FALIDO", company name continuation, or Indicadores
            next_line_idx = line_idx + 1
            if next_line_idx < len(lines):
                next_line = lines[next_line_idx].strip()

                if next_line:
                    # "Público" is continuation of "Empregado ou Agente" type
                    # It may appear as "Público" alone, or "S.A. Público", "LTDA Público", etc.
                    if 'Público' in next_line and ('Empregado' in tipo_filiado or 'Agente' in tipo_filiado):
                        tipo_filiado = tipo_filiado + ' Público'
                        # Everything before "Público" is company name continuation
                        before_publico = next_line.split('Público')[0].strip()
                        if before_publico and before_publico not in ('', 'ou'):
                            origem_str += ' ' + before_publico
                    elif next_line == 'Público':
                        tipo_filiado = tipo_filiado + ' Público' if tipo_filiado else 'Público'
                    elif next_line.startswith('Especial') and 'Segurado' in tipo_filiado:
                        tipo_filiado = tipo_filiado + ' Especial'
                    elif next_line.startswith('Individual') and 'Contribuinte' in tipo_filiado:
                        tipo_filiado = tipo_filiado + ' Individual'
                    elif next_line.startswith('Matrícula'):
                        pass  # Skip matrícula header line
                    elif rest_of_line.rstrip().endswith(',') and next_line.split() and all(
                            _eh_indicador(t.strip(',;')) for t in next_line.split()):
                        # Célula "Indicadores" do cabeçalho quebrada em 2 linhas
                        # ("PEXT, PADM-EMPR," / "PRES-EMPR"): antes a segunda
                        # linha entrava no nome do empregador.
                        indicadores = _merge_indicadores(
                            indicadores, ' '.join(t.strip(',;') for t in next_line.split()))
                    elif next_line.startswith('Indicadores:'):
                        ind_match = re.search(r'Indicadores:\s*(.+)', next_line)
                        if ind_match:
                            indicadores = _merge_indicadores(
                                indicadores, _normaliza_linha_indicadores(ind_match.group(1)))
                    elif not next_line.startswith('Seq.') and not next_line.startswith('Remunerações') \
                         and not next_line.startswith('Competência') \
                         and not next_line.startswith('Contribuições') \
                         and not re.match(r'^\d+\s+(?:\d{3}\.\d{5}|\d\.\d{3}\.\d{3}\.\d{3})', next_line) \
                         and not next_line.startswith('O INSS') \
                         and not next_line.startswith('Página'):
                        # Company name continuation (e.g. "S.A.", "FALIDO", "LTDA")
                        origem_str += ' ' + next_line

                # Check line after next for Indicadores
                if next_line_idx + 1 < len(lines):
                    next_next = lines[next_line_idx + 1].strip()
                    if next_next.startswith('Indicadores:'):
                        ind_match = re.search(r'Indicadores:\s*(.+)', next_next)
                        if ind_match:
                            indicadores = _merge_indicadores(
                                indicadores, _normaliza_linha_indicadores(ind_match.group(1)))

            # Clean trailing stray numbers from company name (matrícula fragments like "LTDA 1", "LTDA 235")
            mat_match = re.search(r'\s+(\d{1,4})$', origem_str.strip())
            if mat_match and not matricula:
                matricula = mat_match.group(1)
            origem_str = re.sub(r'\s+\d{1,4}$', '', origem_str.strip())
            # Remove cabeçalho de tabela que vaza para o nome ("Contribuições"/"Remunerações")
            origem_str = re.sub(r'\s*(Contribuições|Remunerações)\s*$', '', origem_str, flags=re.IGNORECASE).strip()
            # Tira data que vaza para o fim do nome (alguns layouts de segurado especial)
            origem_str = re.sub(r'\s+\d{2}/\d{2}/\d{4}\s*$', '', origem_str).strip()
            origem_str = re.sub(r'\s+\d{2}/\d{4}\s*$', '', origem_str).strip()
            # Tira o tipo "Autônomo" duplicado no fim (origem == tipo). Compara
            # sem acento/caixa para ser à prova de qualquer codificação de "ô".
            _w = origem_str.split()
            if len(_w) > 1:
                _last = ''.join(
                    c for c in unicodedata.normalize('NFD', _w[-1]) if unicodedata.category(c) != 'Mn'
                ).lower()
                if _last == 'autonomo':
                    origem_str = ' '.join(_w[:-1]).strip()
            # Remove duplicate company name (e.g. "EMPRESÁRIO / EMPREGADOR EMPRESÁRIO / EMPREGADOR")
            if len(origem_str) > 20:
                half = len(origem_str) // 2
                first_half = origem_str[:half].strip()
                second_half = origem_str[half:].strip()
                if first_half and second_half.startswith(first_half[:min(15, len(first_half))]):
                    origem_str = first_half

            # CNIS antigos (2019-2021) deixam a coluna "Tipo Filiado no Vínculo"
            # em branco e dizem a categoria só na Origem ("AUTÔNOMO"). Sem tipo
            # a planilha trataria como empregado, que não exige recolhimento
            # pago: errado para autônomo. O Tramitação infere do mesmo jeito.
            tipo_inferido = False
            if not tipo_filiado:
                tipo_filiado = self._tipo_pela_origem(origem_str, codigo_emp)
                tipo_inferido = bool(tipo_filiado)

            # If no Fim date but we have Ultima_Remu (MM/YYYY), derive Fim as last day of that month
            if not data_fim and ultima_remu and re.match(r'\d{2}/\d{4}', ultima_remu):
                try:
                    month, year = int(ultima_remu[:2]), int(ultima_remu[3:])
                    # Last day of the month
                    if month == 12:
                        last_day = datetime(year + 1, 1, 1) - relativedelta(days=1)
                    else:
                        last_day = datetime(year, month + 1, 1) - relativedelta(days=1)
                    data_fim = last_day.strftime('%d/%m/%Y')
                except:
                    pass

            return {
                'sequence': seq,
                'Data': {
                    'NIT': nit,
                    'Codigo_Empresa': codigo_emp,
                    'Origem_Vinculo': origem_str.strip(),
                    'Matricula_Trabalhador': matricula,
                    'Tipo_Filiado_Vinculo': tipo_filiado,
                    'Inicio': data_inicio,
                    'Fim': data_fim,
                    'Ultima_Remu': ultima_remu,
                    'Indicadores': indicadores,
                    'Tipo_Inferido': tipo_inferido,
                    'Is_Beneficio': False,
                    'NB': '',
                    'Especie': '',
                    'Situacao': '',
                },
                'Remuneracoes': []
            }

        except Exception as e:
            if self.debug:
                print(f"[ERROR] Failed to parse employment header: {e}")
            return None
    
    _TIPO_PELA_ORIGEM = {
        'AUTONOMO': 'Autônomo',
        'EMPRESARIO / EMPREGADOR': 'Empresário / Empregador',
        'EMPRESARIO': 'Empresário / Empregador',
        'CONTRIBUINTE INDIVIDUAL': 'Contribuinte Individual',
        'FACULTATIVO': 'Facultativo',
        'SEGURADO ESPECIAL': 'Segurado Especial',
    }

    @classmethod
    def _tipo_pela_origem(cls, origem: str, codigo_emp: str) -> str:
        chave = ''.join(c for c in unicodedata.normalize('NFD', origem or '')
                        if unicodedata.category(c) != 'Mn').upper().strip()
        if chave in cls._TIPO_PELA_ORIGEM:
            return cls._TIPO_PELA_ORIGEM[chave]
        # Prestador de serviço a empresa/cooperativa (a empresa recolhe por
        # GFIP) e carnê sem categoria impressa: contribuinte individual.
        if chave.endswith('CONTRATANTES/COOPERATIVAS') or chave == 'RECOLHIMENTO':
            return 'Contribuinte Individual'
        # Linha da tabela de vínculos com empregador identificado (CNPJ/CEI):
        # é emprego.
        if re.match(r'^[\d\./\-]{8,}$', codigo_emp or ''):
            return 'Empregado'
        return ''

    def _parse_remuneracoes_after_header(self, employment: Dict, lines: List[str], 
                                         start_idx: int) -> int:
        i = start_idx
        tipo_filiado = employment['Data'].get('Tipo_Filiado_Vinculo', '')
        
        while i < len(lines):
            line = lines[i]
            
            if re.match(r'^\d+\s+(?:\d{3}\.\d{5}\.\d{2}-\d|\d\.\d{3}\.\d{3}\.\d{3}-\d)', line):
                return i
            
            if 'Remunerações' in line:
                i += 1
                continue
            
            if 'Indicadores:' in line:
                ind_match = re.search(r'Indicadores:\s*(.+)', line)
                if ind_match:
                    employment['Data']['Indicadores'] = _merge_indicadores(
                        employment['Data']['Indicadores'],
                        _normaliza_linha_indicadores(ind_match.group(1)))
                i += 1
                continue
            
            # "Compet. ... Salário Contrib." é o mesmo quadro de contribuições
            # com o cabeçalho abreviado que o Portal CNIS imprime.
            if 'Competência' in line or line.startswith('Compet. '):
                if 'Salário Contribuição' in line or 'Salário Contrib.' in line:
                    i = self._parse_facultativo_table(employment, lines, i)
                elif 'Contrat./Cooperat.' in line or 'Estabelecimento' in line:
                    i = self._parse_contribuinte_individual_table(employment, lines, i)
                else:
                    i = self._parse_regular_remuneracoes(employment, lines, i)
                continue
            
            if line.strip() and re.match(r'\d{2}/\d{4}', line.strip()[:7]):
                if 'Contribuinte' in tipo_filiado:
                    self._parse_contribuinte_line(employment, line)
                elif 'Facultativo' in tipo_filiado:
                    self._parse_facultativo_line(employment, line)
                else:
                    self._parse_regular_remuneracao_line(employment, line)
            
            if line.startswith('O INSS poderá') or line.startswith('Página'):
                i = self._skip_page_break(lines, i)
                continue

            i += 1

        return i

    def _enriquece_indicadores_por_coordenadas(self, pdf) -> None:
        """Reconstrói células de Indicadores quebradas em múltiplas linhas.

        Usa as coordenadas das palavras: a linha de cabeçalho
        "Competência Remuneração Indicadores" (repetida por coluna nos
        layouts de 2-3 colunas) define as bandas x de cada coluna de
        indicadores; cada fragmento em maiúsculas dentro de uma banda é
        atribuído à competência mais próxima verticalmente na mesma banda.
        O resultado só ACRESCENTA indicadores (nunca remove os já capturados
        pela passada textual)."""
        comp_re = re.compile(r'^\d{2}/\d{4}$')
        frag_re = re.compile(r'^[A-Z][A-Z0-9\-,()]*,?$')
        nit_re = re.compile(r'^(?:\d{3}\.\d{5}\.\d{2}-\d|\d\.\d{3}\.\d{3}\.\d{3}-\d)$')
        # (seq, competencia, valor) -> 'IND1 IND2'. O valor entra na chave
        # porque uma competência pode ter duas linhas (ex.: salário + parcela
        # de acordo coletivo com IREM-ACD): sem ele o indicador de uma linha
        # vazava para a outra.
        seq_map = {}
        state = {'seq': None}
        # n-ésima linha com a mesma (seq, competência, valor): no quadro de
        # contratantes do contribuinte individual a mesma competência repete
        # com o mesmo valor para tomadores diferentes, e o indicador de uma
        # linha (ex.: PREM-EXT) vazava para todas.
        ocorrencias = collections.Counter()
        # Cabeçalhos de vínculo quebram em linhas visuais imprevisíveis, então
        # o número do Seq. não é confiável por coordenadas. Em vez disso, cada
        # palavra com formato de NIT marca um novo vínculo: a k-ésima
        # ocorrência corresponde ao k-ésimo employment do parse textual
        # (validado pela igualdade do NIT; divergência => sem enriquecimento
        # até o próximo casamento).
        emps = self.employment_relationships
        emp_ptr = {'j': 0}

        def avanca_vinculo(nit_texto):
            j = emp_ptr['j']
            for k in range(j, min(j + 3, len(emps))):
                if emps[k]['Data'].get('NIT') == nit_texto:
                    emp_ptr['j'] = k + 1
                    return emps[k].get('sequence')
            return None
        # Por grupo de colunas g: comp_x[g] = x0 do header "Competência",
        # ind_x[g] = x0 do header "Indicadores". A banda de indicadores do
        # grupo g vai de ind_x[g] até comp_x[g+1] (ou a borda da página).
        comp_xs, ind_bands = [], []
        anchors = []  # (top, grupo, competencia, valor, n-ésima ocorrência)
        frags = []    # (top, grupo, x0, texto)

        def flush(fim_de_pagina=False):
            """Remonta as células de Indicadores de cada banda e atribui cada
            uma à competência que ela cobre verticalmente.

            Uma célula quebrada em N linhas visuais termina na linha que NÃO
            acaba em '-' ou ',' ("ICOMPL-VR-SM-" / "EC103, IVLR-" /
            "DARF-LIMITADO"). Remontar a célula antes de atribuir importa
            porque o alinhamento vertical varia: há células centradas na linha
            da competência e células alinhadas pelo topo; atribuir fragmento
            por fragmento à competência mais próxima mandava a 3a linha de uma
            célula alinhada pelo topo para a competência de baixo."""
            linhas_por_banda = {}
            for ftop, fgrupo, fx0, ftext in sorted(frags):
                ls = linhas_por_banda.setdefault(fgrupo, [])
                if ls and abs(ls[-1][0] - ftop) <= 1.5:
                    ls[-1][1].append((fx0, ftext))
                else:
                    ls.append([ftop, [(fx0, ftext)]])
            # Só consome a pendência quando há fragmentos (um flush vazio, ex.
            # no cabeçalho repetido da página nova, não pode descartá-la).
            pendentes = state.pop('pendentes', {}) if frags else {}
            for fgrupo, ls in linhas_por_banda.items():
                candidatos = [a for a in anchors if a[1] == fgrupo]
                celulas = []  # [top_inicial, top_final, [textos]]
                for ltop, partes in ls:
                    texto_linha = ' '.join(t for _, t in sorted(partes))
                    if (celulas and texto_linha and celulas[-1][2][-1].endswith(('-', ','))
                            and ltop - celulas[-1][1] <= 14):
                        celulas[-1][1] = ltop
                        celulas[-1][2].append(texto_linha)
                    else:
                        celulas.append([ltop, ltop, [texto_linha]])
                # Célula que a quebra de página cortou ("PSC-MEN-SM-" no pé
                # da página, "EC103" no topo da seguinte): o começo desta
                # página, antes de qualquer competência, completa a pendente.
                # Texto do cabeçalho da página que escapou da mobília (o
                # "INSS" do logotipo) não continua indicador: continuação tem
                # hífen ou dígito no primeiro termo ("EC103", "IREC-MEI").
                if fgrupo in pendentes:
                    while celulas and not re.match(r'^[A-Z]*[\d-]', celulas[0][2][0]):
                        celulas.pop(0)
                if fgrupo in pendentes and celulas and (
                        not candidatos or celulas[0][1] < min(a[0] for a in candidatos) - 2):
                    chave, texto_ant = pendentes.pop(fgrupo)
                    _, _, textos0 = celulas.pop(0)
                    texto = re.sub(r'-\s+', '-', texto_ant + ' ' + ' '.join(textos0))
                    tokens = _coleta_indicadores(re.split(r'[,\s]+', texto))
                    if tokens:
                        seq_map[chave] = _merge_indicadores(seq_map.get(chave, ''), tokens)
                if not candidatos:
                    continue
                for c_ini, c_fim, textos in celulas:
                    def dist(a):
                        if c_ini - 2 <= a[0] <= c_fim + 2:
                            return 0.0
                        return min(abs(a[0] - c_ini), abs(a[0] - c_fim))
                    centro = (c_ini + c_fim) / 2
                    alvo = min(candidatos, key=lambda a: (dist(a), abs(a[0] - centro)))
                    if dist(alvo) > 14:  # longe demais de qualquer linha
                        continue
                    texto = ' '.join(textos)
                    # rejunta código quebrado no wrap: "PSC-MEN-SM- EC103"
                    texto = re.sub(r'-\s+', '-', texto)
                    tokens = _coleta_indicadores(re.split(r'[,\s]+', texto))
                    if state['seq'] is None:
                        continue
                    key = (state['seq'], alvo[2], alvo[3], alvo[4])
                    if tokens:
                        seq_map[key] = _merge_indicadores(seq_map.get(key, ''), tokens)
                    if fim_de_pagina and textos[-1].endswith(('-', ',')) and (c_ini, c_fim, textos) == tuple(celulas[-1]):
                        state.setdefault('pendentes', {})[fgrupo] = (key, ' '.join(textos))
            anchors.clear()
            frags.clear()

        def grupo_da_competencia(x0):
            """Maior g cujo header 'Competência' está à esquerda de x0."""
            g = None
            for gi, cx in enumerate(comp_xs):
                if x0 >= cx - 4:
                    g = gi
            return g

        for page in pdf.pages:
            try:
                words = page.extract_words(**self._tolerancia_de_texto())
            except Exception:
                continue
            # agrupa palavras em linhas visuais (tolerância de 3pt no top)
            vlines = []
            for w in sorted(words, key=lambda w: (w['top'], w['x0'])):
                if vlines and w['top'] - vlines[-1][0] <= 3:
                    vlines[-1][1].append(w)
                else:
                    vlines.append([w['top'], [w]])

            no_rodape = False
            for top, ws in vlines:
                ws.sort(key=lambda w: w['x0'])
                texts = [w['text'] for w in ws]
                line_txt = ' '.join(texts)
                # Do rodapé ("O INSS poderá rever...", "...art.29 da EC
                # 103/2019") até o fim da página não há dado: um "EC" solto
                # ali virava a última célula da página e escondia a célula
                # cortada pela quebra.
                if line_txt.startswith('O INSS poderá'):
                    no_rodape = True
                if no_rodape:
                    continue

                if 'CPF:' not in line_txt:
                    nit_w = next((w for w in ws if nit_re.match(w['text'])), None)
                    if nit_w is not None:  # novo vínculo: fecha o anterior
                        flush()
                        state['seq'] = avanca_vinculo(nit_w['text'])
                        continue
                if line_txt.startswith('Legenda de Indicadores'):
                    flush()
                    state['seq'] = None
                    continue

                if 'Competência' in texts and 'Indicadores' in texts:
                    # cabeçalho de tabela: recalcula colunas
                    flush()
                    comp_xs = [w['x0'] for w in ws if w['text'] == 'Competência']
                    ind_xs = [w['x0'] for w in ws if w['text'] == 'Indicadores']
                    ind_bands = []
                    for gi, ix in enumerate(ind_xs):
                        fim = comp_xs[gi + 1] if gi + 1 < len(comp_xs) else page.width
                        # a célula pode começar à esquerda do título "Indicadores";
                        # a coluna vizinha (Remuneração) só tem números, então a
                        # folga de 30pt não captura nada indevido (frag_re exige
                        # token MAIÚSCULO de família conhecida).
                        ind_bands.append((ix - 30, fim - 4))
                    continue

                if not ind_bands or state['seq'] is None:
                    continue
                # Cabeçalho/rodapé repetido em cada página: o nome do segurado
                # é MAIÚSCULO e cai na banda de indicadores (vazava para a
                # célula pendente da quebra de página: "PSC-MEN-SM-<SOBRENOME>").
                if any(m in line_txt for m in _MOBILIA_DE_PAGINA):
                    continue

                for wi, w in enumerate(ws):
                    if comp_re.match(w['text']):
                        g = grupo_da_competencia(w['x0'])
                        if g is not None:
                            # Valor da linha = primeira palavra numérica à
                            # direita da competência (Remuneração; nas tabelas
                            # de recolhimento vem Data Pgto. antes e o valor é
                            # o último antes do próximo campo, ver _valor_da_linha).
                            valor = self._valor_da_linha(ws[wi + 1:])
                            n = ocorrencias[(state['seq'], w['text'], valor)]
                            ocorrencias[(state['seq'], w['text'], valor)] += 1
                            anchors.append((top, g, w['text'], valor, n))
                    elif frag_re.match(w['text']):
                        g = next((gi for gi, (x0, x1) in enumerate(ind_bands)
                                  if x0 <= w['x0'] < x1), None)
                        if g is not None:
                            frags.append((top, g, w['x0'], w['text']))
            flush(fim_de_pagina=True)

        if not seq_map:
            return
        for emp in self.employment_relationships:
            seq = emp.get('sequence')
            vistas = collections.Counter()
            for remu in emp.get('Remuneracoes', []):
                base = (seq, remu.get('Competencia'), remu.get('Remuneracao'))
                n = vistas[base]
                vistas[base] += 1
                extra = seq_map.get(base + (n,))
                if extra:
                    remu['Indicadores'] = _merge_indicadores(
                        remu.get('Indicadores', ''), extra)
            for base, total in vistas.items():
                if total > 1 and ocorrencias[base] != total:
                    # Linhas repetidas que as duas passadas contaram diferente:
                    # o indicador pode ter ido para a linha errada.
                    self.parse_validation.setdefault('warnings', []).append(
                        f"Competência {base[1]} do vínculo {seq} aparece {total} vezes com o mesmo valor; "
                        f"confira os indicadores dessas linhas no extrato.")
                    self.parse_validation['linhas_repetidas_divergentes'] = \
                        self.parse_validation.get('linhas_repetidas_divergentes', 0) + 1

    def _valor_da_linha(self, ws_direita) -> Optional[float]:
        """Remuneração (ou Salário Contribuição) da célula que começa numa
        competência: o último valor monetário antes da próxima competência."""
        valor = None
        for w in ws_direita:
            t = w['text']
            if re.match(r'^\d{2}/\d{4}$', t):
                break
            if _eh_valor(t) and not _DATA_RE.match(t):
                valor = self._parse_currency(t)
        return valor

    def _parse_regular_remuneracoes(self, employment: Dict, lines: List[str], start_idx: int) -> int:
        i = start_idx + 1

        while i < len(lines):
            line = lines[i]

            if re.match(r'^\d+\s+(?:\d{3}\.\d{5}|\d\.\d{3}\.\d{3}\.\d{3})', line) or 'Seq.' in line:
                return i

            if line.startswith('Matrícula'):
                return i
            if line.startswith('O INSS') or line.startswith('Página'):
                i = self._skip_page_break(lines, i)
                continue
            
            if line.strip():
                # Grupo 3: tokens MAIÚSCULA/dígito/hífen (IREC-LC123, PSC-MEN-SM-EC103),
                # com vírgula opcional. Validados por _coleta_indicadores, que descarta
                # palavras soltas que não pertencem a nenhuma família de indicador.
                comp_remu_pattern = r'(\d{2}/\d{4})\s+([\d\.,]+)((?:\s+[A-Z][A-Z0-9\-]*,?)*)'
                matches = list(re.finditer(comp_remu_pattern, line))

                for match in matches:
                    competencia = match.group(1)
                    remuneracao_str = match.group(2)
                    indicadores = _coleta_indicadores(match.group(3).split()) if match.group(3) else ""

                    employment['Remuneracoes'].append({
                        'Competencia': competencia,
                        'Remuneracao': self._parse_currency(remuneracao_str),
                        'Indicadores': indicadores
                    })
            
            i += 1
        
        return i
    
    def _parse_contribuinte_individual_table(self, employment: Dict, lines: List[str], start_idx: int) -> int:
        i = start_idx + 1
        
        while i < len(lines):
            line = lines[i]
            
            if re.match(r'^\d+\s+(?:\d{3}\.\d{5}|\d\.\d{3}\.\d{3}\.\d{3})', line) or 'Seq.' in line:
                return i

            if line.startswith('Matrícula'):
                return i
            if line.startswith('O INSS') or line.startswith('Página'):
                i = self._skip_page_break(lines, i)
                continue

            if line.strip() and re.match(r'\d{2}/\d{4}', line.strip()[:7]):
                for parts in _segmentos_por_competencia(line):
                    if len(parts) < 2:
                        continue
                    valores = [part for part in parts[1:] if _eh_valor(part)]
                    if valores:
                        employment['Remuneracoes'].append({
                            'Competencia': parts[0],
                            'Remuneracao': self._parse_currency(valores[-1]),
                            'Indicadores': _coleta_indicadores(parts)
                        })
            
            i += 1
        
        return i
    
    def _parse_facultativo_table(self, employment: Dict, lines: List[str], start_idx: int) -> int:
        i = start_idx + 1
        
        while i < len(lines):
            line = lines[i]
            
            if re.match(r'^\d+\s+(?:\d{3}\.\d{5}|\d\.\d{3}\.\d{3}\.\d{3})', line) or 'Seq.' in line:
                return i

            if line.startswith('Matrícula'):
                return i
            if line.startswith('O INSS') or line.startswith('Página'):
                i = self._skip_page_break(lines, i)
                continue

            if line.strip() and re.match(r'\d{2}/\d{4}', line.strip()[:7]):
                # Colunas: Competência | Data Pgto. | Contribuição | Salário
                # Contribuição | Indicadores — uma ou duas vezes por linha.
                for parts in _segmentos_por_competencia(line):
                    if len(parts) < 3:
                        continue
                    valores = [part for part in parts[1:] if _eh_valor(part)]
                    if not valores:
                        continue
                    remu = {
                        'Competencia': parts[0],
                        'Remuneracao': self._parse_currency(valores[-1]),
                        'Indicadores': _coleta_indicadores(parts)
                    }
                    # Valor recolhido: só quando a linha traz as duas colunas
                    # de valor (Contribuição e Salário Contribuição).
                    if len(valores) >= 2:
                        remu['Contribuicao'] = self._parse_currency(valores[-2])
                    data_pgto = next((part for part in parts[1:] if _DATA_RE.match(part)), None)
                    if data_pgto:
                        remu['Data_Pagamento'] = data_pgto
                    employment['Remuneracoes'].append(remu)
            
            i += 1
        
        return i
    
    def _skip_page_break(self, lines: List[str], i: int) -> int:
        """
        A remuneração table can continue across PDF page breaks. Each break
        injects a footer ("O INSS poderá...") plus a repeated page header
        (INSS / CNIS / Identificação / NIT / Relações Previdenciárias) in the
        MIDDLE of the table. This skips that furniture and returns the index
        where the table resumes — or the next vínculo header if the vínculo
        really ended. Without this, parsing stopped at the first page break and
        dropped every competência after page 1 (e.g. a CLT vínculo with ~220
        monthly remunerações kept only ~30).
        """
        n = len(lines)
        j = i + 1
        while j < n:
            stripped = lines[j].strip()
            # Real boundary: next vínculo sequence header -> stop here.
            if re.match(r'^\d+\s+(?:\d{3}\.\d{5}\.\d{2}-\d|\d\.\d{3}\.\d{3}\.\d{3}-\d)', lines[j]):
                return j
            # Table resumes at a competência row (MM/YYYY ...).
            if re.match(r'\d{2}/\d{4}', stripped[:7]):
                return j
            # Last line of the repeated page header; data resumes after it.
            if stripped.startswith('Relações Previdenciárias'):
                return j + 1
            j += 1
        return j

    def _parse_regular_remuneracao_line(self, employment: Dict, line: str):
        pass
    
    def _parse_contribuinte_line(self, employment: Dict, line: str):
        pass
    
    def _parse_facultativo_line(self, employment: Dict, line: str):
        pass
    
    def _calculate_metadata(self, employment: Dict) -> Dict:
        data = employment.get('Data', {})
        remu = employment.get('Remuneracoes', [])
        
        nit_match = data.get('NIT') == self.personal_info.get('NIT')
        has_data_inicio = bool(data.get('Inicio'))
        has_data_fim = bool(data.get('Fim'))
        has_ultima_remu = bool(data.get('Ultima_Remu'))
        
        all_competences_complete = False
        all_date_matches = False
        
        if remu and has_data_inicio and has_data_fim:
            try:
                inicio = datetime.strptime(data['Inicio'], '%d/%m/%Y')
                fim = datetime.strptime(data['Fim'], '%d/%m/%Y')
                
                expected_months = []
                current = inicio.replace(day=1)
                end = fim.replace(day=1)
                while current <= end:
                    expected_months.append(current.strftime('%m/%Y'))
                    current += relativedelta(months=1)
                
                actual_months = [r['Competencia'] for r in remu]
                all_competences_complete = len(actual_months) == len(expected_months)
                all_date_matches = set(actual_months) == set(expected_months)
            except:
                pass
        
        return {
            'Nit_Match_Main_NIT': nit_match,
            'All_Competences_Complete': all_competences_complete,
            'Data_Inicio': has_data_inicio,
            'Data_Fim': has_data_fim,
            'Ultima_Remu': has_ultima_remu,
            'All_Date_Matches': all_date_matches
        }
    
    def _parse_currency(self, value: str) -> Optional[float]:
        if not value:
            return None
        try:
            texto = str(value).strip()
            # CNIS salvo de navegador em inglês sai com número americano
            # ("1,187.72", "408.40"). Valor do CNIS sempre tem centavos: o
            # último separador seguido de 2 dígitos é o decimal. "1.187,72" e
            # "1.187" (milhar sem centavos) continuam no formato brasileiro.
            if texto.rfind('.') > texto.rfind(',') and re.search(r'\.\d{2}$', texto):
                cleaned = texto.replace(',', '')
            else:
                cleaned = texto.replace('.', '').replace(',', '.')
            return float(cleaned)
        except:
            return None
    
    def export_to_json(self, output_path: str):
        results = {
            'personal_info': self.personal_info,
            'employment_relationships': self.employment_relationships
        }
        
        with open(output_path, 'w', encoding='utf-8') as f:
            json.dump(results, f, ensure_ascii=False, indent=2)
        
        print(f"[SUCCESS] Exported to {output_path}")


if __name__ == "__main__":
    parser = CNISParserFinal(pdf_path="CNIS1.pdf", debug=True)
    results = parser.parse()
    parser.export_to_json("cnis_extracted_final.json")
    
    print("\n" + "="*60)
    print("PARSING SUMMARY")
    print("="*60)
    print(f"Personal Info: {parser.personal_info}")
    print(f"\nEmployment Relationships: {len(parser.employment_relationships)}\n")
    
    for emp in parser.employment_relationships[:10]:
        seq = emp['sequence']
        origem = emp['Data'].get('Origem_Vinculo', 'Unknown')
        matricula = emp['Data'].get('Matricula_Trabalhador', '')
        num_remu = len(emp.get('Remuneracoes', []))
        
        print(f"Seq {seq}: {origem[:60]}")
        if matricula:
            print(f"  Matrícula: {matricula}")
        print(f"  Tipo: {emp['Data'].get('Tipo_Filiado_Vinculo', 'N/A')}")
        print(f"  Remunerações: {num_remu}")
        if emp.get('Remuneracoes'):
            print(f"  First: {emp['Remuneracoes'][0]}")
        print()
    
    print("="*60)

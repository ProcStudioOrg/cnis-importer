# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [1.2.0] - 2026-12-17

### Fixed
- CNIS reimpresso dentro de um processo administrativo do INSS (PROCADM) voltava com 0 vínculos. O PDF recortado do processo tem o texto sem o caractere de espaço (as palavras saíam coladas) e traz, no topo de cada página, o carimbo do portal ("Página N de M" e "Anexo ID: n"), que o parser lia como a paginação do CNIS. Detectado o carimbo, o texto é lido pela fração do corpo da fonte (`x_tolerance_ratio`) e as duas linhas do carimbo saem da página.
- NIT no formato do Portal CNIS (`1.247.566.390-3`) reconhecido junto com o formato `121.59960.98-7`.
- Cabeçalhos abreviados do Portal CNIS ("Dt. Início", "Compet. ... Salário Contrib.") reconhecidos; as famílias de layout `vinculo:portal_dt_inicio`, `recolhimento:sem_indicadores` e `contribuicao:colunas_abreviadas` entram na lista de cabeçalhos conhecidos.

## [1.1.0] - 2026-12-15

### Fixed
- Recolhimento logo depois de um benefício não vira mais benefício.
- Indicador não vaza para a linha vizinha da mesma competência; células de indicador em várias linhas e cortadas pela quebra de página são reconstruídas (sem pegar cabeçalho/rodapé da página).
- PDF com caractere corrompido (U+FFFD) no layout: Autônomo, Empresário, Benefício etc. voltam a ser reconhecidos.
- Autônomo, Empresário / Empregador e Trabalhador Avulso ganham tipo.
- Layout 2019–2021: o tipo do vínculo (impresso depois das datas) volta a ser lido; só a coluna de fato vazia é inferida da Origem, com `Tipo_Inferido=true`.
- Valores em formato americano ("1,187.72") lidos certo; vínculo reimpresso no topo da página não duplica; indicador do cabeçalho quebrado em 2 linhas não vai para o nome do empregador; indicador de um tomador não é copiado para outro com a mesma competência e valor; "Contribuinte em Dobro" mapeado.

### Added
- `cnisValidacao.layout` (famílias de layout reconhecidas e cabeçalhos desconhecidos) e `seq_faltando` (lacuna na numeração dos vínculos marca o parse como incompleto).

Validação completa contra a planilha do Tramitação Inteligente em `agents/rationals/2026-12-15-validacao-tramitacao.md`.

### Documentação interna

- Piloto de tarefas no terminal com acesso central, wrapper por projeto e consulta do histórico PRC; Linear permanece oficial até o corte coordenado.

### Added
- Flask REST API wrapper for CNIS parser (api.py)
- Three endpoints: /health, /parse, /parse/summary
- API runs on port 8000 with multipart/form-data file upload
- Test script for API endpoints (test_api.sh)
- Extraction date parsing from "Extrato Previdenciário" header (Data_Extracao field)

### Added - Ruby Implementation
- Implemented `cnis_parser.rb` - Ruby version for Rails integration
- Added `Gemfile` with pdf-reader dependency
- Created comprehensive Rails integration guide in `RUBY_USAGE.md`
- Examples for:
  - Standalone Ruby usage
  - Rails service objects
  - Controller integration
  - Background jobs (Sidekiq)
  - ActiveRecord models and migrations
  - RSpec tests
- Hybrid approach documentation (Python + Ruby)
- Comparison document `PYTHON_VS_RUBY.md`

## [1.0.0] - 2025-11-28 - Python Implementation

### Added
- Implemented `cnis_parser_final.py` with robust text-based parsing
- Employment relationships now properly structured with sequence, Data, Remuneracoes, and Metadata
- Remunerations are parsed left-to-right (horizontally) as they appear in the PDF
- Multi-page sequence support - sequences spanning multiple pages are correctly extracted
- Proper detection and handling of different employment types:
  - **Regular Employment** (Empregado ou Agente) - Standard remunerations table
  - **Contribuinte Individual** - Special table with Contrat./Cooperat., Estabelecimento, Tomador columns
  - **Facultativo** - Contributions table with Data Pgto., Contribuição, Salário Contribuição
- Metadata validation for each employment relationship:
  - `Nit_Match_Main_NIT`: Validates NIT matches personal info
  - `All_Competences_Complete`: Checks if all expected months are present
  - `Data_Inicio`: Validates presence of start date
  - `Data_Fim`: Validates presence of end date
  - `Ultima_Remu`: Validates presence of last remuneration date
  - `All_Date_Matches`: Validates if competências cover the entire employment period
- Proper handling of Brazilian date format (DD/MM/YYYY and MM/YYYY)
- Proper handling of Brazilian currency format (1.234,56 → 1234.56)
- JSON export in the exact requested format
- Added `requirements_simple.txt` for minimal dependencies
- Added `IMPLEMENTATION_SUCCESS.md` and `USAGE.md` documentation

### Changed
- Switched from table-based extraction to text-based parsing for better accuracy
- Refactored employment relationship extraction to match requested JSON structure
- Improved remuneration parsing to handle horizontal table layout
- Enhanced date range validation to calculate expected vs actual months
- Better separation of Origem_Vinculo and Matricula_Trabalhador fields
- Proper handling of multi-line company names (e.g., "AGRUPAMENTO DE CONTRATANTES/COOPERATIVAS")
- Improved Indicadores extraction for each employment type

### Fixed
- Fixed Origem_Vinculo concatenation with Matricula_Trabalhador (Seq 7)
- Fixed AGRUPAMENTO DE CONTRATANTES/COOPERATIVAS multi-line parsing (Seq 8-11, 13)
- Fixed remuneration values for Contribuinte Individual (was extracting company code instead of amount)
- Fixed Indicadores extraction (IREM-ACD, PREC-FACULTCONC, etc.)
- Fixed Facultativo contributions parsing to use Salário Contribuição
- Fixed handling of empty columns in tables
- Fixed remuneration extraction to parse left-to-right instead of top-to-bottom
- Fixed multi-page sequence handling - sequences now correctly span across pages
- Fixed metadata calculation to properly validate employment periods
- Fixed NIT extraction to handle the main personal NIT correctly
- Fixed company code extraction from employment headers

## [0.1.0] - Initial Implementation

### Added
- Initial CNIS parser with personal info extraction
- Visual debugging with pdfplumber
- Basic employment and contribution detection
- Excel and JSON export capabilities

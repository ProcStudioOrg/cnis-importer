# Validação do extrator contra a planilha do Tramitação Inteligente (15/12/2026)

Pedido direto do Bruno: processar cada CNIS duas vezes, uma pela planilha do Tramitação
Inteligente (fonte da verdade, último mês de assinatura do escritório) e outra por este
extrator, e corrigir o extrator até os dois baterem. Depois, regressão dentro do ProcStudio
que rode todo mês e sempre que o extrator ou a planilha mudar (PR no ProcStudio, `Cnis::RegressionWatchJob`).

## Como foi medido

- Corpus: os CNIS do escritório no NAS, deduplicados por sha1 (370 únicos, emitidos de 2016 a 2026).
  Ficam fora do git (dados de cliente); trabalho em `/Volumes/BPSSD/cnis-validacao-20261215/`.
- Tramitação: a resposta de `POST /cnis_parses` (o JSON estruturado que alimenta a planilha deles)
  e o `spreadsheetData` salvo depois da importação.
- Nosso lado: `parse_pdf` + `transform_to_planilha`, o mesmo caminho de `/api/v1/parse/planilha`.
- Comparação campo a campo: dados pessoais, número de vínculos, início/fim, tipo, indicadores
  (o Tramitação junta no vínculo os indicadores das remunerações; normalizamos para a união),
  empregador, benefício (NB, espécie, situação), cada remuneração (competência, valor, indicadores)
  e o `atividadeTipo` da planilha.

## O que estava errado aqui (e foi corrigido)

| # | Sintoma | Causa | Correção |
|---|---|---|---|
| A | Recolhimento depois de um benefício virava benefício | `_seq_row_is_beneficio` subia até um cabeçalho de benefício anterior quando o cabeçalho mais próximo era de recolhimento | o cabeçalho "Seq. NIT" mais próximo decide |
| B | Tipo vazio ou "empregado" em PDF com U+FFFD (`Aut�nomo`, `Empres�rio`) | o PDF traz o caractere corrompido | `_repara_fffd` restaura só palavras do layout (nunca nomes) |
| C | Autônomo, Empresário e Trabalhador Avulso sem tipo | faltavam em `TIPO_KEYWORDS` / `type_mapper` | mapeados (autônomo e empresário = contribuinte individual) |
| D | Indicador de uma linha aparecia na linha vizinha da mesma competência | a passada por coordenadas casava só por competência | chave (seq, competência, valor) e reconstrução de célula por linhas visuais |
| E | Indicador cortado pela quebra de página (`PSC-MEN-SM-` / `EC103`) | célula dividida entre páginas; cabeçalho e rodapé da página entravam na célula | célula pendente atravessa a página; cabeçalho ("Nome:", logotipo "INSS"), rodapé ("O INSS poderá…") ignorados |
| F | Layout novo do INSS passava em silêncio | nada registrava o layout | `cnisValidacao.layout` (famílias e cabeçalhos desconhecidos) e `seq_faltando` (lacuna na numeração = extrato parcial ou OCR ruim, marca `complete=false`) |
| G | Vínculo sem "Tipo Filiado" (layout 2019–2021) ficava sem tipo, e a planilha tratava como empregado | o próprio CNIS deixa a coluna vazia e põe a categoria na Origem | tipo inferido da Origem (`AUTÔNOMO`, `RECOLHIMENTO`, `… CONTRATANTES/COOPERATIVAS` = contribuinte individual; empregador com CNPJ = empregado), com `Tipo_Inferido=true` |

## Onde o Tramitação erra (conferido no PDF; vira correção no gabarito, não no extrator)

- Descarta indicador de célula quebrada em 2 ou 3 linhas (IVLR-DARF-LIMITADO, IREM-VINC-PROC-TRAB,
  PREM-VINC-PROC-TRAB, IUTILIZ-EXC-EC103, IREC-LIM-SM, IAGRUP-*-EC103, IREM-SEM-DIAS-INTERM…).
- Corta `PVIN-REC-PROC-TRAB` em `PVIN-RE`.
- Benefício "0 - ATIVO" com Data Fim futura vira CESSADO.
- Tipo com U+FFFD cai em "empregado".
- Perde as competências da primeira linha depois de uma quebra de página (1 caso).

## O que continua diferente, de propósito

- O Tramitação recusa (422) PDF digitalizado/OCR e o documento "Valores Consolidados"; nós
  aceitamos. Risco: OCR ruim gera dado errado sem aviso. Com o item F, OCR com lacuna de Seq.
  agora volta `complete=false`.
- O Tramitação lê o "extrato simplificado" (Relações Previdenciárias, sem remunerações); nós
  recusamos com `UnsupportedCnisError` (já era assim). Ver BACKLOG.

## Famílias de layout vistas (por ano de emissão)

- até 2018: `vinculo:cnpj_cei_cpf`
- 2019–2021: `vinculo:datas_antes_do_tipo` + `recolhimento:datas_antes_do_tipo`
- 2022 em diante: `vinculo:cod_emp+matricula` + `recolhimento:tipo_antes_das_datas`

## Testes

`tests/test_validacao_tramitacao_2026_12.py`, só com dados sintéticos (coordenadas fabricadas
reproduzindo cada caso). Nenhum CNIS real entra no repositório.

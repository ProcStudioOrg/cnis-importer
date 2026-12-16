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
| G | Tipo perdido no layout 2019–2021 (126 CNIS: contribuinte individual, doméstico, facultativo e segurado especial viravam empregado ou vazio) | o tipo vem depois das datas ("… 01/04/2003 31/12/2017 Contribuinte Individual") e o leitor só juntava palavras do tipo antes da primeira data | o tipo é lido até a próxima data ou indicador; só quando a coluna vem de fato vazia ele é inferido da Origem (`AUTÔNOMO`, `RECOLHIMENTO`, `… CONTRATANTES/COOPERATIVAS`), com `Tipo_Inferido=true` |
| H | Valores 100× maiores ou truncados (R$ 408,40 lido como 40.840; R$ 1.187,72 como 1,19) | CNIS salvo de navegador em inglês imprime "408.40" e "1,187.72" | o último separador seguido de 2 dígitos é o decimal; família `valores:formato_us` no layout |
| I | Vínculo duplicado | o INSS reimprime a linha do vínculo no topo da página seguinte | duas entradas seguidas com o mesmo Seq. e o mesmo cabeçalho viram uma |
| J | Indicador do cabeçalho do vínculo ia para o nome do empregador ("PEXT, PADM-EMPR," / "PRES-EMPR") | célula quebrada em 2 linhas | linha seguinte só com códigos, depois de vírgula, é indicador |
| K | Indicador de um tomador copiado para todos (quadro de contratantes: mesma competência e valor) | a chave (seq, competência, valor) colidia | entra a n-ésima ocorrência na chave; contagem divergente entre as passadas vira aviso |
| L | "Contribuinte em Dobro" sem atividadeTipo | faltava no `type_mapper` | contribuinte individual |

## Números (370 CNIS únicos)

- Tramitação: 352 lidos e salvos, 5 extratos simplificados lidos sem salvar, 13 recusados (HTTP 422: OCR/digitalizado e "Valores Consolidados").
- Nós: 365 lidos, 5 recusados (4 extratos simplificados e 1 relatório "Relações Previdenciárias - Portal CNIS" digitalizado de 2017).
- Lidos pelos dois: 352. Iguais campo a campo: 117 (33,2%) antes, 319 (90,6%) depois. Os 33 restantes divergem só onde o Tramitação erra, conferido no PDF (155 divergências): com o gabarito corrigido, 352 de 352.

## Onde o Tramitação erra (conferido no PDF; vira correção no gabarito, não no extrator)

- Descarta indicador de célula quebrada em 2 ou 3 linhas (IVLR-DARF-LIMITADO, IREM-VINC-PROC-TRAB,
  PREM-VINC-PROC-TRAB, IUTILIZ-EXC-EC103, IREC-LIM-SM, IAGRUP-*-EC103, IREM-SEM-DIAS-INTERM…).
- Corta `PVIN-REC-PROC-TRAB` em `PVIN-RE`.
- Benefício "0 - ATIVO" com Data Fim futura vira CESSADO.
- Tipo com U+FFFD cai em "empregado".
- Perde ou desloca dado da linha cortada pela quebra de página (2 casos).
- Benefício INDEFERIDO no PDF devolvido como ATIVO (1 caso).

## O que continua diferente, de propósito

- O Tramitação recusa (422) PDF digitalizado/OCR e o documento "Valores Consolidados"; nós
  aceitamos. Risco: OCR ruim gera dado errado sem aviso. Com o item F, OCR com lacuna de Seq.
  agora volta `complete=false`.
- O Tramitação lê o "extrato simplificado" (Relações Previdenciárias, sem remunerações) e o relatório
  "Relações Previdenciárias - Portal CNIS" digitalizado; nós recusamos os dois com `UnsupportedCnisError`
  (já era assim). Ver BACKLOG.

## Famílias de layout vistas (por ano de emissão)

- até 2018: `vinculo:cnpj_cei_cpf`
- 2019–2021: `vinculo:datas_antes_do_tipo` + `recolhimento:datas_antes_do_tipo`
- 2022 em diante: `vinculo:cod_emp+matricula` + `recolhimento:tipo_antes_das_datas`

## Testes

`tests/test_validacao_tramitacao_2026_12.py`, só com dados sintéticos (coordenadas fabricadas
reproduzindo cada caso). Nenhum CNIS real entra no repositório.

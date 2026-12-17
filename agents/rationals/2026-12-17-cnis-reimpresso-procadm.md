# CNIS reimpresso em processo administrativo (PROCADM): 0 vínculos (17/12/2026)

Pedido direto do Bruno. No ProcStudio, `POST /chats/:id/documents/:doc_id/planilha` recorta com
`qpdf` as páginas do extrato do CNIS de dentro do PROCADM e manda ao parser; o parser devolvia 0
vínculos e o endpoint respondia 422 `CNIS_SEM_PERIODOS`. Nenhum dado de cliente neste arquivo; os
testes usam PDF sintético (`tests/test_cnis_reimpresso_em_processo.py`).

## Causas (medidas no recorte de 14 páginas de um PROCADM real)

1. **Palavras coladas.** O PDF do processo não tem o caractere de espaço no texto do CNIS: só o
   vão de 0,278 em da Helvetica (2,78 pt a 10 pt). O `x_tolerance=3` do pdfplumber é maior que o
   vão e junta tudo ("IdentificaçãodoFiliado", "Seq. NIT CódigoEmp. OrigemdoVínculo"), então o
   cabeçalho de tabela e os marcadores do parser não casavam. Os CNIS baixados do Meu INSS têm
   espaço de verdade e não sofrem disso (370 CNIS do corpus de 15/12 inalterados).
2. **Carimbo do processo.** Cada página abre com `Página N de M` (paginação do PROCESSO, ex.: 55
   de 93) e `Anexo ID: n`, acima do `Página n de m` do CNIS. `_validate_page_completeness` pegava
   o maior "de M" (93) e acusava extrato truncado (`complete=false`).
3. **Layout do Portal CNIS** (o mesmo extrato visto pelo portal, não pelo Meu INSS): o NIT vem
   `1.247.566.390-3` (os regex só aceitavam `121.59960.98-7`) e os cabeçalhos são abreviados
   (`Dt. Início`, `Compet. ... Salário Contrib.`). Sem tratar isso, mesmo com o texto limpo ainda
   saíam 0 vínculos, e os recolhimentos do contribuinte individual vinham sem competências.

## Correção (só no caso detectado)

- `_e_cnis_reimpresso_em_processo`: o PDF é reimpressão quando alguma página abre com as duas
  linhas do carimbo (`Página N de M` seguida de `Anexo ID: n`). A decisão é pelo carimbo, nunca
  pelo resultado da leitura: nada de "tenta com uma tolerância e, se não der, com outra".
- Detectado: `extract_text`/`extract_words` usam `x_tolerance_ratio=0.15` (fração do corpo da
  fonte: o espaço mede 0,28 em, a folga entre letras fica abaixo de 0,1 em) e `_tira_carimbo_de_processo`
  remove as duas linhas do carimbo. Não detectado: o caminho é exatamente o de antes.
- NIT em dois formatos nos regex de vínculo; `Compet.`/`Salário Contrib.` entram no despacho da
  tabela de contribuições; três famílias novas em `_LAYOUT_FAMILIAS` (cabeçalho conhecido não
  dispara o alerta de deriva de layout).

## Validação

- Corpus de 370 CNIS (`/Volumes/BPSSD/cnis-validacao-20261215`, fora do git), caminho real do
  serviço (`parse_pdf` + `transform_to_planilha`): 365 lidos e 5 recusados (extrato simplificado)
  antes e depois; saída bruta e planilha dos 365 idênticas campo a campo (só mudam os `uid` aleatórios
  dos períodos). `tests/compare_with_specs.py` (39 CNIS com specs) não roda aqui: `sensitive-f2/` e
  `specs/` não estão nesta máquina.
- Recorte real do PROCADM: de 0 para 5 vínculos e 404 remunerações/contribuições (3 empregos e 2
  recolhimentos de contribuinte individual), `seq_faltando=[]`, `complete=true`, paginação do próprio CNIS (14).

## Fora do escopo

- PROCADM cujo CNIS é imagem escaneada (sem texto): continua sem vínculos; é caso de OCR, não deste leitor.
- `Data_Extracao` não é lida no Portal CNIS (o cabeçalho tem outra ordem); o ProcStudio não usa o campo.

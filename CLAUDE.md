# cnis-importer

MOST SENSITIVE REPOSITORY, WITH `prc_djean`. FastAPI service that parses the CNIS PDF (the INSS
"Extrato Previdenciário") into JSON: personal data, employment links, benefits and the remuneration of each
month with its indicators. ProcStudio builds contribution time, grace period and retirement calculations on it.
A month dropped, a value read from the wrong column or a link that vanishes corrupts a person's retirement
calculation WITHOUT ANY ERROR. There are several CNIS layouts in circulation and new ones appear: the parser
has no layout-version detector, only heuristics, so every change can break a layout nobody is looking at.

<!-- MANDATORY-BLOCK:START (same text in every repository; reading it is mandatory) -->
## RATIONAL -> THE WORK COMES LINEAR, AGENTS or STRAIGHT PROMPTS FROM USER
< HARD GATE : IMPORTANT >

Work will come from LINEAR or AGENTS, or cards or directly from user prompts. This will be the rational of the work. If it's directly from user, no need to create new cards or issues. This is straight prompt from user. What you will need to do only is follow the git rules and additionaly ALWAYS save the rational at ./agents/rationals this will help during review and other users to understand the rules of the business, this will include the first prompts in witch the rational will be clear and the decisions made along with the original session. This will be the guidelines for code review follow the business rules prompted directly by the user.

< /HARD GATE >

## FFD, MF and SSH
Reading this section is mandatory.

**FFD - Full Fucker Dashboard**: the system that manages all the others. It is where ProcStudio is connected to the important business metrics, where Google and YouTube are connected, where the content is created. Practically everything that is needed lives here. Every computer (macmini, macbook, debian, debian2) needs practically unlimited access to the FFD. It lives on a home NAS server.

**MF - MasterFucker**: the user's personal clone, which manages Google, email, passwords, tokens and API keys. Anything you need in order to execute, you can ask it and it can answer. Need a Google login? It solves it. Need a specific screenshot? Need a search? It holds the SERPAI and Perplexity keys.

**SSH**: every machine needs access to every other one, to share resources. The macMini disk is full? Move it to debian2. debian2 is out of memory? Move it to debian. ProcStudio needs CI? Move it to debian. There are also h1 and h2 (see MasterFucker), which are our servers: H1 is the one that runs the code review, for example.

## Mandatory reading
- `CLAUDE-GIT.md` -> git rules, the same in every repository.
- `CLAUDE-LINEAR-ISSUES.md` -> Linear cards, the same in every repository.
- `agents/Reviewer_Agent.md` -> what the code review of this repository checks.
- `agents/Merger_Agent.md` -> how a reviewed PR gets merged.
<!-- MANDATORY-BLOCK:END -->

## Tarefas no terminal (piloto)

Leia [CLAUDE-TAREFAS.md](CLAUDE-TAREFAS.md) para usar `./agents/backlog` e consultar o histórico PRC. O Linear continua oficial até o corte coordenado; não execute as duas filas em paralelo.

## Repo facts
- Repository: `ProcStudioOrg/cnis-importer`
- Base branch (`<base>`): `main`
- Promotion branch (`<promotion>`): none
- Linear team: `PRC`
- Stack: Python 3.11 (image) / 3.12 (local), FastAPI, pdfplumber, pytest. The whole parser is `cnis_parser_final.py` (class `CNISParserFinal`).
- Install: `python3 -m venv venv && venv/bin/pip install -r requirements.txt -r requirements-dev.txt`
- Validation:
    - venv/bin/python -m pytest -v   (from the repo root; tests that need a real PDF skip, report them as SKIPPED, not PASS)
    - venv/bin/python -m py_compile cnis_parser_final.py
    - `python tests/compare_with_specs.py` needs the private CNIS history (`sensitive-f2/`, `specs/`), which is not on H1. You cannot run it: require its result in the PR instead.
- Deploy: Push to `main` deploys by itself (SSH, `git reset --hard`, restart) with NO test gate. Merging is deploying.
- Merger deploys: no (the pipeline does it on merge)
- Rationales: `agents/rationals/` (one file per piece of work: `<YYYY-MM-DD>-<slug>.md`)

## Read next
- `BACKLOG.md` (measured debts and the "out of scope" decisions)
- `agents/rationals/` (the post-mortem of the two-column payment bug is the model of what a rationale here looks like)
- `docs/cnis-indicadores.ts` (indicator table from Anexo V, Portaria DIRBEN/INSS 990/2022)
- `README.md` and `CHANGELOG.md` are partly stale: trust the code

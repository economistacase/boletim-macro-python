"""Vigia externo: confere se a semana corrente tem boletim publicado.

Por que existe
--------------
O gatilho `schedule` do GitHub Actions nao tem garantia de entrega. Em
07/12/2026 o evento foi simplesmente descartado: workflow ativo, segunda-feira,
e nenhuma execucao criada. Nada falhou, e por isso nada avisou — a notificacao
por issue do workflow so cobre execucao que roda e da errado, e nao existe
execucao nenhuma para falhar.

Multiplos horarios de cron reduzem a chance de perda, mas nao a eliminam, e
qualquer vigia que rode dentro do proprio Actions compartilha exatamente a
fraqueza que deveria cobrir. Dai este script: ele roda fora do GitHub, no
agendador da maquina do autor, e pergunta ao repositorio uma coisa so — qual a
data do ultimo boletim publicado.

Decisao
-------
A regra de "a semana ja tem boletim" nao e reimplementada aqui: o script
importa `dia_util.deve_gerar`, a mesma funcao que o portao do workflow usa, de
modo que vigia e portao nunca possam discordar.

- `em-dia`    -> a semana corrente ja tem boletim. Nada a fazer.
- `pendente`  -> ainda e dia util de segunda a quinta, a semana nao tem boletim
                 e todos os crons do dia ja deveriam ter disparado. Acionavel:
                 com `--disparar`, pede um `workflow_dispatch`, que e
                 precisamente o que o cron perdido teria feito.
- `cedo`      -> falta boletim, mas os crons do dia ainda nao venceram. O vigia
                 nao atropela o agendamento normal.
- `perdida`   -> a janela da semana (seg a qui) fechou sem boletim. Disparar nao
                 resolve mais, porque o portao recusa de sexta em diante e o
                 boletim sairia fora da sua semana de referencia. Só alerta.

Saida: relatorio em texto e codigo de saida 0 quando nao ha nada a corrigir ou
a correcao foi acionada, 1 quando ha perda consumada ou o disparo falhou — e
assim o agendador do Windows marca a tarefa como erro.

Uso:
    python python/vigia_boletim.py [--disparar] [--apos-hora N] [--log ARQUIVO]
                                   [--data AAAA-MM-DD]

Leitura do repositorio por API publica (nao precisa de token). O disparo usa o
`gh` ja autenticado na maquina. Somente biblioteca padrao.
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.request
from datetime import date, datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from dia_util import ULTIMO_DIA_DA_JANELA, deve_gerar, dia_util, segunda_da_semana

REPO = "economistacase/boletim-macro-python"
WORKFLOW = "boletim-macro-python.yml"
API = f"https://api.github.com/repos/{REPO}/commits?sha=main&per_page=40"

# "Boletim macro 2026-12-07 [bot]" — a data vem do assunto, nao do timestamp do
# commit: e a semana de referencia declarada pelo proprio boletim.
ASSUNTO = re.compile(r"^Boletim macro (\d{4}-\d{2}-\d{2}) \[bot\]")

# Ultimo cron do dia: 18:37 UTC. Depois desta hora local, um boletim ausente
# nao e mais questao de esperar.
# Hora local a partir da qual o vigia age, quando ele e apenas a rede de
# seguranca do cron: 18:37 UTC e o ultimo cron do dia. Como gatilho primario o
# valor passa a ser 0 — ele age na primeira batida do dia, e e o cron do Actions
# que fica de reserva.
HORA_PADRAO = 17


def ultimo_boletim():
    """Data do boletim mais recente em main, ou None se nao der para saber."""
    req = urllib.request.Request(
        API,
        headers={
            "User-Agent": "BoletimMacro-Vigia/1.0",
            "Accept": "application/vnd.github+json",
        },
    )
    with urllib.request.urlopen(req, timeout=45) as r:
        commits = json.loads(r.read().decode("utf-8"))
    for c in commits:
        m = ASSUNTO.match(c["commit"]["message"].splitlines()[0].strip())
        if m:
            return date.fromisoformat(m.group(1))
    return None


def em_execucao():
    """Ja existe execucao enfileirada ou em andamento?

    Como gatilho primario o vigia roda de 20 em 20 minutos, e a pipeline leva
    alguns minutos para commitar. Sem esta checagem, a batida seguinte ainda
    veria a semana sem boletim e pediria um segundo disparo: o grupo de
    concorrencia o enfileiraria e o portao o descartaria no fim, sem duplicar
    nada, mas gastando uma execucao a troco de nada. Se a execucao em curso
    fracassar, a batida seguinte nao encontra nada em andamento e tenta de
    novo — a retentativa continua intacta.
    """
    if not shutil.which("gh"):
        return False
    r = subprocess.run(
        ["gh", "run", "list", "--workflow", WORKFLOW, "--repo", REPO,
         "--limit", "5", "--json", "status"],
        capture_output=True, text=True,
    )
    if r.returncode != 0:
        return False
    try:
        return any(x.get("status") in ("queued", "in_progress", "waiting",
                                       "requested", "pending")
                   for x in json.loads(r.stdout))
    except (ValueError, AttributeError):
        return False


def disparar():
    """Pede um workflow_dispatch via gh. Devolve (ok, mensagem)."""
    if not shutil.which("gh"):
        return False, "gh nao encontrado no PATH; disparo impossivel"
    r = subprocess.run(
        ["gh", "workflow", "run", WORKFLOW, "--ref", "main", "--repo", REPO],
        capture_output=True, text=True,
    )
    if r.returncode != 0:
        return False, (r.stderr or r.stdout).strip() or "gh falhou sem mensagem"
    return True, "workflow_dispatch aceito"


def janela_fechada(hoje, ultimo):
    """A semana de `hoje` passou da quinta sem boletim?"""
    if hoje.weekday() <= ULTIMO_DIA_DA_JANELA:
        return False
    segunda = segunda_da_semana(hoje)
    if ultimo is not None and ultimo >= segunda:
        return False
    # Nenhum dia util de seg a qui? Semana sem janela: nao e perda.
    return any(dia_util(segunda + timedelta(days=i))
               for i in range(ULTIMO_DIA_DA_JANELA + 1))


def avaliar(hoje, agora_hora, ultimo, apos_hora):
    """Devolve (estado, explicacao)."""
    segunda = segunda_da_semana(hoje)
    quando = f"ultimo boletim: {ultimo.isoformat() if ultimo else 'desconhecido'}"

    if ultimo is not None and ultimo >= segunda:
        return "em-dia", f"semana de {segunda.isoformat()} ja publicada ({quando})"

    if janela_fechada(hoje, ultimo):
        return "perdida", (
            f"a janela de seg a qui da semana de {segunda.isoformat()} fechou "
            f"sem boletim ({quando}); disparar agora publicaria fora da semana "
            "de referencia, e o portao recusaria"
        )

    if not deve_gerar(hoje, ultimo):
        # Fim de semana ou feriado dentro da janela: ainda ha dias uteis a vir.
        return "em-dia", (
            f"{hoje.isoformat()} nao e dia de gerar (fim de semana ou feriado); "
            f"a janela da semana segue aberta ({quando})"
        )

    if agora_hora < apos_hora:
        return "cedo", (
            f"falta o boletim da semana de {segunda.isoformat()}, mas ainda sao "
            f"{agora_hora}h e o ultimo cron do dia vence as {apos_hora}h "
            f"locais ({quando})"
        )

    # Como gatilho primario (apos_hora = 0) nao ha cron vencido a invocar: a
    # razao de agir e simplesmente que hoje e dia de gerar e falta o boletim.
    razao = ("e dia de gerar" if apos_hora <= 0
             else f"os crons de {hoje.isoformat()} ja venceram")
    return "pendente", (
        f"falta o boletim da semana de {segunda.isoformat()} e {razao} ({quando})"
    )


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--disparar", action="store_true",
                   help="no estado 'pendente', pede workflow_dispatch via gh")
    p.add_argument("--apos-hora", type=int, default=HORA_PADRAO,
                   help=f"hora local a partir da qual age (padrao {HORA_PADRAO})")
    p.add_argument("--log", help="arquivo onde anexar uma linha por execucao")
    p.add_argument("--data", help="data de referencia (AAAA-MM-DD); padrao hoje")
    a = p.parse_args(argv)

    agora = datetime.now()
    hoje = date.fromisoformat(a.data) if a.data else agora.date()

    try:
        ultimo = ultimo_boletim()
    except Exception as e:
        linha = f"indefinido: nao foi possivel consultar o repositorio ({e})"
        print(linha)
        registrar(a.log, agora, linha)
        # Indisponibilidade de rede nao e perda de boletim: nao alarma.
        return 0

    estado, porque = avaliar(hoje, agora.hour, ultimo, a.apos_hora)
    linhas = [f"{estado}: {porque}"]
    codigo = 1 if estado == "perdida" else 0

    if estado == "pendente":
        if a.disparar and em_execucao():
            linhas.append("  disparo: dispensado, ja ha execucao em andamento")
        elif a.disparar:
            ok, msg = disparar()
            linhas.append(f"  disparo: {msg}")
            codigo = 0 if ok else 1
        else:
            linhas.append("  disparo: nao solicitado (use --disparar)")
            codigo = 1

    for l in linhas:
        print(l)
    registrar(a.log, agora, " | ".join(x.strip() for x in linhas))
    return codigo


def registrar(caminho, agora, texto):
    if not caminho:
        return
    try:
        os.makedirs(os.path.dirname(os.path.abspath(caminho)), exist_ok=True)
        with open(caminho, "a", encoding="utf-8") as f:
            f.write(f"{agora.isoformat(timespec='seconds')}  {texto}\n")
    except OSError as e:
        print(f"AVISO: nao foi possivel escrever em {caminho}: {e}",
              file=sys.stderr)


if __name__ == "__main__":
    sys.exit(main())

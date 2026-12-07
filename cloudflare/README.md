# Gatilho externo do boletim

Este diretório contém o relógio da pipeline: um Cloudflare Worker que, em
horário fixo, pede ao GitHub um `repository_dispatch` e com isso inicia o
workflow do boletim.

## Por que não basta o cron do GitHub Actions

O evento `schedule` do Actions é de melhor esforço, sem garantia de hora nem de
entrega. Medido sobre as 45 execuções agendadas deste repositório desde
junho/2026, o atraso cresceu de forma monótona:

| Mês | Atraso típico | Pior do mês |
|---|---|---|
| agosto/2026 | 1,0h | 7,3h |
| setembro/2026 | 6,1h | 7,9h |
| outubro/2026 | 6,6h | 9,5h |
| novembro/2026 | 9,0h | 13,2h |
| 07/12/2026 | — | evento descartado |

As segundas eram as piores — 20:11, 21:57, 23:12 UTC — justamente o dia em que o
boletim deve sair. Com atraso dessa ordem não existe horário de publicação, só
existe "em algum momento do dia". Os crons do Actions seguem configurados, mas
como **reserva**.

A tarefa agendada na máquina do autor (`python/vigia_boletim.py`) resolve a
precisão, e é o gatilho primário quando a máquina está ligada. Este Worker cobre
o caso em que ela não está — viagem, por exemplo.

## O que o Worker deliberadamente não faz

Ele **não decide** se o boletim deve sair. Essa regra vive em
`python/dia_util.py` e é aplicada pelo portão do workflow. Duplicar regra de
negócio em dois lugares já custou um boletim a este projeto.

A consequência prática é boa: disparo repetido é inofensivo. Se a semana já tem
boletim, o portão encerra em segundos sem publicar nada. É por isso que há três
crons, e que o Worker pode conviver com a tarefa local e com os crons do Actions
sem nunca gerar boletim em duplicidade.

## Horários

Configurados em `wrangler.toml`, em UTC (Brasília = UTC−3):

| Cron | Hora de Brasília | Papel |
|---|---|---|
| `20 10 * * 1-4` | 07:20, seg–qui | disparo principal; boletim no ar antes das 10h |
| `20 11 * * 1-4` | 08:20, seg–qui | segunda tentativa |
| `20 12 8-15 * *` | 09:20, dias 8–15 | janela de divulgação do IPCA |

São três porque o plano gratuito permite 5 Cron Triggers por conta e há
documentação antiga falando em 3 por Worker; três cabe nas duas leituras.

## Como implantar pelo painel da Cloudflare

Este caminho não exige instalar nada. É o recomendado aqui, porque não há Node
nesta máquina.

1. **Crie o token do GitHub.** Em <https://github.com/settings/personal-access-tokens/new>,
   um *fine-grained token*:
   - *Repository access*: somente `boletim-macro-python`.
   - *Permissions* → *Repository permissions* → **Contents: Read and write**.
     É a permissão que `repository_dispatch` exige, e nada além dela é
     necessário.
   - *Expiration*: anote a data. Token vencido = boletim que para de sair.
     Veja "Quando algo falha" abaixo.

2. **Crie o Worker.** Em *Workers & Pages* → *Create* → *Start with Hello World*
   → nome `boletim-macro-gatilho` → *Deploy*. Depois *Edit code*, apague o
   conteúdo e cole o de [`worker.js`](worker.js). *Deploy* novamente.

3. **Configure as variáveis.** Em *Settings* → *Variables and Secrets*:
   - `REPO` = `economistacase/boletim-macro-python`, tipo *Text*.
   - `GITHUB_TOKEN` = o token do passo 1, tipo **Secret**.

4. **Configure os horários.** Em *Settings* → *Triggers* → *Cron Triggers*,
   adicione as três expressões da tabela acima.

5. **Teste.** Em *Settings* → *Triggers*, use *Trigger scheduled event*; ou
   espere o próximo horário. Confirme em
   <https://github.com/economistacase/boletim-macro-python/actions> que apareceu
   uma execução com evento `repository_dispatch`.

## Como implantar por linha de comando

Requer Node.js. Dentro deste diretório:

```sh
npx wrangler secret put GITHUB_TOKEN   # cola o token quando pedir
npx wrangler deploy
npx wrangler tail                      # acompanha as invocações
```

`REPO` e os horários já vêm de `wrangler.toml`.

## Quando algo falha

O Worker lança exceção se o POST não voltar `204`, e a Cloudflare contabiliza
isso como invocação falha do Cron Trigger. Sem isso, um token expirado deixaria
de publicar em silêncio — que é exatamente o modo de falha que originou todo
este arranjo.

Três camadas cobrem o resto:

- `python/vigia_boletim.py`, quando a máquina do autor está ligada, detecta o
  estado `perdida` (a janela de seg a qui fechou sem boletim) e devolve código
  de erro ao Agendador de Tarefas.
- O passo de notificação do workflow abre uma issue quando a execução roda e
  falha.
- Os crons do Actions publicam, com atraso, no dia em que tudo acima falhar.

Nenhuma dessas camadas avisa se o token do Worker vencer **e** a máquina do
autor ficar desligada **e** os crons do Actions forem descartados. Para esse
caso não há automação: a defesa é a data de expiração do token, anotada no
passo 1.

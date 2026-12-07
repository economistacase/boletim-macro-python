/**
 * Gatilho externo do Boletim Macro.
 *
 * Por que existe
 * --------------
 * O evento `schedule` do GitHub Actions nao entrega em hora marcada. Medido
 * sobre as 45 execucoes agendadas deste repositorio desde junho/2026, o atraso
 * cresceu de forma monotona — 0,4h em agosto, 6,1h em setembro, 9,0h em
 * novembro, 13,2h em 30/11 — e em 07/12 o evento foi descartado: workflow
 * ativo, segunda-feira, nenhuma execucao criada. Com atraso dessa ordem nao
 * existe horario de publicacao.
 *
 * A tarefa agendada na maquina do autor resolve a precisao, mas nao serve
 * quando a maquina esta desligada — em viagem, por exemplo. Este Worker e o
 * relogio que nao depende de nenhum equipamento do autor: um cron da Cloudflare
 * e um unico POST de `repository_dispatch`.
 *
 * O que ele deliberadamente NAO faz
 * ---------------------------------
 * Nao decide se o boletim deve sair. Essa regra vive em `python/dia_util.py` e
 * e aplicada pelo portao do workflow; duplicar regra de negocio em dois lugares
 * ja custou um boletim a este projeto. O Worker so bate na porta — se a semana
 * ja tem boletim, o portao encerra em segundos sem publicar nada, e por isso
 * disparo repetido e inofensivo.
 *
 * Falha visivel: um POST recusado (token expirado, por exemplo) lanca excecao,
 * o que a Cloudflare contabiliza como invocacao falha do Cron Trigger. Sem
 * isso, um token morto deixaria de publicar em silencio.
 */

const API_VERSION = "2022-11-28";

export default {
  async scheduled(event, env) {
    const repo = env.REPO;
    const resp = await fetch(`https://api.github.com/repos/${repo}/dispatches`, {
      method: "POST",
      headers: {
        Authorization: `Bearer ${env.GITHUB_TOKEN}`,
        Accept: "application/vnd.github+json",
        "X-GitHub-Api-Version": API_VERSION,
        "Content-Type": "application/json",
        // Nome genérico de propósito: nada de dado pessoal sai daqui.
        "User-Agent": "BoletimMacro-Gatilho/1.0",
      },
      body: JSON.stringify({
        event_type: "boletim-agendado",
        client_payload: { origem: "cloudflare", cron: event.cron },
      }),
    });

    // 204 No Content é o sucesso esperado de repository_dispatch.
    if (resp.status !== 204) {
      const corpo = await resp.text();
      throw new Error(
        `repository_dispatch recusado: HTTP ${resp.status} ${corpo.slice(0, 300)}`
      );
    }
    console.log(`dispatch enviado (cron ${event.cron})`);
  },
};

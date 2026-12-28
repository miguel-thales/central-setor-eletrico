// Programa do dia: o que o ONS fechou na véspera, hora a hora, por que as térmicas entram e o quanto o programa costuma acertar.
import { h, dados, num, sinal, ms, data, dia, MESES_LONGOS, NOMES, CURTOS, SUBS, segmentos, cabeca, secao, tabela, trocar, gravar } from '../nucleo.js';
import { grafico, pequenos } from '../graficos.js';
import { calor, divergente } from '../calor.js';
import { FONTES_GERACAO, largo } from '../partes.js';
import { fatos, notas } from '../clima/comum.js';

const REF = 'programa.diario', CARGA = 'carga.programada', FONTE = 'ONS, programação diária', MEIAS = Array.from({ length: 48 }, (_, i) => i / 2), SEMANA = ['dom', 'seg', 'ter', 'qua', 'qui', 'sex', 'sáb'];
const faixaDaHora = (v) => { const f = (x) => `${Math.floor(x)}h${x % 1 ? '30' : ''}`; return `das ${f(v)} às ${f(v + 0.5)}`; };
const diaDa = (d) => `${SEMANA[new Date(ms(d)).getUTCDay()]}, ${dia(d)}`;

const curva = (r, dim) => largo(grafico({
  titulo: `Geração programada para ${data(r.dia)}, ${NOMES[dim]}`, sub: `MWmed a cada meia hora, por fonte.${r.curva_semana ? ` A linha é o total programado para ${data(r.semana)}, uma semana antes.` : ''}`, ref: REF, fonte: FONTE, unidade: 'MWmed', altura: 300, x: MEIAS, tipoX: 'hora', formatoX: faixaDaHora, empilhar: true,
  series: [...FONTES_GERACAO.map(([k, nome, cor]) => ({ nome, v: r.curva[dim][k], cor, tipo: 'coluna' })), ...(r.curva_semana ? [{ nome: 'Uma semana antes', v: r.curva_semana[dim], cor: 'var(--tinta)' }] : [])],
  extra: (i) => [[num(FONTES_GERACAO.reduce((a, [k]) => a + (r.curva[dim][k][i] || 0), 0)), 'total']],
}));

function porFonte(r, dim) {
  const total = (q) => FONTES_GERACAO.reduce((a, [k]) => a + (r.media[q][dim][k] || 0), 0), valor = (k, q) => (k ? r.media[q][dim][k] : total(q));
  const contra = (id, q) => (r.media[q] ? [{ id, nome: `contra ${dia(r[q])}`, tipo: 'numero', sinal: true, valor: (l) => valor(l.k, 'dia') - valor(l.k, q) }] : []); // o ONS pode pular o arquivo de um dia
  return tabela({
    linhas: [...FONTES_GERACAO.map(([k, nome]) => ({ k, nome })), { k: null, nome: 'Total' }], semOrdem: true, nome: `Programa por fonte ${CURTOS[dim]} ${r.dia}`, ref: REF, nota: `Fonte: ${FONTE}.`,
    colunas: [{ id: 'nome', nome: `Média do dia, ${CURTOS[dim]}`, tipo: 'texto' }, { id: 'dia', nome: `${dia(r.dia)}, MWmed`, tipo: 'numero', valor: (l) => valor(l.k, 'dia') }, { id: 'parte', nome: '% do total', tipo: 'numero', valor: (l) => (100 * valor(l.k, 'dia')) / total('dia') },
      ...contra('v', 'vespera'), ...contra('s', 'semana')],
  });
}

function porMotivo(r, dim) {
  const v = r.motivos.valores[dim], total = Object.values(v).reduce((a, b) => a + b, 0);
  return tabela({
    linhas: Object.entries(r.motivos.nomes).map(([k, nome]) => ({ nome, v: v[k], parte: total ? (100 * v[k]) / total : 0 })).filter((l) => l.v >= 0.5).sort((a, b) => b.v - a.v), semOrdem: true, nome: `Térmicas por motivo ${CURTOS[dim]} ${r.dia}`, ref: REF, nota: `Fonte: ${FONTE}.`, vazio: 'Nenhuma térmica programada.',
    colunas: [{ id: 'nome', nome: `Por que a térmica roda, ${CURTOS[dim]}`, tipo: 'texto' }, { id: 'v', nome: `${dia(r.dia)}, MWmed`, tipo: 'numero' }, { id: 'parte', nome: '% da térmica', tipo: 'numero' }],
  });
}

/** Quanto a carga se afastou da programada, em cada dia e subsistema. */
const desvio = (r) => largo(calor({
  titulo: 'Carga medida contra a programada, dia a dia', sub: `% da carga programada, até ${data(r.carga.dias.at(-1))}. Vermelho: consumo acima do que o ONS programou, e mais geração do que o previsto para atender.`, ref: CARGA, fonte: 'ONS, API de carga; cálculo da central', unidade: '%', casas: 1,
  escala: divergente(-8, 0, 8), nomeMeio: 'igual à programada', nomeLinhas: 'Subsistema', linhas: ['SIN', ...SUBS].map((d) => ({ nome: CURTOS[d] })),
  colunas: r.carga.dias.map((d) => ({ nome: dia(d).slice(0, 2), completo: `${diaDa(d)}/${d.slice(0, 4)}`, leve: [0, 6].includes(new Date(ms(d)).getUTCDay()) })),
  faixas: [...new Set(r.carga.dias.map((d) => d.slice(0, 7)))].map((m) => ({ nome: MESES_LONGOS[+m.slice(5) - 1], n: r.carga.dias.filter((d) => d.startsWith(m)).length })),
  celula: (i, j) => { const d = ['SIN', ...SUBS][i], v = r.carga.desvio[d][j]; return v == null ? null : { valor: v, texto: sinal(v, 1), titulo: `${CURTOS[d]}, ${diaDa(r.carga.dias[j])}`, dica: [[`${sinal(v, 1)}%`, 'contra a carga programada']] }; },
}));

function cargaDoDia(r, dim) {
  const c = r.carga.curva[dim], x = c.programada.map((_, i) => ms(r.carga.inicio) + i * 18e5);
  return largo(grafico({
    titulo: `Carga programada e medida, ${NOMES[dim]}`, sub: `MW a cada meia hora, desde ${dia(r.carga.inicio)}. Medida até ${dia(r.carga.ate)} às ${r.carga.ate.slice(11, 13)}h${r.carga.ate.slice(14, 16)}.`, ref: CARGA, fonte: 'ONS, API de carga', unidade: 'MW', x, formatoX: (t) => `${dia(t)}, ${new Date(t).toISOString().slice(11, 16)}`,
    series: [{ nome: 'Programada', v: c.programada, cor: 'var(--contexto)' }, { nome: 'Medida', v: c.verificada, cor: 'var(--tinta)', largura: 2.5 }],
    extra: (i) => (c.verificada[i] == null || !c.programada[i] ? [] : [[`${sinal(((c.verificada[i] / c.programada[i]) - 1) * 100, 1)}%`, 'diferença']]),
  }));
}

const cortes = (r) => grafico({
  titulo: 'Corte já programado na véspera', sub: 'MWmed que o programa tira de eólicas e solares por falta de carga ou de rede', ref: REF, fonte: FONTE, unidade: 'MWmed', x: r.cortes.map((c) => ms(c.dia)), empilhar: true,
  series: [{ nome: 'Eólica', v: r.cortes.map((c) => c.eolica), cor: 'var(--eolica)', tipo: 'coluna' }, { nome: 'Solar', v: r.cortes.map((c) => c.solar), cor: 'var(--solar)', tipo: 'coluna' }], extra: (i) => [[`${num(r.cortes[i].pct, 1)}%`, 'do que podiam gerar']],
});

const corteDoDia = (r) => grafico({
  titulo: `Corte programado para ${data(r.dia)}, hora a hora`, sub: 'MWmed a cada meia hora', ref: REF, fonte: FONTE, unidade: 'MWmed', x: MEIAS, tipoX: 'hora', formatoX: faixaDaHora, empilhar: true, zero: true,
  series: [{ nome: 'Eólica', v: r.corte_do_dia.eolica, cor: 'var(--eolica)', tipo: 'coluna' }, { nome: 'Solar', v: r.corte_do_dia.solar, cor: 'var(--solar)', tipo: 'coluna' }],
});

const medido = (r) => pequenos({
  titulo: 'Programado e medido por fonte, no SIN', sub: 'MWmed por dia, últimos 30 dias. Cada painel tem a sua escala.', ref: [REF, 'balanco.diario'], fonte: `${FONTE} e balanço de energia`, mesmaEscala: false,
  itens: FONTES_GERACAO.map(([k, nome, cor]) => ({ titulo: nome, x: r.medido.dias.map(ms), unidade: 'MWmed', series: [{ nome: 'Medido', v: r.medido.medido[k], cor }, { nome: 'Programado', v: r.medido.programado[k], cor: 'var(--contexto)' }] })),
  nota: `Linha colorida: medido. Linha cinza: programado. Em ${r.medido.n} dias com as duas medidas, a diferença média foi de ${FONTES_GERACAO.map(([k, nome]) => `${num((100 * r.medido.erro[k]) / r.medido.media[k], 1)}% na ${nome.toLowerCase()}`).join(', ').replace(/, ([^,]*)$/, ' e $1')}.`,
});

const termicas = (r) => tabela({
  linhas: r.termicas.map((t) => ({ ...t, muda: t.semana == null ? null : t.dia - t.semana, motivoNome: t.motivo ? r.motivos.nomes[t.motivo] : null })), ordem: { id: 'dia', desc: true }, altura: '460px', nome: `Térmicas programadas ${r.dia}`, ref: REF, nota: `Fonte: ${FONTE}. O motivo é o que responde pela maior parte do dia.`,
  colunas: [{ id: 'usina', nome: 'Térmica', tipo: 'texto' }, { id: 'dim', nome: 'Subsistema', tipo: 'texto', valor: (l) => CURTOS[l.dim] }, { id: 'motivoNome', nome: 'Principal motivo', tipo: 'texto' }, { id: 'dia', nome: `${dia(r.dia)}, MWmed`, tipo: 'numero' }, { id: 'vespera', nome: dia(r.vespera), tipo: 'numero' }, { id: 'semana', nome: dia(r.semana), tipo: 'numero' }, { id: 'muda', nome: 'contra uma semana antes', tipo: 'numero', sinal: true }],
});

export default async function programa(params) {
  const r = await dados('programa');
  let dim = NOMES[params.sub] ? params.sub : 'SIN';
  const alvo = h('div', { class: 'grade' }), carga = h('div', { class: 'grade' });
  const desenhar = () => Promise.all([trocar(alvo, async () => [curva(r, dim), porFonte(r, dim), porMotivo(r, dim)]), trocar(carga, async () => (r.carga ? [cargaDoDia(r, dim), desvio(r)] : []))]);
  await desenhar();
  return [
    cabeca('Programa do dia', 'O que o ONS programou na véspera para cada meia hora, por que as térmicas entram e o quanto o consumo se afastou do previsto.', [REF, r.carga && CARGA]),
    fatos(r.fatos),
    h('div', { class: 'filtros', style: { 'margin-top': '0' } }, segmentos({ rotulo: 'Subsistema', valor: dim, opcoes: ['SIN', ...SUBS].map((q) => [q, CURTOS[q]]), aoMudar: (v) => { dim = v; gravar({ sub: v }); desenhar(); } })),
    alvo,
    r.carga ? secao('O consumo seguiu o programa?', 'O PLD do dia sai do programa. Carga acima dele não muda esse preço: é atendida em tempo real, e aparece no programa dos dias seguintes.', carga) : null,
    r.cortes.length ? secao('Corte de eólica e solar já no programa', ['O que o ONS decide cortar ainda na véspera. O corte total, com o de tempo real, está em ', h('a', { href: '#sobra' }, 'Sobra de energia'), '.'], h('div', { class: 'grade' }, cortes(r), r.corte_do_dia.eolica ? corteDoDia(r) : null)) : null,
    r.medido.dias ? secao('O programa costuma acertar?', null, medido(r)) : null,
    secao('Térmica a térmica', null, termicas(r)),
    secao('Como ler', null, notas([
      'O programa diário é o que o ONS fecha na véspera com o DESSEM. É dele que sai o PLD horário do dia.',
      'Inflexibilidade é a geração que roda de qualquer jeito, por contrato ou por limite da máquina. Ela ocupa espaço na carga e ajuda a levar o preço ao piso.',
      'Biomassa e térmicas pequenas aparecem à parte porque o ONS não as despacha; o arquivo não traz motivo para elas.',
      'A carga medida dos últimos dias é provisória e fica um pouco acima da série oficial. A comparação com a programada usa a mesma fonte dos dois lados.',
      h('span', {}, 'Os dias depois do programa, estimados pela central, estão em ', h('a', { href: '#carga-liquida' }, 'Carga líquida'), ', e o preço deles, em ', h('a', { href: '#pld-estimado' }, 'PLD estimado'), '.'),
    ])),
  ];
}

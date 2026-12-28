// Carga e geração: ano contra ano, pilha por fonte, dia médio e intercâmbio.
import { h, dados, serie, num, data, dia, mes, ms, MESES_LONGOS, NOMES, SUBS, segmentos, cabeca, trocar, gravar, secao } from '../nucleo.js';
import { porAnoGrafico, geracao, largo, FONTES_GERACAO } from '../partes.js';
import { grafico, pequenos, porMes } from '../graficos.js';
import { fatos, opcional } from '../clima/comum.js';

// Só há comparação direta entre anos medidos do mesmo jeito (ver a nota da série).
const MARCAS = [{ x: ms('2021-03-01'), nome: '+ não despachadas', lado: 'esq' }, { x: ms('2023-04-29'), nome: '+ MMGD', lado: 'dir' }];

async function mensal(dim, nome, nota) {
  const d = await serie('carga.diaria', dim), m = [...porMes(d.datas, d.campos.mwmed)];
  return grafico({ titulo: `Carga de longo prazo, ${nome}`, ref: 'carga.diaria', sub: 'MWmed, média por mês. As linhas marcam mudanças de medição.', unidade: 'MWmed', fonte: 'ONS, carga de energia', nomeX: 'Mês',
    x: m.map(([k]) => ms(`${k}-01`)), series: [{ nome: 'Carga', v: m.map(([, v]) => v), cor: 'var(--tinta)' }], marcas: MARCAS, zero: true, nota });
}

async function diaMedio(dim, nome) {
  const p = await dados(`perfil/${dim.toLowerCase()}`), a = p.atual, b = p.ano_anterior;
  const alinhar = (o, k) => a.horas.map((q) => o[k][o.horas.indexOf(q)] ?? null);
  return pequenos({
    titulo: `Dia médio, hora a hora, ${nome}`, ref: 'balanco.horario', sub: `MWmed. Linha forte: média de ${dia(a.de)} a ${data(a.ate)}.${b ? ` Linha cinza: ${dia(b.de)} a ${data(b.ate)}, os mesmos dias da semana.` : ''} Cada painel tem a sua escala.`, fonte: 'ONS, balanço de energia', mesmaEscala: false,
    itens: [['carga', 'Carga', 'var(--tinta)'], ...FONTES_GERACAO].map(([k, n, cor]) => ({ titulo: n, tipoX: 'hora', x: a.horas, unidade: 'MWmed', zero: true,
      series: [{ nome: 'Agora', v: a[k], cor }, ...(b ? [{ nome: 'Um ano antes', v: alinhar(b, k), cor: 'var(--contexto)' }] : [])] })),
  });
}

async function intercambio() {
  const pares = [['N-NE', 'Norte para Nordeste'], ['N-SE', 'Norte para Sudeste'], ['NE-SE', 'Nordeste para Sudeste'], ['SE-S', 'Sudeste para Sul']];
  const ds = await Promise.all(pares.map(([p]) => serie('intercambio.diario', p, '90d')));
  return pequenos({ titulo: 'Intercâmbio entre subsistemas', ref: 'intercambio.diario', sub: 'MWmed por dia, últimos 90 dias. Abaixo de zero, o fluxo é no sentido contrário.', fonte: 'ONS, intercâmbio nacional',
    itens: pares.map(([, n], k) => ({ titulo: n, x: ds[k].datas.map(ms), unidade: 'MWmed', zero: true, series: [{ nome: 'Verificado', v: ds[k].campos.verificado, cor: 'var(--tinta)' }, { nome: 'Programado', v: ds[k].campos.programado, cor: 'var(--contexto)' }] })),
    series: [{ nome: 'Verificado', cor: 'var(--tinta)' }, { nome: 'Programado', cor: 'var(--contexto)' }] });
}

/** Carga menos eólica e solar: o que hidrelétricas e térmicas precisam atender, e o que dá forma ao preço do dia. */
async function liquida(dim, nome) {
  const l = await opcional(`carga-liquida/${dim.toLowerCase()}`);
  if (!l) return [];
  const anos = Object.keys(l.perfis), atual = anos.at(-1), antes = anos.at(-2), comum = { ref: 'balanco.horario', fonte: 'ONS, balanço de energia; cálculo da central' };
  return secao('Carga líquida', 'A carga menos eólica e solar: o que hidrelétricas, térmicas e intercâmbio precisam atender. É ela que faz a forma do preço no dia.', fatos(l.fatos), h('div', { class: 'grade' },
    grafico({ ...comum, titulo: `Dia médio de ${MESES_LONGOS[+l.ate.slice(5, 7) - 1]}, ano a ano, ${nome}`, sub: `MWmed em cada hora. ${atual} vai até ${data(l.ate)}.`, unidade: 'MWmed', x: l.perfis[atual].map((_, i) => i), tipoX: 'hora', formatoX: (k) => `das ${k}h às ${k + 1}h`,
      series: [{ nome: atual, v: l.perfis[atual], cor: 'var(--tinta)', largura: 2.5 }, ...(antes ? [{ nome: antes, v: l.perfis[antes], cor: 'var(--contexto)' }] : [])], fundo: anos.slice(0, -2).map((a) => ({ nome: a, v: l.perfis[a] })), nomeFundo: anos.length > 3 ? `${anos[0]} a ${anos.at(-3)}` : anos[0] }),
    grafico({ ...comum, titulo: `Maior subida em três horas, ${nome}`, sub: 'MW, por mês: a rampa do fim da tarde, quando o sol se põe e o consumo cresce', unidade: 'MW', x: l.meses.map((m) => ms(`${m}-01`)), nomeX: 'Mês', formatoX: mes, zero: true,
      series: [{ nome: 'Média dos dias', v: l.rampa, cor: 'var(--tinta)', largura: 2.5 }, { nome: 'Pior dia do mês', v: l.rampa_maxima, cor: 'var(--contexto)' }], extra: (i) => [[`${num(l.minimo[i])} a ${num(l.maximo[i])}`, 'do mínimo ao máximo do dia médio']] })));
}

export default async function carga(params) {
  const lista = await dados('series'), nota = lista.find((x) => x.id === 'carga.diaria').nota;
  let dim = NOMES[params.sub] ? params.sub : 'SIN', dias = [30, 90, 364].includes(+params.dias) ? +params.dias : 90;
  const graficos = h('div', { class: 'grade' }), alvoLiquida = h('div');
  const desenhar = () => Promise.all([trocar(alvoLiquida, () => liquida(dim, NOMES[dim])), trocar(graficos, async () => {
    const nome = NOMES[dim];
    const [d, g, m, p] = await Promise.all([serie('carga.diaria', dim), geracao(dim, nome, dias), mensal(dim, nome, nota), diaMedio(dim, nome)]);
    g.classList.add('largo');
    return [porAnoGrafico({ d, campo: 'mwmed', titulo: (a) => `Carga de ${a} contra os anos comparáveis, ${nome}`, sub: 'MWmed, média móvel de sete dias. Só anos com a mesma medição.', unidade: 'MWmed', casas: 0, cor: 'var(--tinta)', fonte: 'ONS, carga de energia', desde: 2024, suavizar: 7, zero: false }), m, g, p];
  })]);
  const [troca] = await Promise.all([intercambio(), desenhar()]);
  return [
    cabeca('Carga e geração', 'Quanto o país consome, de onde vem a energia e o que passa de um subsistema para outro.', ['carga.diaria', 'balanco.horario', 'intercambio.diario']),
    h('div', { class: 'filtros', style: { 'margin-top': '0' } },
      segmentos({ rotulo: 'Subsistema', valor: dim, opcoes: ['SIN', ...SUBS].map((q) => [q, q === 'SE' ? 'SE/CO' : q]), aoMudar: (v) => { dim = v; gravar({ sub: dim, dias }); desenhar(); } }),
      segmentos({ rotulo: 'Período da geração por fonte', valor: dias, opcoes: [[30, '30 dias'], [90, '90 dias'], [364, '12 meses']], aoMudar: (v) => { dias = v; gravar({ sub: dim, dias }); desenhar(); } })),
    graficos, h('div', { style: { 'margin-top': '16px' } }, troca), alvoLiquida,
    h('p', { class: 'fino', style: { 'margin-top': '24px' } }, 'A carga dos próximos dias está em ', h('a', { href: '#carga-prevista' }, 'Carga em 15 dias'), '; a que o ONS programou, em ', h('a', { href: '#programa' }, 'Programa do dia'), '; e a temperatura que mexe com ela, em ', h('a', { href: '#temperatura' }, 'Temperatura'), '.'),
  ];
}

// Forma do preço: em que horas o PLD sobe, quanto cada fonte recebe e o que leva o preço ao piso.
import { h, dados, num, sinal, mes, ms, data, NOMES, CURTOS, SUBS, segmentos, cabeca, secao, tabela, trocar, gravar } from '../nucleo.js';
import { grafico, pequenos } from '../graficos.js';
import { calor, sequencial } from '../calor.js';
import { FONTES_GERACAO, largo } from '../partes.js';
import { fatos, notas, mesAno } from '../clima/comum.js';

const PRECO = 'pld.horario', REF = [PRECO, 'balanco.horario'], CCEE = 'CCEE, PLD horário', FONTE = 'CCEE, PLD horário; ONS, balanço de energia; cálculo da central';
const t = (m) => ms(`${m}-01`);

function mapa(r, dim) {
  const { meses, valores } = r.mapa, v = valores[dim], todos = SUBS.flatMap((s) => valores[s].flat()).filter((x) => x != null).sort((a, b) => a - b); // mesma régua nos quatro submercados
  const recentes = meses.map((_, i) => meses.length - 1 - i), anos = [...new Set(meses.map((m) => m.slice(0, 4)))];
  return largo(calor({
    titulo: `PLD médio de cada hora do dia, ${NOMES[dim]}`, sub: `R$/MWh, últimos 24 meses, do mais recente ao mais antigo. ${mesAno(`${meses.at(-1)}-01`)} vai até ${data(r.ate)}.`, ref: PRECO, fonte: CCEE, unidade: 'R$/MWh', casas: 0,
    escala: sequencial(Math.floor(todos[0] / 10) * 10, Math.ceil(todos[Math.floor(todos.length * 0.98)] / 50) * 50), nomeLinhas: 'Mês', linhas: recentes.map((i) => ({ nome: mesAno(`${meses[i]}-01`) })),
    colunas: Array.from({ length: 24 }, (_, k) => ({ nome: `${k}h`, completo: `das ${k}h às ${k + 1}h` })), faixas: [[6, 'Madrugada'], [6, 'Manhã'], [6, 'Tarde'], [6, 'Noite']].map(([n, nome]) => ({ nome, n })),
    celula: (i, j) => {
      const linha = v[recentes[i]], x = linha[j];
      if (x == null) return null;
      const media = linha.reduce((a, b) => a + b, 0) / 24;
      return { valor: x, texto: num(x), titulo: `${mesAno(`${meses[recentes[i]]}-01`)}, das ${j}h às ${j + 1}h`, dica: [[`R$ ${num(x)}/MWh`, 'média da hora'], [`R$ ${num(media)}/MWh`, 'média do mês'], [`${sinal((x / media - 1) * 100)}%`, 'contra a média do mês']] };
    },
  }));
}

const caras = (r, dim) => grafico({
  titulo: `Horas caras e horas baratas, ${NOMES[dim]}`, sub: 'R$/MWh: média das 4 horas mais caras e das 4 mais baratas de cada dia', ref: PRECO, fonte: CCEE, unidade: 'R$/MWh', x: r.meses.map(t), nomeX: 'Mês', formatoX: mes, zero: true,
  series: [{ nome: '4 horas mais caras', v: r.dia[dim].caro, cor: 'var(--tinta)' }, { nome: '4 horas mais baratas', v: r.dia[dim].barato, cor: 'var(--contexto)' }],
  extra: (i) => (r.dia[dim].caro[i] == null ? [] : [[num(r.dia[dim].caro[i] - r.dia[dim].barato[i]), 'diferença']]),
});

const noPiso = (r, dim) => grafico({
  titulo: `Horas com PLD no piso, ${NOMES[dim]}`, sub: '% das horas de cada mês, com o piso de cada ano', ref: [PRECO, 'limites'], fonte: `${CCEE}; limites da ANEEL`, unidade: '%', x: r.meses.map(t), nomeX: 'Mês', formatoX: mes, limites: [0, 100],
  series: [{ nome: 'Horas no piso', v: r.dia[dim].no_piso, cor: 'var(--destaque)', tipo: 'coluna' }],
});

function recebe(r, dim) {
  const c = r.captura[dim].mes, n = 36, x = r.meses.slice(-n).map(t), fontes = FONTES_GERACAO.filter(([k]) => c[k]?.some((v) => v != null));
  return largo(pequenos({
    titulo: `Preço que cada fonte recebe, ${NOMES[dim]}`, sub: '% do PLD médio do mês, últimos 36 meses. Acima de 100%, a fonte gera mais nas horas caras; abaixo, nas baratas.', ref: REF, fonte: FONTE,
    itens: fontes.map(([k, nome, cor]) => ({ titulo: nome, x, nomeX: 'Mês', formatoX: mes, unidade: '%', refs: [{ nome: 'Média', valor: 100 }], series: [{ nome, v: c[k].slice(-n), cor }], extra: (i) => [[`R$ ${num(c.simples.slice(-n)[i])}/MWh`, 'PLD médio do mês']] })),
  }));
}

function porAno(r, dim) {
  const a = r.captura[dim].ano, col = (id, nome) => ({ id, nome, tipo: 'numero', valor: (l) => l[id], ver: (l) => (l[id] == null ? '–' : `${num(l[id])}%`) });
  return tabela({
    linhas: r.anos.map((ano, i) => ({ ano, ...Object.fromEntries(Object.entries(a).map(([k, v]) => [k, v[i]])) })).reverse(), semOrdem: true, nome: `Preço recebido por fonte ${CURTOS[dim]}`, ref: REF, nota: `Em % do PLD médio do ano. Fonte: ${FONTE}.`,
    colunas: [{ id: 'ano', nome: 'Ano', tipo: 'texto', ver: (l) => (l.ano === r.anos.at(-1) ? `${l.ano}, até ${data(r.ate).slice(0, 5)}` : l.ano) }, { id: 'simples', nome: 'PLD médio, R$/MWh', tipo: 'numero' }, col('solar', 'Solar'), col('eolica', 'Eólica'), col('hidraulica', 'Hidráulica'), col('termica', 'Térmica'), col('carga', 'Carga')],
  });
}

const piso = (r) => grafico({
  titulo: 'Eólica e solar altas, preço no piso', sub: '% das horas com o PLD de SE/CO no piso, conforme a parte da carga do SIN atendida por eólica e solar. Últimos 12 meses.', ref: [...REF, 'limites'], fonte: FONTE, unidade: '%', limites: [0, 100],
  x: r.participacao.map((_, i) => i), tipoX: 'cat', rotulos: r.participacao.map((p) => p.faixa.replace(' ou mais', ' ou +').replace('Menos de', '<').replace(' a ', '–').replace(/%(?=–)/, '')), formatoX: (i) => `${r.participacao[i].faixa} da carga`, nomeX: 'Parte da carga atendida por eólica e solar',
  series: [{ nome: 'Horas no piso', v: r.participacao.map((p) => p.no_piso), cor: 'var(--destaque)', tipo: 'coluna' }],
  extra: (i) => { const p = r.participacao[i]; return [[`R$ ${num(p.mediana)}`, 'PLD do meio (mediana)'], [`R$ ${num(p.p90)}`, 'uma em cada dez horas passa disso'], [num(p.horas), 'horas nessa faixa']]; },
});

const separados = (r) => pequenos({
  titulo: 'Quanto cada submercado se afasta do SE/CO', sub: 'R$/MWh, PLD médio do mês menos o do Sudeste/Centro-Oeste, na mesma escala', ref: PRECO, fonte: CCEE,
  itens: ['S', 'NE', 'N'].map((s) => ({ titulo: NOMES[s], x: r.meses.map(t), nomeX: 'Mês', formatoX: mes, unidade: 'R$/MWh', zero: true, series: [{ nome: 'Diferença', v: r.submercados[s].dif, cor: 'var(--tinta)', tipo: 'coluna' }], extra: (i) => [[`${num(r.submercados[s].horas[i])}%`, 'das horas com preço diferente']] })),
});

export default async function forma(params) {
  const r = await dados('forma');
  let dim = SUBS.includes(params.sub) ? params.sub : 'SE';
  const alvo = h('div', { class: 'grade' }), anos = h('div');
  const desenhar = () => Promise.all([trocar(alvo, async () => [mapa(r, dim), caras(r, dim), noPiso(r, dim), recebe(r, dim)]), trocar(anos, async () => porAno(r, dim))]);
  await desenhar();
  return [
    cabeca('Forma do preço', 'Em que horas o PLD sobe, quanto cada fonte recebe pelo que gera e o que leva o preço ao piso.', [...REF, 'limites']),
    fatos(r.fatos),
    h('div', { class: 'filtros', style: { 'margin-top': '0' } }, segmentos({ rotulo: 'Submercado', valor: dim, opcoes: SUBS.map((q) => [q, CURTOS[q]]), aoMudar: (v) => { dim = v; gravar({ sub: v }); desenhar(); } })),
    alvo,
    h('div', { style: { 'margin-top': '36px' } }, anos),
    secao('Por que o preço cai ao piso e por que os submercados se separam', null, h('div', { class: 'pilha' }, piso(r), separados(r))),
    secao('Como ler', null, notas([
      'O preço recebido por fonte pondera o PLD de cada hora pela geração da fonte no submercado. Serve para comparar perfis de entrega; não é a receita de uma usina, que depende do contrato e da curva dela.',
      'Desde 29/04/2023 o ONS soma a geração distribuída à solar e à carga. A solar passa a ter mais telhado e menos usina, e o perfil dela fica um pouco mais concentrado no meio do dia.',
      'Piso e teto são os de cada ano. A solar e a eólica entram pelo que geraram, já sem o que o ONS cortou.',
      h('span', {}, 'A causa física está em ', h('a', { href: '#carga-liquida' }, 'Carga líquida'), ' e no que o sistema deixa de gerar, em ', h('a', { href: '#sobra' }, 'Sobra de energia'), '. O preço de cada hora dos próximos dias está em ', h('a', { href: '#pld-estimado' }, 'PLD estimado'), '.'),
    ])),
  ];
}

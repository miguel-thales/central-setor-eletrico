// Projeção do PMO: o preço que a simulação do NEWAVE espera para cada mês, como ele mudou de uma edição para outra e o quanto costuma acertar.
import { h, dados, num, sinal, mes, ms, NOMES, CURTOS, SUBS, segmentos, cabeca, secao, tabela, trocar, gravar } from '../nucleo.js';
import { grafico, pequenos } from '../graficos.js';
import { calor, sequencial } from '../calor.js';
import { largo } from '../partes.js';
import { fatos, notas, mesAno } from '../clima/comum.js';

const REF = 'ons.pmo', REFS = ['ons.pmo', 'limites'], FONTE = 'ONS, simulação do PMO (NEWAVE); limites da ANEEL; cálculo da central';
const edicao = (e) => mesAno(`${e}-01`), limitar = (v, [piso, teto]) => (v == null ? null : Math.min(teto, Math.max(piso, v)));

function leque(r, dim) {
  const q = r.quadro[dim], lim = r.meses.map((m) => r.limites[m.slice(0, 4)]), pld = (k) => q[k].map((v, i) => limitar(v, lim[i]));
  return largo(grafico({
    titulo: `PLD simulado mês a mês, ${NOMES[dim]}`, ref: REFS, fonte: FONTE, unidade: 'R$/MWh', altura: 300, x: r.meses.map((m) => ms(`${m}-01`)), nomeX: 'Mês', formatoX: mes,
    sub: `R$/MWh, edição de ${edicao(r.edicao)}. Cada cenário entra com o piso e o teto do ano aplicados à média do mês.`,
    faixa: [{ nome: 'Oito em cada dez cenários', min: pld('p10'), max: pld('p90'), cor: 'var(--agua)' }, { nome: 'Metade dos cenários', min: pld('p25'), max: pld('p75'), cor: 'var(--agua)' }],
    series: [{ nome: 'PLD esperado', v: q.pld, cor: 'var(--tinta)', largura: 2.5 }, ...(r.anterior ? [{ nome: `PLD esperado na edição de ${edicao(r.anterior)}`, v: q.anterior, cor: 'var(--contexto)' }] : []), { nome: 'Piso', v: lim.map((l) => l[0]), cor: 'var(--tinta2)', traco: true, largura: 1.5, degrau: true }],
    extra: (i) => [[`${num(pld('p25')[i])} a ${num(pld('p75')[i])}`, 'metade dos cenários'], [`${num(pld('p10')[i])} a ${num(pld('p90')[i])}`, 'oito em cada dez'], [`${num(q.no_piso[i])}%`, 'dos cenários no piso']],
    nota: r.repetidos.length ? `A ANEEL ainda não fixou os limites de ${r.repetidos[0]}${r.repetidos.length > 1 ? ` a ${r.repetidos.at(-1)}` : ''}: valem os do último ano fixado.` : null,
  }));
}

/** Cada linha é uma edição; lida de cima para baixo, uma coluna conta como a projeção daquele mês andou até o preço que ocorreu. */
function edicoes(r, dim) {
  const m = r.matriz, v = m.valores[dim], real = m.realizado?.[dim] || m.meses.map(() => null), temReal = real.some((x) => x != null), corrente = m.meses.indexOf(m.corrente);
  const todos = [...v.flat(), ...real].filter((x) => x != null).sort((a, b) => a - b), teto = Math.ceil(todos[Math.floor(todos.length * 0.97)] / 50) * 50, piso = Math.floor(todos[0] / 10) * 10;
  const anos = [...new Set(m.meses.map((x) => x.slice(0, 4)))];
  return largo(calor({
    titulo: `Como a projeção de cada mês mudou, ${NOMES[dim]}`, sub: `PLD esperado, em R$/MWh. Linhas: edição do PMO. Colunas: mês do preço.${temReal ? ' A última linha é o PLD que ocorreu.' : ''}`, ref: temReal ? [...REFS, 'pld.diario'] : REFS, fonte: temReal ? `${FONTE}; PLD da CCEE` : FONTE,
    unidade: 'R$/MWh', casas: 0, escala: sequencial(piso, teto), nomeLinhas: 'Edição', linhas: [...r.edicoes.map((e) => ({ nome: edicao(e) })), ...(temReal ? [{ nome: 'PLD médio', secao: 'O que ocorreu' }] : [])],
    colunas: m.meses.map((x) => ({ nome: mesAno(`${x}-01`).slice(0, 3), completo: mesAno(`${x}-01`) })), faixas: anos.map((a) => ({ nome: a, n: m.meses.filter((x) => x.startsWith(a)).length })),
    celula: (i, j) => {
      const ultima = i === r.edicoes.length, x = ultima ? real[j] : v[i][j];
      if (x == null) return null;
      const outro = ultima ? null : real[j];
      return { valor: x, texto: num(x), titulo: ultima ? `PLD ocorrido em ${mesAno(`${m.meses[j]}-01`)}` : `${mesAno(`${m.meses[j]}-01`)}, na edição de ${edicao(r.edicoes[i])}`,
        dica: [[`R$ ${num(x)}/MWh`, ultima ? (j === corrente ? 'média até agora' : 'média do mês') : 'PLD esperado'], ...(outro != null ? [[`R$ ${num(outro)}/MWh`, j === corrente ? 'média até agora' : 'ocorreu']] : [])] };
    },
  }));
}

function porAno(r, dim) {
  const q = r.anos[dim], anos = Object.keys(q[0]).filter((k) => k !== 'edicao' && k !== String(r.resto));
  return pequenos({
    titulo: `PLD esperado de cada ano, edição a edição, ${NOMES[dim]}`, sub: 'R$/MWh, média do ano. Um painel por ano do preço, na mesma escala; o eixo de baixo é a edição do PMO.', ref: REFS, fonte: FONTE,
    itens: anos.map((a) => ({ titulo: a, x: q.map((e) => ms(`${e.edicao}-01`)), nomeX: 'Edição', formatoX: (t) => `Edição de ${mes(t)}`, unidade: 'R$/MWh', zero: true, series: [{ nome: `PLD esperado de ${a}`, v: q.map((e) => e[a]), cor: 'var(--tinta)', rotulo: num(q.at(-1)[a]) }] })),
  });
}

function premissas(r) {
  const outras = Object.keys(r.premissas[0].valores).filter((e) => e !== r.edicao), pct = (p) => p.unidade === '%';
  const com = (p, v) => `${num(v, p.casas)}${pct(p) ? '%' : ` ${p.unidade}`}`;
  const muda = (p, e) => { const a = p.valores[e], b = p.valores[r.edicao]; return a == null || b == null ? null : pct(p) ? b - a : (b / a - 1) * 100; };
  return tabela({
    linhas: r.premissas, semOrdem: true, nome: `Premissas do PMO para ${r.seguinte}`, ref: REF, nota: 'Fonte: ONS, simulação do PMO; médias dos cenários.',
    colunas: [{ id: 'nome', nome: `Premissa para ${r.seguinte}`, tipo: 'texto' }, { id: 'agora', nome: edicao(r.edicao), tipo: 'numero', valor: (p) => p.valores[r.edicao], ver: (p) => com(p, p.valores[r.edicao]) },
      ...outras.flatMap((e) => [{ id: e, nome: edicao(e), tipo: 'numero', valor: (p) => p.valores[e], ver: (p) => com(p, p.valores[e]) },
        { id: `m${e}`, nome: `mudança desde ${edicao(e)}`, tipo: 'numero', valor: (p) => muda(p, e), ver: (p) => (muda(p, e) == null ? '–' : `${sinal(muda(p, e), 1)}${pct(p) ? ' p.p.' : '%'}`) }])],
  });
}

function armazenamento(r) {
  const e = r.ear, agora = e.observado.findLastIndex((v) => v != null);
  const emenda = (v) => v.map((x, i) => (i === agora ? e.observado[i] : x)); // a projeção parte do último valor observado
  return grafico({
    titulo: 'Reservatórios do SIN na simulação', sub: `% da EAR máxima no fim de cada mês, edição de ${edicao(r.edicao)}`, ref: [REF, 'ear.subsistema'], fonte: 'ONS, simulação do PMO e EAR diário', unidade: '% do máximo', casas: 1, altura: 280,
    x: e.meses.map((m) => ms(`${m}-01`)), nomeX: 'Mês', formatoX: mes, limites: [0, 100],
    faixa: { nome: 'Oito em cada dez cenários', min: emenda(e.p10), max: emenda(e.p90), cor: 'var(--agua)' },
    series: [{ nome: 'Observado', v: e.observado, cor: 'var(--tinta)', largura: 2.5 }, { nome: 'Média dos cenários', v: emenda(e.media), cor: 'var(--agua)' }, ...(e.anterior.some((v) => v != null) ? [{ nome: `Média na edição de ${edicao(r.anterior)}`, v: e.anterior, cor: 'var(--contexto)', traco: true }] : [])],
    extra: (i) => (e.p10[i] == null ? [] : [[`${num(e.p10[i], 1)}% a ${num(e.p90[i], 1)}%`, 'oito em cada dez cenários']]),
  });
}

const acerto = (r) => tabela({
  linhas: r.erro, semOrdem: true, nome: 'Acerto das projeções do PMO em SE/CO', ref: [REF, 'pld.diario'], nota: 'Fonte: ONS e CCEE; cálculo da central. Viés positivo: a simulação esperava mais do que ocorreu.',
  colunas: [{ id: 'nome', nome: 'Antecedência', tipo: 'texto' }, { id: 'erro', nome: 'Erro médio, R$/MWh', tipo: 'numero' }, { id: 'vies', nome: 'Viés, R$/MWh', tipo: 'numero', sinal: true }, { id: 'acima', nome: 'Preço acima da faixa, % dos casos', tipo: 'numero' }, { id: 'casos', nome: 'Meses comparados', tipo: 'numero' }],
});

function mensal(r, dim) {
  const q = r.quadro[dim], n = (id, nome, grupo, extra) => ({ id, nome, grupo, tipo: 'numero', ...extra });
  return tabela({
    linhas: r.meses.map((m, i) => ({ mes: m, muda: q.anterior[i] == null ? null : q.pld[i] - q.anterior[i], ...Object.fromEntries(Object.entries(q).map(([k, v]) => [k, v[i]])) })), semOrdem: true, altura: '420px', densa: true,
    nome: `Projeção do PMO mês a mês ${CURTOS[dim]}`, ref: REFS, nota: `Em R$/MWh. Fonte: ${FONTE}.`,
    colunas: [{ id: 'mes', nome: 'Mês', tipo: 'texto', ver: (l) => mesAno(`${l.mes}-01`) }, n('pld', edicao(r.edicao), 'PLD esperado'), ...(r.anterior ? [n('anterior', edicao(r.anterior), 'PLD esperado'), n('muda', 'mudança', 'PLD esperado', { sinal: true })] : []), n('no_piso', '% dos cenários no piso', 'PLD esperado'),
      n('cmo', 'média', 'CMO, sem piso nem teto'), ...['p10', 'p25', 'p50', 'p75', 'p90'].map((k) => n(k, `percentil ${k.slice(1)}`, 'CMO, sem piso nem teto'))],
  });
}

export default async function pmo(params) {
  const r = await dados('pmo');
  let dim = SUBS.includes(params.sub) ? params.sub : 'SE';
  const alvo = h('div', { class: 'grade' }), porMes = h('div');
  const desenhar = () => Promise.all([trocar(alvo, async () => [leque(r, dim), edicoes(r, dim), porAno(r, dim)]), trocar(porMes, async () => mensal(r, dim))]);
  await desenhar();
  return [
    cabeca('Projeção do PMO', 'O preço que a simulação oficial do NEWAVE espera para cada mês, o que mudou nas premissas e o quanto ela costuma errar.', [REF, 'limites', 'pld.diario']),
    fatos(r.fatos),
    h('div', { class: 'filtros', style: { 'margin-top': '0' } }, segmentos({ rotulo: 'Submercado', valor: dim, opcoes: SUBS.map((q) => [q, CURTOS[q]]), aoMudar: (v) => { dim = v; gravar({ sub: v }); desenhar(); } })),
    alvo,
    secao('O que mudou nas premissas', `Médias do SIN para ${r.seguinte}, o primeiro ano inteiro da simulação.`, premissas(r)),
    h('div', { class: 'grade', style: { 'margin-top': '16px' } }, largo(armazenamento(r))),
    r.erro.length ? secao('Quanto a simulação costuma errar', `Projeções das últimas edições contra o PLD médio que ocorreu em SE/CO. Preço acima da faixa: passou do que nove em cada dez cenários previam.`, acerto(r)) : null,
    secao('Mês a mês', null, porMes),
    secao('Como ler', null, notas([
      'É o que o modelo oficial enxerga com as premissas do mês: vazões, carga, expansão e custo das térmicas. Não é curva forward nem previsão da central.',
      'O CMO é saída do modelo e não tem piso nem teto. O PLD esperado é conta da central: a média dos cenários depois de limitar cada um ao piso e ao teto estrutural do ano.',
      'O modelo é mensal e não vê a forma do dia. Em um mês com a manhã no piso e a noite cara, o PLD que ocorre pode ficar acima do que a simulação espera.',
      `Limites usados: ${Object.entries(r.limites).filter(([a]) => !r.repetidos.includes(+a)).map(([a, [p, t]]) => `${a}, de R$ ${num(p, 2)} a R$ ${num(t, 2)}`).join('; ')}.`,
    ])),
  ];
}

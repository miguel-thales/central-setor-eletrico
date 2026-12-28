// Carga nos próximos 15 dias: o que a temperatura prevista, o calendário e o nível recente pedem de energia em cada subsistema.
import { h, dados, num, sinal, ms, data, dia, NOMES, CURTOS, SUBS, MESES_LONGOS, segmentos, cabeca, secao, tabela, trocar, gravar } from '../nucleo.js';
import { grafico } from '../graficos.js';
import { largo } from '../partes.js';
import { fatos, notas } from '../clima/comum.js';

const TODOS = ['SIN', ...SUBS], MODELOS = { gefs: 'GEFS', ecmwf: 'ECMWF' }, REF = ['temperatura.gefs', 'temperatura.ecmwf', 'carga.diaria', 'carga.programada'], FONTE = 'cálculo da central com carga do ONS e temperatura do GEFS (NOAA) e do ECMWF';
const SEMANA = ['dom', 'seg', 'ter', 'qua', 'qui', 'sex', 'sáb'], periodo = (s) => `${dia(s.inicio)} a ${dia(s.fim)}`;

function curva(r, dim) {
  const q = r.locais[dim], corte = r.dias.findIndex((_, i) => q.medido[i] == null), ponte = (v) => v.map((x, i) => (i === corte - 1 ? q.medido[i] : x)); // a previsão sai do último dia medido
  const modelos = Object.keys(MODELOS).filter((m) => q[m]), provisorio = r.medido_ate > r.oficial_ate;
  return largo(grafico({
    titulo: `Carga medida e prevista, ${NOMES[dim]}`, sub: `MWmed por dia. Medida até ${data(r.medido_ate)}; prevista com a rodada das 00Z de ${data(r.rodada)}.`, ref: REF, fonte: FONTE, unidade: 'MWmed', altura: 300, x: r.dias.map(ms), formatoX: (t) => `${SEMANA[new Date(t).getUTCDay()]}, ${data(t)}`,
    faixa: q.p10 && { nome: 'Oito em cada dez casos', min: ponte(q.p10), max: ponte(q.p90), cor: 'var(--destaque)' },
    series: [{ nome: 'Medida', v: q.medido, cor: 'var(--tinta)', largura: 2.5 }, { nome: 'Prevista', v: ponte(q.centro), cor: 'var(--destaque)', largura: 2.5 }, { nome: 'Com a temperatura da época', v: ponte(q.normal), cor: 'var(--tinta2)', traco: true, largura: 1.5 }, { nome: 'Um ano antes, mesmo dia da semana', v: q.ano, cor: 'var(--contexto)' }],
    marcas: [...r.semanas.map((w) => ({ x: ms(w.inicio) - 432e5, nome: `semana de ${dia(w.inicio)}`, lado: 'dir' })), ...r.semanas.slice(-1).map((w) => ({ x: ms(w.fim) + 432e5, nome: '' }))],
    extra: (i) => (q.centro[i] == null || i < corte ? [] : [...(q.p10 ? [[`${num(q.p10[i])} a ${num(q.p90[i])}`, 'oito em cada dez casos']] : []), ...modelos.map((m) => [num(q[m][i]), `com o ${MODELOS[m]}`])]),
    nota: [provisorio ? `Os dias depois de ${dia(r.oficial_ate)} usam a carga provisória da API do ONS, acertada pelo nível da série oficial.` : '', r.programados.length ? `Em ${r.programados.map(dia).join(' e ')}, a previsão é a média entre a conta e o programa diário do ONS.` : ''].filter(Boolean).join(' ') || null,
  }));
}

function porSemana(r) {
  const n = (id, nome, grupo, extra) => ({ id, nome, grupo, tipo: 'numero', ...extra }), v = (l, k) => l.v[k];
  return h('div', { class: 'pilha' }, r.semanas.map((s) => tabela({
    linhas: TODOS.map((d) => ({ d, v: s.valores[d] })), semOrdem: true, nome: `Carga prevista ${s.inicio}`, ref: REF, nota: `Em MWmed. Fonte: ${FONTE}.${s.medidos ? ` ${s.medidos === 1 ? 'Um dia já medido entra' : `${s.medidos} dias já medidos entram`} na média.` : ''}`,
    colunas: [{ id: 'd', nome: `Semana de ${periodo(s)}`, tipo: 'texto', valor: (l) => CURTOS[l.d] }, n('centro', 'prevista', 'Carga da semana', { valor: (l) => v(l, 'centro') }), ...(r.erro ? [n('faixa', 'oito em cada dez casos', 'Carga da semana', { valor: (l) => v(l, 'p90'), ver: (l) => (v(l, 'p10') == null ? '–' : `${num(v(l, 'p10'))} a ${num(v(l, 'p90'))}`) })] : []),
      ...Object.entries(MODELOS).filter(([m]) => s.valores.SIN[m] != null).map(([m, nome]) => n(m, `com o ${nome}`, 'Carga da semana', { valor: (l) => v(l, m) })),
      n('calor', 'efeito da temperatura', 'Comparações', { sinal: true, valor: (l) => (v(l, 'centro') == null ? null : v(l, 'centro') - v(l, 'normal')) }), n('ano', 'contra um ano antes, %', 'Comparações', { sinal: true, casas: 1, valor: (l) => (v(l, 'ano') ? (v(l, 'centro') / v(l, 'ano') - 1) * 100 : null) })],
  })));
}

function mes(r) {
  const m = r.mes, nome = MESES_LONGOS[+m.mes.slice(5, 7) - 1], temPMO = TODOS.some((d) => m.valores[d].pmo != null), pct = (a, b) => (a == null || b == null ? null : (a / b - 1) * 100);
  const falta = m.dias - m.medidos, quantos = m.medidos ? `${m.medidos === 1 ? '1 dia medido' : `${m.medidos} dias medidos`} e ${falta} ${falta === 1 ? 'previsto' : 'previstos'}.` : `Os ${falta} dias são previstos.`;
  return secao(m.fecha ? `Como ${nome} deve fechar` : `${nome[0].toUpperCase()}${nome.slice(1)} até ${dia(m.ate)}`, quantos, tabela({
    linhas: TODOS.map((d) => ({ d, ...m.valores[d] })), semOrdem: true, nome: `Carga do mês ${m.mes}`, ref: [...REF, ...(temPMO ? ['ons.pmo'] : [])], nota: `Em MWmed. Fonte: ${FONTE}.${temPMO ? ' A carga do SE/CO no PMO inclui o consumo do Paraguai atendido por Itaipu, por isso não se compara.' : ''}`,
    colunas: [{ id: 'd', nome: 'Subsistema', tipo: 'texto', valor: (l) => CURTOS[l.d] }, { id: 'previsto', nome: m.fecha ? 'Mês, medido mais previsto' : m.medidos ? 'Medido mais previsto' : 'Previsto', tipo: 'numero' }, { id: 'ano', nome: 'Um ano antes', tipo: 'numero' }, { id: 'va', nome: 'Diferença, %', tipo: 'numero', casas: 1, sinal: true, valor: (l) => pct(l.previsto, l.ano) },
      ...(temPMO ? [{ id: 'pmo', nome: 'Carga no PMO do mês', tipo: 'numero' }, { id: 'vp', nome: 'Contra o PMO, %', tipo: 'numero', casas: 1, sinal: true, valor: (l) => pct(l.previsto, l.pmo) }] : [])],
  }));
}

function acerto(r, dim) {
  const e = r.erro, v = e.valores[dim], col = (id, nome) => ({ id, nome, tipo: 'numero', casas: 1 });
  return tabela({
    linhas: e.faixas.map((f, i) => ({ f, ...Object.fromEntries(Object.entries(v).map(([k, x]) => [k, x[i]])) })), semOrdem: true, nome: `Erro da previsão de carga ${CURTOS[dim]}`, ref: 'carga.diaria', nota: `Erro médio, em % da carga. ${e.origens} previsões de teste, de ${data(e.de)} a ${data(e.ate)}. Fonte: cálculo da central.`,
    colunas: [{ id: 'f', nome: `Antecedência, ${CURTOS[dim]}`, tipo: 'texto' }, col('previsao', 'Esta previsão'), col('normal', 'Com a temperatura da época'), col('semana', 'Repetir a última semana'), col('programa', 'Programa do ONS')],
  });
}

export default async function cargaPrevista(params) {
  const r = await dados('carga-prevista');
  let dim = NOMES[params.sub] ? params.sub : 'SIN';
  const alvo = h('div', { class: 'grade' }), erro = h('div');
  const desenhar = () => Promise.all([trocar(alvo, async () => [curva(r, dim)]), r.erro ? trocar(erro, async () => acerto(r, dim)) : null]);
  await desenhar();
  return [
    cabeca('Carga nos próximos 15 dias', 'Quanta energia cada subsistema deve pedir, com a temperatura prevista, o calendário e o nível de consumo dos últimos dias.', REF),
    fatos(r.fatos),
    h('div', { class: 'filtros', style: { 'margin-top': '0' } }, segmentos({ rotulo: 'Subsistema', valor: dim, opcoes: TODOS.map((q) => [q, CURTOS[q]]), aoMudar: (v) => { dim = v; gravar({ sub: v }); desenhar(); } })),
    alvo,
    secao('Por semana operativa', 'O efeito da temperatura é quanto a carga muda porque os próximos dias fogem da temperatura da época.', porSemana(r)),
    r.mes ? mes(r) : null,
    h('div', { class: 'grade um-dois' }, secao('Quanto vale 1 °C', 'O que muda na carga média, nesta época do ano, se todos os dias ficarem 1 °C mais quentes.', tabela({ linhas: TODOS.map((d) => ({ d, v: r.por_grau[d] })), semOrdem: true, nome: 'Carga por grau', ref: ['carga.diaria', 'temperatura.aeroportos'], nota: 'Fonte: cálculo da central.',
      colunas: [{ id: 'd', nome: 'Subsistema', tipo: 'texto', valor: (l) => CURTOS[l.d] }, { id: 'v', nome: 'MWmed por °C', tipo: 'numero', sinal: true }] })),
      r.erro ? secao('Quanto confiar', 'Cada previsão de teste só viu o que se sabia na véspera. A temperatura entrou com o erro que os modelos costumam ter em cada antecedência.', erro) : null),
    secao('Como a conta é feita', null, notas([
      'Uma regressão por subsistema explica a carga do dia pela temperatura do dia e dos dois anteriores, dia da semana, feriados, festas de fim de ano, época e tendência. Dias antigos pesam menos.',
      'O que a regressão errou nas últimas duas semanas corrige o nível: é o que faz a previsão acompanhar um consumo que mudou de patamar.',
      'A temperatura é a das cidades que o ONS usa na previsão de carga do DESSEM, com os pesos de cada área, das rodadas das 00Z.',
      h('span', {}, 'É conta da central, não a previsão do ONS. A temperatura por trás dela está em ', h('a', { href: '#temperatura' }, 'Temperatura'), ', a carga já medida, em ', h('a', { href: '#carga' }, 'Carga e geração'), ', e o que sobra dela depois de eólica e solar, em ', h('a', { href: '#carga-liquida' }, 'Carga líquida'), '.'),
    ])),
  ];
}

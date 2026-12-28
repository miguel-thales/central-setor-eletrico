// Carga líquida: a carga global menos a eólica e a solar. Primeiro o que vem nos próximos 15 dias, com a folga da estimativa; depois o que já se mediu e por que mudou.
import { h, dados, num, sinal, ms, data, dia, mes, iso, NOMES, CURTOS, SUBS, doDeck, segmentos, seletor, cabeca, secao, tabela, trocar, gravar } from '../nucleo.js';
import { grafico } from '../graficos.js';
import { acervo, antecedencia, comTitulo, largo, veja } from '../partes.js';
import { fatos, notas, opcional } from '../clima/comum.js';

const DIA = 864e5, SEMANA = ['dom', 'seg', 'ter', 'qua', 'qui', 'sex', 'sáb'], TODOS = ['SIN', ...SUBS], MODELOS = { gefs: 'GEFS', ecmwf: 'ECMWF' };
const PARTES = { carga: 'carga', eolica: 'eólica', solar: 'solar' };
const PROGRAMA = ['programa.diario', 'carga.programada'], VENTO = ['vento.gefs', 'vento.ecmwf'], MEDIDO = 'balanco.horario';
const previstoDe = (p) => [...PROGRAMA, doDeck(p?.deck), ...VENTO, 'temperatura.gefs', 'temperatura.ecmwf'], fonteDe = (p) => `cálculo da central com o programa do ONS${p.deck ? ', o deck do DESSEM (CCEE)' : ''} e o vento e a temperatura do GEFS (NOAA) e do ECMWF`;
const FONTE_MEDIDO = 'ONS, balanço de energia; cálculo da central';
const diaDa = (d) => `${SEMANA[new Date(typeof d === 'string' ? ms(d) : d).getUTCDay()]}, ${dia(d)}`, faixaDaHora = (k) => `das ${k}h às ${k + 1}h`;

/** A carga global e o que se abate dela: a coluna inteira é a carga, e a parte de baixo, a carga líquida. */
const abatimento = ({ liquida, eolica, solar }) => [{ nome: 'Carga líquida', v: liquida, cor: 'var(--neutro)', tipo: 'coluna' }, { nome: 'Eólica', v: eolica, cor: 'var(--eolica)', tipo: 'coluna' }, { nome: 'Solar', v: solar, cor: 'var(--solar)', tipo: 'coluna' }];
const totais = (carga, liquida) => (i) => (carga[i] == null ? [] : [[num(carga[i]), 'carga global'], [`${num(100 * (1 - liquida[i] / carga[i]))}%`, 'da carga veio de eólica e solar']]);
const menos = (a, ...b) => a.map((v, i) => (v == null ? null : v - b.reduce((x, y) => x + y[i], 0)));

// ---------------------------------------------------------------- o que vem

function proximos(p) {
  const a = p.antes, l = p.dias, x = [...a.dias, ...l.map((q) => q.dia)].map(ms), n = a.dias.length, vazio = Array(n - 1).fill(null), ultimo = a.liquida[n - 1], com = l.findLast((q) => q.sem_deck != null); // a estimativa sai do último dia programado
  const parte = (c) => [...a[c], ...l.map((q) => q[c])], carga = parte('carga'), eolica = parte('eolica'), solar = parte('solar');
  return largo(grafico({
    titulo: 'Carga líquida do SIN, dia a dia', sub: `MWmed. Até ${data(p.programa)}, a do programa do ONS${p.deck?.no_programa ? ', que para esse dia veio no deck do DESSEM' : ''}; daí em diante, a estimativa da central.`, ref: previstoDe(p), fonte: fonteDe(p), unidade: 'MWmed', altura: 300, x, formatoX: (t) => `${diaDa(t)}/${new Date(t).getUTCFullYear()}`,
    faixa: { nome: 'Oito em cada dez casos', min: [...vazio, ultimo, ...l.map((q) => q.liquida - q.folga)], max: [...vazio, ultimo, ...l.map((q) => q.liquida + q.folga)], cor: 'var(--destaque)' },
    series: [{ nome: 'Programa do ONS', v: [...a.liquida, ...l.map(() => null)], cor: 'var(--tinta)', largura: 2.5 }, { nome: 'Estimativa da central', v: [...vazio, ultimo, ...l.map((q) => q.liquida)], cor: 'var(--destaque)', largura: 2.5 }],
    marcas: [{ x: ms(l[0].dia) - DIA / 2, nome: 'estimativa', lado: 'dir' }, ...(com ? [{ x: ms(com.dia) + DIA / 2, nome: 'fim do deck', lado: 'dir' }] : [])],
    extra: (i) => [...(i >= n ? [[`${num(l[i - n].liquida - l[i - n].folga)} a ${num(l[i - n].liquida + l[i - n].folga)}`, 'oito em cada dez casos']] : []), ...(l[i - n]?.sem_deck != null ? [[num(l[i - n].sem_deck), 'sem o deck do DESSEM']] : []), [num(carga[i]), 'carga global'], [num(eolica[i]), 'eólica'], [num(solar[i]), 'solar']],
    nota: 'O programa do ONS conta a eólica e a solar antes dos cortes. Por isso o nível daqui não é o mesmo da carga líquida medida, mais abaixo.',
  }));
}

function partes(p) {
  const a = p.antes, l = p.dias, junto = (c) => [...a[c], ...l.map((q) => q[c])], v = Object.fromEntries(['carga', 'eolica', 'solar', 'liquida'].map((c) => [c, junto(c)]));
  return grafico({
    titulo: 'O que se abate da carga global', sub: 'MWmed por dia. A coluna inteira é a carga; tirando eólica e solar, sobra a carga líquida.', ref: previstoDe(p), fonte: fonteDe(p), unidade: 'MWmed', altura: 280, x: [...a.dias, ...l.map((q) => q.dia)].map(ms), formatoX: diaDa,
    empilhar: true, series: abatimento(v), marcas: [{ x: ms(l[0].dia) - DIA / 2, nome: 'estimativa', lado: 'esq' }], extra: totais(v.carga, v.liquida),
  });
}

/** Um dia hora a hora, contra outro. */
const horaAHora = ({ v, antes, nomeAntes, ...op }) => grafico({
  unidade: 'MW', altura: 280, x: v.carga.map((_, i) => i), tipoX: 'hora', formatoX: faixaDaHora, empilhar: true, extra: totais(v.carga, v.liquida), ...op,
  series: [...abatimento(v), ...(antes ? [{ nome: nomeAntes, v: antes, cor: 'var(--tinta)', traco: true, largura: 1.5 }] : [])],
});

function diaPrevisto(p, d) {
  const q = p.horas, do_dia = (x) => { const i = q.dias.indexOf(x); return i < 0 ? null : { carga: q.carga[i], eolica: q.eolica[i], solar: q.solar[i], liquida: menos(q.carga[i], q.eolica[i], q.solar[i]) }; };
  const previsto = p.dias.find((x) => x.dia === d), semana = do_dia(iso(ms(d) - 7 * DIA));
  return horaAHora({ titulo: `Hora a hora em ${diaDa(d)}`, sub: previsto ? `MW, estimativa da central. Em cada hora, folga de ${num(previsto.folga_hora)} MW para cada lado em oito de cada dez casos.` : 'MW, programa do ONS', ref: previstoDe(p), fonte: fonteDe(p), v: do_dia(d), antes: semana?.liquida, nomeAntes: 'Carga líquida uma semana antes' });
}

const porDia = (p) => tabela({
  linhas: p.dias, semOrdem: true, nome: `Carga líquida prevista ${p.dias[0].dia}`, ref: previstoDe(p), nota: `Em MWmed; mínimo, máximo e subida em MW.${p.dias.some((l) => l.sem_deck != null) ? ` Sem o deck: a média que a central daria sozinha, nos dias que o de ${dia(p.deck.dia)} cobre.` : ''} Fonte: ${fonteDe(p)}.`,
  colunas: [{ id: 'dia', nome: 'Dia', tipo: 'texto', ver: (l) => `${diaDa(l.dia)}${l.feriado ? ', feriado' : ''}` }, ...[['carga', 'Carga global'], ['eolica', 'Eólica'], ['solar', 'Solar']].map(([id, nome]) => ({ id, nome, tipo: 'numero', grupo: 'Partes' })), { id: 'do_ons', nome: 'Já do ONS', tipo: 'texto', grupo: 'Partes', valor: (l) => l.do_ons.map((c) => PARTES[c]).join(', ') },
    { id: 'liquida', nome: 'Média', tipo: 'numero', grupo: 'Carga líquida', ver: (l) => h('strong', {}, num(l.liquida)) }, { id: 'folga', nome: 'Folga', tipo: 'numero', grupo: 'Carga líquida', ver: (l) => `± ${num(l.folga)}` }, ...(p.dias.some((l) => l.sem_deck != null) ? [{ id: 'sem_deck', nome: 'Sem o deck', tipo: 'numero', grupo: 'Carga líquida' }] : []), { id: 'semana', nome: 'Contra 7 dias antes', tipo: 'numero', sinal: true, grupo: 'Carga líquida' },
    { id: 'minimo', nome: 'Mínimo', tipo: 'numero', grupo: 'Dentro do dia', ver: (l) => `${num(l.minimo)}, ${l.hora_minimo}h` }, { id: 'maximo', nome: 'Máximo', tipo: 'numero', grupo: 'Dentro do dia', ver: (l) => `${num(l.maximo)}, ${l.hora_maximo}h` }, { id: 'rampa', nome: 'Maior subida em 3 h', tipo: 'numero', grupo: 'Dentro do dia' }],
});

function ventoPorModelo(p) {
  const n = 14, a = p.antes, l = p.dias, inicio = a.dias.length - n, vazio = Array(n).fill(null), quais = Object.keys(MODELOS).filter((m) => p.modelos[m]), mudou = l.some((q) => q.vento_antes != null), com = l.findLast((q) => q.sem_deck != null);
  return grafico({
    titulo: 'Eólica prevista, por modelo de vento', sub: 'MWmed no SIN, antes dos cortes. De dez dias em diante, é a parte que mais faz a estimativa errar.', ref: [PROGRAMA[0], doDeck(p.deck), ...VENTO], fonte: fonteDe(p), unidade: 'MWmed', altura: 280, x: [...a.dias.slice(inicio), ...l.map((q) => q.dia)].map(ms), formatoX: diaDa,
    series: [{ nome: 'Programa do ONS', v: [...a.eolica.slice(inicio), ...l.map((q) => (q.do_ons.includes('eolica') ? q.eolica : null))], cor: 'var(--tinta)', largura: 2.5 }, { nome: 'Usada na estimativa', v: [...vazio.slice(1), a.eolica.at(-1), ...l.map((q) => q.eolica)], cor: 'var(--destaque)', largura: 2.5 },
      ...quais.map((m) => ({ nome: `Com o ${MODELOS[m]}`, v: [...vazio, ...p.modelos[m].mw], cor: m === 'gefs' ? 'var(--c7)' : 'var(--c5)', largura: 1.5 })), ...(mudou ? [{ nome: 'Rodada anterior', v: [...vazio, ...l.map((q) => q.vento_antes)], cor: 'var(--tinta2)', traco: true, largura: 1.5 }] : [])],
    nota: com ? `Até ${dia(com.dia)}, a usada na estimativa leva também a eólica do deck do DESSEM.` : null,
  });
}

const acerto = (e) => tabela({
  linhas: e.antecedencias.map((k, i) => ({ k, i })), semOrdem: true, nome: 'Erro da carga líquida prevista', ref: PROGRAMA[0], nota: `Erro médio em MWmed, entre a estimativa e o que o ONS programou depois, de ${data(e.de)} a ${data(e.ate)}. Fonte: cálculo da central.`,
  colunas: [{ id: 'k', nome: 'Antecedência', tipo: 'texto', valor: (l) => (l.k === 1 ? '1 dia' : `${l.k} dias`) }, ...[['dia', 'Esta estimativa', 'Média do dia'], ['repetir_dia', 'Repetir o último dia', 'Média do dia'], ['semana_dia', 'Repetir a semana anterior', 'Média do dia'], ['hora', 'Esta estimativa', 'Cada hora'], ['repetir_hora', 'Repetir o último dia', 'Cada hora'],
    ['carga_dia', 'Carga', 'De onde vem o erro da média'], ['eolica_dia', 'Eólica', 'De onde vem o erro da média'], ['solar_dia', 'Solar', 'De onde vem o erro da média']].map(([id, nome, grupo]) => ({ id: grupo + id, nome, grupo, tipo: 'numero', valor: (l) => e[id][l.i] })),
    { id: 'casos', nome: 'Dias testados', tipo: 'numero', grupo: ' ', valor: (l) => e.casos[l.i] }],
});

/** O teste refeito nos dias em que há deck guardado. */
const acertoDoDeck = (e) => tabela({
  linhas: e.antecedencias.map((k, i) => ({ k, i })), semOrdem: true, nome: 'Erro da carga líquida com o deck do DESSEM', ref: PROGRAMA[0],
  nota: `Erro médio em MW por hora e em MWmed na média do dia, com o deck do próprio dia e sem ele, em ${e.testados} de ${data(e.de)} a ${data(e.ate)}. Os pesos da mistura saíram dos mesmos dias. Conforme o deck envelhece, ele pesa menos. Fonte: cálculo da central.`,
  colunas: [antecedencia(e), ...[['sem', 'hora', 'Sem o deck', 'Cada hora'], ['com', 'hora', 'Com o deck', 'Cada hora'], ['sem', 'dia', 'Sem o deck', 'Média do dia'], ['com', 'dia', 'Com o deck', 'Média do dia']].map(([quem, c, nome, grupo]) => ({ id: quem + c, nome, grupo, tipo: 'numero', valor: (l) => e[quem][c][l.i] })),
    { id: 'casos', nome: 'Dias testados', tipo: 'numero', grupo: ' ', valor: (l) => e.casos[l.i] }],
});

// ---------------------------------------------------------------- o que se mediu

function medidoPorDia(r, nome) {
  const liquida = menos(r.carga, r.eolica, r.solar);
  return largo(grafico({
    titulo: `Carga global e carga líquida medidas, ${nome}`, sub: `MWmed por dia, até ${data(r.ate)}. A linha é a carga global; tirando eólica e solar, sobra a carga líquida.`, ref: MEDIDO, fonte: FONTE_MEDIDO, unidade: 'MWmed', altura: 300, x: r.dias.map(ms), formatoX: (t) => `${diaDa(t)}/${new Date(t).getUTCFullYear()}`,
    empilhar: true, series: [...abatimento({ liquida, eolica: r.eolica, solar: r.solar }), { nome: 'Carga global', v: r.carga, cor: 'var(--tinta)', largura: 1.5 }],
    extra: (i) => [[`${num(100 * (1 - liquida[i] / r.carga[i]))}%`, 'da carga veio de eólica e solar'], [`${num(r.minimo[i])} às ${r.hora_minimo[i]}h`, 'mínimo da carga líquida'], [`${num(r.maximo[i])} às ${r.hora_maximo[i]}h`, 'máximo da carga líquida'], [num(r.rampa[i]), 'maior subida em três horas']],
    nota: 'Aqui a eólica e a solar já perderam o que foi cortado. O balanço do ONS sai com uns três dias de atraso.',
  }));
}

const porQue = (r, dim) => tabela({
  linhas: r.mudou, semOrdem: true, nome: `Por que a carga líquida mudou ${CURTOS[dim]} ${r.ate}`, ref: MEDIDO, nota: `Em MWmed, na média da semana de ${dia(r.semana.inicio)} a ${data(r.ate)}. O sinal é o efeito na carga líquida: mais eólica e mais solar entram com menos. Fonte: ${FONTE_MEDIDO}.`,
  colunas: [{ id: 'nome', nome: `Semana até ${dia(r.ate)}, ${CURTOS[dim]}`, tipo: 'texto' }, ...[['carga', 'Carga'], ['eolica', 'Eólica'], ['solar', 'Solar']].map(([id, nome]) => ({ id, nome, tipo: 'numero', sinal: true, grupo: 'Efeito de cada parte' })),
    { id: 'liquida', nome: 'Mudança', tipo: 'numero', grupo: 'Carga líquida', valor: (l) => l.liquida, ver: (l) => h('strong', {}, sinal(l.liquida)) }, { id: 'de', nome: 'Estava em', tipo: 'numero', grupo: 'Carga líquida' }],
});

/** Os dias medidos que têm as 24 horas, do mais novo ao mais antigo. */
const inteiros = (r) => Array.from({ length: r.horas.carga.length / 24 }, (_, i) => [iso(ms(r.horas.inicio) + i * DIA), r.horas.carga.slice(24 * i, 24 * i + 24)]).filter(([, v]) => v.every((x) => x != null)).map(([d]) => d).reverse();

function diaMedido(r, d, nome) {
  const q = r.horas, tem = new Set(inteiros(r)), das = (x) => { const i = 24 * Math.round((ms(x) - ms(q.inicio)) / DIA), f = (c) => q[c].slice(i, i + 24); return { carga: f('carga'), eolica: f('eolica'), solar: f('solar'), liquida: menos(f('carga'), f('eolica'), f('solar')) }; };
  const iguais = [7, 14, 21, 28].map((k) => iso(ms(d) - k * DIA)).filter((x) => tem.has(x)).map((x) => das(x).liquida);
  return horaAHora({ titulo: `Hora a hora em ${diaDa(d)}, ${nome}`, sub: 'MW medidos', ref: MEDIDO, fonte: FONTE_MEDIDO, v: das(d), antes: iguais.length > 1 ? iguais[0].map((_, k) => iguais.reduce((a, x) => a + x[k], 0) / iguais.length) : null, nomeAntes: `Carga líquida, média dos ${iguais.length} mesmos dias da semana antes dele` });
}

const porSubsistema = (r) => tabela({
  linhas: r.subsistemas, semOrdem: true, nome: `Carga líquida por subsistema ${r.ate}`, ref: MEDIDO, nota: `Em MWmed, na média dos sete dias até ${data(r.ate)}; mínimo, máximo e subida em MW, na média dos dias. As duas: eólica e solar em % da carga. Fonte: ${FONTE_MEDIDO}.`,
  colunas: [{ id: 'dim', nome: 'Subsistema', tipo: 'texto', valor: (l) => CURTOS[l.dim] }, ...[['carga', 'Carga global'], ['eolica', 'Eólica'], ['solar', 'Solar']].map(([id, nome]) => ({ id, nome, tipo: 'numero', grupo: 'Última semana medida' })), { id: 'parte', nome: 'As duas, %', tipo: 'numero', grupo: 'Última semana medida' },
    { id: 'liquida', nome: 'Média', tipo: 'numero', grupo: 'Carga líquida', ver: (l) => h('strong', {}, num(l.liquida)) }, { id: 'semana', nome: 'Contra 7 dias antes', tipo: 'numero', sinal: true, grupo: 'Carga líquida' }, { id: 'ano', nome: 'Contra um ano antes', tipo: 'numero', sinal: true, grupo: 'Carga líquida' },
    ...[['minimo', 'Mínimo'], ['maximo', 'Máximo'], ['rampa', 'Subida em 3 h']].map(([id, nome]) => ({ id, nome, tipo: 'numero', grupo: 'Dentro do dia' }))],
});

function porAno(r, nome) {
  const m = r.mes, anos = Object.keys(m.perfis), atual = anos.at(-1), antes = anos.at(-2), comum = { ref: MEDIDO, fonte: FONTE_MEDIDO };
  return [
    atual ? grafico({ ...comum, titulo: `Dia médio dos últimos 30 dias, ano a ano, ${nome}`, sub: `Carga líquida em cada hora, MWmed, média de ${dia(ms(r.ate) - 29 * DIA)} a ${dia(r.ate)} em cada ano`, unidade: 'MWmed', x: m.perfis[atual].map((_, i) => i), tipoX: 'hora', formatoX: faixaDaHora,
      series: [{ nome: atual, v: m.perfis[atual], cor: 'var(--tinta)', largura: 2.5 }, ...(antes ? [{ nome: antes, v: m.perfis[antes], cor: 'var(--contexto)' }] : [])], fundo: anos.slice(0, -2).map((a) => ({ nome: a, v: m.perfis[a] })), nomeFundo: anos.length > 3 ? `${anos[0]} a ${anos.at(-3)}` : anos[0] }) : null,
    grafico({ ...comum, titulo: `Maior subida da carga líquida em três horas, ${nome}`, sub: `MW, por mês${m.no_por_do_sol ? '. Hoje é a rampa do fim da tarde, quando o sol se põe e o consumo cresce' : ''}`, unidade: 'MW', x: m.meses.map((q) => ms(`${q}-01`)), nomeX: 'Mês', formatoX: mes, zero: true,
      series: [{ nome: 'Média dos dias', v: m.rampa, cor: 'var(--tinta)', largura: 2.5 }, { nome: 'Pior dia do mês', v: m.rampa_maxima, cor: 'var(--contexto)' }], extra: (i) => [[`${num(m.minimo[i])} a ${num(m.maximo[i])}`, 'do mínimo ao máximo do dia médio'], [`${num(m.parte[i])}%`, 'da carga veio de eólica e solar']] }),
  ];
}

// ---------------------------------------------------------------- a página

export default async function cargaLiquida(params) {
  const [p, sin] = await Promise.all([opcional('carga-liquida-prevista'), opcional('carga-liquida/sin')]);
  if (!p && !sin) await dados('carga-liquida/sin'); // nada ainda: a página mostra o motivo
  let dim = NOMES[params.sub] ? params.sub : 'SIN', previsto = p && (p.horas.dias.includes(params.dia) ? params.dia : p.dias[0].dia), medido = params.medido;
  const guardar = () => gravar({ sub: dim === 'SIN' ? null : dim, dia: p && previsto !== p.dias[0].dia ? previsto : null, medido });
  const alvoPrevisto = h('div'), alvoMedido = h('div'), alvoDia = h('div');
  const desenharPrevisto = () => trocar(alvoPrevisto, async () => diaPrevisto(p, previsto));
  const desenharMedido = () => trocar(alvoMedido, async () => {
    const r = await opcional(`carga-liquida/${dim.toLowerCase()}`);
    if (!r) return h('p', { class: 'fino' }, 'O balanço de energia do ONS ainda não foi baixado.');
    const dias = inteiros(r), nome = NOMES[dim];
    if (!dias.includes(medido)) medido = null;
    const hora = () => trocar(alvoDia, async () => (dias.length ? diaMedido(r, medido || dias[0], nome) : null));
    await hora();
    return [fatos(r.fatos), h('div', { class: 'grade' }, medidoPorDia(r, nome)),
      h('div', { style: { margin: '20px 0' } }, porQue(r, dim)),
      dias.length ? h('div', { class: 'filtros' }, seletor({ rotulo: 'Dia medido', valor: medido || dias[0], opcoes: dias.map((d) => [d, `${diaDa(d)}/${d.slice(0, 4)}`]), aoMudar: (v) => { medido = v === dias[0] ? null : v; guardar(); hora(); } })) : null,
      h('div', { class: 'grade' }, dias.length ? largo(alvoDia) : null, porAno(r, nome))];
  });
  await Promise.all([p ? desenharPrevisto() : null, desenharMedido()]);
  return [
    cabeca('Carga líquida', 'A carga global menos a eólica e a solar: o que hidrelétricas, térmicas e intercâmbio precisam atender. É ela que dá a forma do PLD dentro do dia.', [...previstoDe(p), MEDIDO]),
    p ? [fatos(p.fatos), h('div', { class: 'grade' }, proximos(p)),
      h('div', { class: 'filtros' }, seletor({ rotulo: 'Dia do gráfico por hora', valor: previsto, opcoes: [{ grupo: 'Estimativa da central', itens: p.dias.map((q) => [q.dia, `${diaDa(q.dia)}/${q.dia.slice(0, 4)}`]) }, { grupo: 'Programa do ONS', itens: p.horas.dias.filter((d) => d <= p.programa).reverse().map((d) => [d, `${diaDa(d)}/${d.slice(0, 4)}`]) }], aoMudar: (v) => { previsto = v; guardar(); desenharPrevisto(); } })),
      h('div', { class: 'grade' }, alvoPrevisto, partes(p)),
      secao('Dia a dia', 'A folga é o quanto a estimativa pode errar para cada lado em oito de cada dez casos.', porDia(p)),
      secao('Quanto confiar', 'O teste refez a estimativa em dias passados, cada uma só com o que se sabia no dia.', h('div', { class: 'pilha' }, ventoPorModelo(p), acerto(p.erro), p.deck && p.erro_deck ? comTitulo('O mesmo teste com o deck do DESSEM', acertoDoDeck(p.erro_deck)) : null))] : h('p', { class: 'aviso' }, 'A estimativa dos próximos dias volta quando houver programa do ONS, vento e temperatura previstos.'),
    secao('O que já se mediu', 'Do balanço de energia do ONS, hora a hora e por subsistema.', h('div', { class: 'filtros', style: { 'margin-top': '0' } }, segmentos({ rotulo: 'Subsistema', valor: dim, opcoes: TODOS.map((q) => [q, CURTOS[q]]), aoMudar: (v) => { dim = v; guardar(); desenharMedido(); } })), alvoMedido,
      sin ? h('div', { style: { 'margin-top': '20px' } }, porSubsistema(sin)) : null),
    secao('Como a conta é feita', null, notas([
      'Programa do ONS: a carga programada do SIN menos a eólica e a solar previstas para o dia, antes dos cortes. Entre as medidas testadas, é a que mais acompanha o PLD hora a hora. Sai à noite, para o dia seguinte.',
      ['Carga dos dias seguintes: a previsão de ', h('a', { href: '#carga-prevista' }, 'Carga em 15 dias'), ', levada ao nível em que o ONS costuma programar, com a forma dos últimos três dias iguais. Feriado segue a forma do domingo.'],
      'Eólica: o vento previsto pelo GEFS e pelo ECMWF, rodadas das 00Z, em cada região com parques, passa por uma curva que diz quanto os parques geram com aquele vento. O nível se acerta com o que o ONS previu nos últimos dias. Quanto mais longe o dia, mais a conta se aproxima da média recente.',
      'Solar: a média dos últimos dias do programa. Ela muda pouco de um dia para o outro perto da carga e da eólica.',
      p?.usa_deck ? ['Até a sexta-feira, as três partes se misturam com as do deck do DESSEM, que sai no ', acervo(), ' na véspera de cada dia: é a previsão com que o modelo rodou. O primeiro dia do deck é, na prática, o programa do ONS. No segundo, o deck pesa 60% na carga e 70% na eólica; dali em diante, menos. A solar do segundo ao quarto dia é a do próprio deck. Conforme ele envelhece, pesa menos em tudo e, com mais de três dias, sai da conta.', p.deck ? '' : ' Agora a central não tem um deck recente, e a conta saiu sem ele.'] : null,
      'Geração distribuída: desde 29/04/2023 o ONS soma a micro e a minigeração à carga e à solar. Na carga líquida ela entra dos dois lados e se cancela.',
      'É conta da central, não previsão do ONS. O programa do ONS não abre por subsistema a previsão de eólica e solar: os próximos dias são só do SIN.',
    ])),
    veja(['pld-estimado', 'PLD estimado'], ['carga-prevista', 'Carga em 15 dias'], ['programa', 'Programa do dia'], ['sobra', 'Sobra de energia'], ['carga', 'Carga e geração']),
  ];
}

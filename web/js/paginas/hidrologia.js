// Hidrologia: EAR e ENA por subsistema, REE ou bacia, histórico em matriz e reservatórios.
import { h, dados, serie, num, sinal, data, dia, ms, MESES, NOMES, CURTOS, SUBS, fatia, titulo, segmentos, seletor, cabeca, tabela, nivel, trocar, gravar, secao } from '../nucleo.js';
import { cartao, ear, enaMensal, porAnoGrafico, veja } from '../partes.js';
import { grafico, matriz, porMes, razaoMLT } from '../graficos.js';

const RECORTES = [['subsistema', 'Subsistema'], ['ree', 'REE'], ['bacia', 'Bacia']];

async function enaDiaria(id, dim, nome) {
  const d = await serie(id, dim, '120d'), c = d.campos, i = c.mwmed.findLastIndex((v) => v != null), antes = c.mwmed[i - 7];
  return grafico({
    antes: i < 0 ? null : cartao({ nome: `ENA bruta em ${data(d.datas[i])}`, valor: num(c.mwmed[i]), unidade: 'MWmed', contra: `${num(c.pct[i])}% da MLT${antes ? `. Sete dias antes: ${num(antes)} (${sinal(100 * (c.mwmed[i] / antes - 1))}%)` : ''}` }),
    titulo: `ENA ${nome} dia a dia`, ref: id, sub: 'MWmed, últimos 120 dias', unidade: 'MWmed', fonte: 'ONS, ENA diária', x: d.datas.map(ms), zero: true,
    series: [{ nome: 'ENA bruta', v: c.mwmed, cor: 'var(--agua)', rotulo: 'Bruta' }, { nome: 'ENA armazenável', v: c.arm_mwmed, cor: 'var(--contexto)', rotulo: 'Armazenável' }, { nome: 'MLT', v: c.mlt, cor: 'var(--tinta2)', traco: true, largura: 1.5, rotulo: 'MLT' }],
    extra: (i) => [[`${num(c.pct[i])}%`, 'da MLT']],
  });
}

const CLASSES = [
  [50, 'var(--div-neg3)', 'até 50%'], [75, 'var(--div-neg2)', '50 a 75%'], [95, 'var(--div-neg1)', '75 a 95%'], [105, 'var(--div-0)', '95 a 105%'],
  [125, 'var(--div-pos1)', '105 a 125%'], [160, 'var(--div-pos2)', '125 a 160%'], [Infinity, 'var(--div-pos3)', 'acima de 160%'],
];
async function historico(id, dim, nome) {
  const d = await serie(id, dim), m = porMes(d.datas, null, razaoMLT(d.campos)), fim = d.datas.at(-1);
  const anos = [...new Set([...m.keys()].map((k) => k.slice(0, 4)))].sort();
  return matriz({
    titulo: `ENA ${nome} em % da MLT, mês a mês`, ref: id, sub: `Azul: acima da média. Vermelho: abaixo. O último mês vai até ${dia(fim)}.`, fonte: 'ONS, ENA diária',
    linhas: anos, colunas: MESES, classes: CLASSES.map(([, cor, n]) => ({ cor, nome: n })), casas: 0,
    celula: (i, j) => {
      const v = m.get(`${anos[i]}-${String(j + 1).padStart(2, '0')}`);
      if (v == null) return null;
      return { valor: v, cor: CLASSES.find(([lim]) => v <= lim)[1], dica: [[`${num(v)}%`, 'da MLT']] };
    },
  });
}

async function detalhe(r) {
  const [d, ano] = await Promise.all([serie('reservatorio.diario', r.nome), serie('reservatorio.diario', r.nome, '365d')]);
  return h('div', { class: 'grade' },
    porAnoGrafico({ d, campo: 'volume', valorNaPonta: true, titulo: (a) => `${titulo(r.nome)}: volume útil em ${a} e nos anos anteriores`, sub: '% do volume útil, por dia do ano', unidade: '% do volume útil', fonte: 'ONS, dados hidrológicos' }),
    grafico({ titulo: `${titulo(r.nome)}: vazões`, ref: 'reservatorio.diario', sub: 'm³/s, últimos 365 dias', unidade: 'm³/s', fonte: 'ONS, dados hidrológicos', x: ano.datas.map(ms), zero: true,
      series: [{ nome: 'Afluente', v: ano.campos.afluente, cor: 'var(--agua)', rotulo: true }, { nome: 'Defluente', v: ano.campos.defluente, cor: 'var(--c2)', rotulo: true }] }));
}

export default async function hidrologia(params) {
  const [lista, res] = await Promise.all([dados('series'), dados('reservatorios')]);
  const dims = (rec) => lista.find((x) => x.id === `ena.${rec}`).dims;
  const comEAR = (rec, dim) => lista.find((x) => x.id === `ear.${rec}`).dims.includes(dim);
  let rec = RECORTES.some(([r]) => r === params.recorte) ? params.recorte : 'subsistema';
  let dim = dims(rec).find((x) => fatia(x) === params.local) || dims(rec)[0];

  const filtros = h('div', { class: 'filtros' }), graficos = h('div', { class: 'grade' });
  const desenhar = () => trocar(graficos, async () => {
    const nome = NOMES[dim] && rec === 'subsistema' ? (dim === 'SIN' ? 'do SIN' : `do ${NOMES[dim]}`) : `de ${titulo(dim)}`;
    const partes = await Promise.all([
      comEAR(rec, dim) ? ear(`ear.${rec}`, dim, nome) : h('div', { class: 'quadro' }, h('h2', {}, `EAR ${nome}`), h('p', { class: 'fino' }, 'O ONS não publica EAR para este local: não há reservatório de acumulação.')),
      enaDiaria(`ena.${rec}`, dim, nome), enaMensal(`ena.${rec}`, dim, nome, { altura: 345 }), historico(`ena.${rec}`, dim, nome),
    ]);
    return partes;
  });
  const montarFiltros = () => {
    const nome = (d) => (rec === 'subsistema' ? NOMES[d] : titulo(d));
    filtros.replaceChildren(
      segmentos({ rotulo: 'Recorte', valor: rec, opcoes: RECORTES, aoMudar: (v) => { rec = v; dim = dims(rec)[0]; gravar({ recorte: rec }); montarFiltros(); desenhar(); } }),
      seletor({ rotulo: RECORTES.find(([r]) => r === rec)[1], valor: dim, opcoes: dims(rec).map((d) => [d, nome(d)]), aoMudar: (v) => { dim = v; gravar({ recorte: rec, local: fatia(v) }); desenhar(); } }));
  };
  montarFiltros();
  await desenhar();

  // Reservatórios
  const painel = h('div', { style: { 'margin-top': '36px' } }), alvo = h('div');
  let sub = '';
  // A água que ainda gera em outro subsistema conta nele também: Três Marias, no SE/CO, pesa no NE. Na tela, uma coluna; no CSV e no Excel, uma por subsistema.
  const parte = (r, q) => r.representa?.[q], base = { id: 'representa', tipo: 'numero', casas: 1 };
  const inteira = (q) => ({ nome: `Representatividade no ${CURTOS[q]}, %`, tipo: 'numero', valor: (r) => parte(r, q) });
  const representa = () => (sub ? { ...base, nome: `% do ${CURTOS[sub]}`, valor: (r) => parte(r, sub), exporta: [inteira(sub)] } : {
    ...base, nome: 'Representatividade, %', valor: (r) => parte(r, r.subsistema), exporta: SUBS.map(inteira),
    ver: (r) => [num(parte(r, r.subsistema), 1), ...SUBS.filter((q) => q !== r.subsistema && parte(r, q)).map((q) => h('div', { class: 'fino' }, `e ${num(parte(r, q), 1)}% no ${CURTOS[q]}`))],
  });
  const nota = () => {
    const fonte = 'Fonte: ONS, dados hidrológicos e EAR por reservatório. Vazões: média dos últimos sete dias.';
    if (!res.representa_em) return fonte;
    const peso = (r) => (sub ? parte(r, sub) || 0 : Math.max(...Object.values(r.representa)));
    const dois = res.itens.filter((r) => Object.keys(r.representa).length > 1 && peso(r)).sort((a, b) => peso(b) - peso(a))[0];
    return [fonte, `Representatividade: parte da EAR máxima do subsistema que cabe no reservatório, em ${data(res.representa_em)}.`,
      sub ? `Os desta lista somam ${num(res.itens.reduce((s, r) => s + (parte(r, sub) || 0), 0), 1)}% do ${CURTOS[sub]}.` : null,
      dois ? `A água que ainda gera em outro subsistema conta nele também: ${titulo(dois.nome)} tem ${SUBS.filter((q) => parte(dois, q)).map((q) => `${num(parte(dois, q), 1)}% do ${CURTOS[q]}`).join(' e ')}.` : null].filter(Boolean).join(' ');
  };
  const listar = () => alvo.replaceChildren(tabela({
    linhas: res.itens.filter((r) => !sub || r.subsistema === sub || parte(r, sub)), nome: 'Reservatórios', altura: '520px', ref: 'reservatorio.diario', nota: nota(), ordem: { id: sub && res.representa_em ? 'representa' : 'util_hm3', desc: true },
    aoClicar: (r) => trocar(painel, () => detalhe(r)),
    colunas: [
      { id: 'nome', nome: 'Reservatório', tipo: 'texto', valor: (r) => titulo(r.nome) },
      { id: 'subsistema', nome: 'Subsistema', tipo: 'texto', ver: (r) => CURTOS[r.subsistema] }, { id: 'bacia', nome: 'Bacia', tipo: 'texto', valor: (r) => titulo(r.bacia) },
      { id: 'util_hm3', nome: 'Volume útil, hm³', tipo: 'numero' }, ...(res.representa_em ? [representa()] : []),
      { id: 'volume', nome: `% em ${dia(res.data)}`, tipo: 'numero', casas: 1, ver: (r) => [nivel(r.volume), r.data !== res.data ? h('div', { class: 'fino' }, `em ${dia(r.data)}`) : null] },
      { id: 'delta7', nome: '7 dias, p.p.', tipo: 'numero', casas: 1, sinal: true }, { id: 'delta30', nome: '30 dias, p.p.', tipo: 'numero', casas: 1, sinal: true },
      { id: 'delta_ano', nome: '12 meses, p.p.', tipo: 'numero', casas: 1, sinal: true },
      { id: 'afluente', nome: 'Afluente, m³/s', tipo: 'numero' }, { id: 'defluente', nome: 'Defluente, m³/s', tipo: 'numero' },
    ],
  }));
  listar();
  return [
    cabeca('Hidrologia', 'Quanta água chega e quanta está guardada: por subsistema, REE, bacia e reservatório.', ['ena.subsistema', 'reservatorio.diario']), filtros, graficos,
    secao('Reservatórios', 'Com volume útil a partir de 300 hm³. Escolha um para ver o histórico.',
      h('div', { class: 'filtros', style: { margin: '0 0 12px' } }, segmentos({ rotulo: 'Subsistema', valor: '', opcoes: [['', 'Todos'], ...SUBS.map((q) => [q, CURTOS[q]])], aoMudar: (v) => { sub = v; listar(); } })), alvo, painel),
    veja(['ena', 'ENA por ano hidrológico, bacia e usina'], ['radar', 'Bacias e reservatórios fora do comum'], ['sobra', 'Água vertida com máquina disponível'], ['gsf', 'GSF do MRE']),
  ];
}

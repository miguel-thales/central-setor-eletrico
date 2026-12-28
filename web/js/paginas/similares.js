// Anos de similaridade: distância por fator, o que veio depois, trajetórias lado a lado e a prova da receita no histórico.
import { h, dados, consulta, num, sinal, data, MESES, MESES_LONGOS, NOMES, CURTOS, SUBS, estatico, segmentos, seletor, cabeca, tabela, trocar, gravar, secao, soNaPagina } from '../nucleo.js';
import { grafico, matriz } from '../graficos.js';
import { mapas, campoDe, classeDe, semAquecimento, mesDe as contar, MAR, CHUVA_PCT, AREA_PARECIDOS } from '../mapas.js';
import { FONTE_CHUVA, FONTE_PREVISAO, previsao } from '../clima/comum.js';

const CORES = ['var(--c2)', 'var(--c3)', 'var(--c4)', 'var(--c5)'], JANELA = 3, PROPRIOS = 'proprios';
const RECEITAS = [['hidrologia-e-clima', 'Hidrologia e clima'], ['hidrologia', 'Só hidrologia'], ['clima', 'Só clima']];
const PESOS = [['0', 'Fora'], ['0.5', 'Metade'], ['1', 'Normal'], ['2', 'Dobro'], ['3', 'Triplo']];
const PESO_DITO = { 0.5: 'com metade do peso', 2: 'com o dobro do peso', 3: 'com o triplo do peso' };
const LOCAIS = ['SIN', ...SUBS], PADRAO_DO_MAR = 'mar.padrao';
const mediana = (v) => { const o = [...v].sort((a, b) => a - b), m = o.length >> 1; return o.length % 2 ? o[m] : (o[m - 1] + o[m]) / 2; };
const lista = (v) => (v.length < 2 ? v.join('') : `${v.slice(0, -1).join(', ')} e ${v.at(-1)}`);
/** 1: melhor que a mediana de todos os anos; -1: pior; 0: a margem, como aparece na tela, inclui o zero. */
const veredito = (p) => (Math.round(p.de) > 0 ? 1 : Math.round(p.ate) < 0 ? -1 : 0);
const mesDe = (p) => MESES[+p.slice(5) - 1];

export default async function similares(params) {
  let meses = [3, 6, 12, 24].includes(+params.meses) ? +params.meses : JANELA, dim = NOMES[params.sub] ? params.sub : 'SIN', pesos = null;
  let receita = RECEITAS.some(([id]) => id === params.receita) ? params.receita : RECEITAS[0][0];
  try { pesos = JSON.parse(params.pesos || 'null'); } catch { /* endereço editado à mão */ }
  if (estatico || !pesos || typeof pesos !== 'object') pesos = null;
  let r = null;
  const cores = new Map(); // ano escolhido -> cor, sem trocar a cor dos que ficam
  const guardar = () => gravar({ meses: meses === JANELA ? '' : meses, sub: dim, receita: pesos || receita === RECEITAS[0][0] ? '' : receita, pesos: pesos ? JSON.stringify(pesos) : '' });
  const alvo = h('div'), alvoMar = h('div'), filtros = h('div', { class: 'filtros', style: { 'margin-top': '16px' } });
  const buscar = async () => { r = meses !== JANELA || pesos ? await consulta('similares', { meses, receita, pesos: JSON.stringify(pesos || {}) }) : await dados(`similares/${receita}`); };
  const escolher = (ano) => {
    if (cores.has(ano)) cores.delete(ano);
    else { const livre = CORES.find((c) => ![...cores.values()].includes(c)); if (livre) cores.set(ano, livre); }
  };

  function prova(nomeDim) {
    const p = r.prova[dim];
    if (!p) return null;
    const v = veredito(p), leitura = v > 0 ? `ganho de ${num(p.ganho)}%, com margem de ${num(p.de)}% a ${num(p.ate)}%.` : v < 0 ? `pior em ${num(-p.ganho)}%, então aqui vale mais a mediana de todos os anos.` : 'a diferença cabe na margem de erro, então os anos similares não ajudam aqui.';
    return h('p', { class: 'tese' }, `Teste no histórico: partindo de cada mês desde ${r.desde}, os ${r.vizinhos} anos mais similares erraram a ENA ${nomeDim} dos três meses seguintes por ${num(p.erro, 1)} pontos da MLT, em média. A mediana de todos os anos errou por ${num(p.erro_todos, 1)}: ${leitura}`);
  }

  function corpo() {
    const t = r.trajetorias, atual = +r.referencia.slice(0, 4), linhas = t.dims[dim], fim = r.janela.length - 1;
    const nomes = Object.fromEntries(r.fatores.map((f) => [f.serie, f.curto])), series = r.fatores.map((f) => f.serie).filter((s) => r.pesos[s] > 0);
    const prox = [1, 2, 3].map((i) => mesDe(t.eixo[fim + i])), intervalo = `${prox[0]} a ${prox[2]}`, nomeDim = dim === 'SIN' ? 'do SIN' : `do ${NOMES[dim]}`;
    const seguinte = (a) => linhas[a.ano].seguinte, enas = (v) => v.map((a) => seguinte(a)?.ena).filter((x) => x != null);
    const perto = r.anos.filter(seguinte).slice(0, r.vizinhos), deles = enas(perto), ears = perto.map((a) => seguinte(a).ear).filter((x) => x != null);
    const figura = (campo, titulo, unidade) => grafico({
      titulo, ref: campo === 'ena' ? 'ena.longa' : 'ear.subsistema', sub: `${unidade}. À direita da linha, o que veio depois em cada ano.${campo === 'ear' ? ' Publicada desde 2000.' : ''}`, unidade, casas: campo === 'ear' ? 1 : 0, tipoX: 'cat', x: t.eixo.map((_, i) => i), nomeX: 'Mês', altura: 280, zero: true,
      rotulos: t.eixo.map(mesDe), fonte: `ONS, cálculo da central${campo === 'ena' ? '; até 1999, ENA estimada pela vazão natural' : ''}`, marcas: [{ x: fim, nome: `até ${data(r.referencia).slice(0, 5)}` }],
      refs: campo === 'ena' ? [{ nome: 'MLT', valor: 100 }] : [],
      series: [{ nome: String(atual), v: linhas[atual][campo], cor: 'var(--agua)', largura: 3 }, ...[...cores].sort((a, b) => a[0] - b[0]).filter(([a]) => linhas[a][campo].some((v) => v != null)).map(([a, cor]) => ({ nome: String(a), v: linhas[a][campo], cor, rotulo: true }))],
    });
    const n2 = (id, nome, valor, extra) => ({ id, nome, tipo: 'numero', valor, ...extra }), depois = `O que veio depois, ${CURTOS[dim]}`;
    return [
      deles.length ? h('p', { class: 'tese' }, h('strong', {}, `Nos ${deles.length} anos mais similares, a ENA ${nomeDim} de ${intervalo} teve mediana de ${num(mediana(deles))}% da MLT, indo de ${num(Math.min(...deles))}% a ${num(Math.max(...deles))}%.`),
        ` Em todos os anos desde ${r.desde}, a mediana é ${num(t.medianas[dim])}%.`, ears.length > 1 ? ` A EAR variou de ${sinal(Math.min(...ears), 1)} a ${sinal(Math.max(...ears), 1)} p.p. nos ${ears.length} deles que têm o dado.` : '', ' É histórico, não previsão.') : null,
      prova(nomeDim),
      h('div', { class: 'grade' }, figura('ena', `ENA ${nomeDim} por mês`, '% da MLT'), figura('ear', `EAR ${nomeDim} no fim do mês`, '% do máximo'),
        h('div', { class: 'largo' }, tabela({
          linhas: r.anos, altura: '520px', ordem: { id: 'distancia', desc: false }, nome: 'Anos de similaridade', ref: ['ena.longa', 'ear.subsistema', 'clima.roni', 'mar'], escolhida: (l) => cores.has(l.ano),
          nota: 'Distância em desvios-padrão do próprio mês: 0 é igual; 1 é, em média, um desvio de diferença. Clique em um ano para pôr ou tirar do gráfico, até quatro. Até 1999, ENA estimada.',
          aoClicar: (l) => { escolher(l.ano); desenhar(); },
          colunas: [{ id: 'ano', nome: 'Ano', tipo: 'numero', ver: (l) => [cores.has(l.ano) ? h('i', { class: 'chave', style: { '--cor': cores.get(l.ano), display: 'inline-block', 'vertical-align': 'middle', 'margin-right': '6px' } }) : null, String(l.ano)] },
            n2('distancia', 'Distância', (l) => l.distancia, { casas: 2 }), ...series.map((s) => n2(s, nomes[s], (l) => l.partes[s], { casas: 2, grupo: 'Distância por fator' })),
            n2('ena3', `ENA ${intervalo}, % MLT`, (l) => seguinte(l)?.ena, { casas: 0, grupo: depois }), n2('ear3', 'EAR em três meses, p.p.', (l) => seguinte(l)?.ear, { casas: 1, sinal: true, grupo: depois })],
        })), r.chuva ? h('div', { class: 'largo' }, chuva()) : null),
    ];
  }

  /** A chuva que cada ano similar teve no trimestre seguinte, ao lado da prevista agora. */
  function chuva() {
    const c = r.chuva, anos = r.anos.filter((a) => c.anos[a.ano]).slice(0, r.vizinhos).map((a) => a.ano), t = r.trajetorias.eixo, fim = r.janela.length;
    if (anos.length < 2) return null;
    const p = prevista?.trimestre[0] === t[fim] ? prevista : null, conjuntos = ['nmme', 'europeus'].filter((k) => p?.bacias.some((b) => b.trimestre[k] != null));
    const colunas = [...anos.map((a) => [String(a), (i) => c.anos[a][i], String(a).slice(2)]), ['mediana', (i) => mediana(anos.map((a) => c.anos[a][i])), 'md'],
      ...conjuntos.map((k) => [k === 'nmme' ? 'NMME' : 'europeus', (i) => p.bacias.find((b) => b.id === c.bacias[i].id)?.trimestre[k], k === 'nmme' ? 'N' : 'E'])];
    const quando = `${mesDe(t[fim])} a ${mesDe(t[fim + 2])}`;
    return matriz({
      ref: ['chuva.bacia', ...conjuntos], titulo: `Chuva de ${quando} nos ${anos.length} anos mais similares${conjuntos.length ? ' e a prevista agora' : ''}`, sub: 'Em % da média de 1991 a 2020, por bacia. Os anos estão em ordem de similaridade.', nomeLinhas: 'Bacia', casas: 0, alt: 24,
      linhas: c.bacias.map((b) => `${b.nome} (${CURTOS[b.subsistema]})`), colunas: colunas.map((x) => x[0]), curtas: colunas.map((x) => x[2]), divisa: conjuntos.length ? anos.length + 1 : null, classes: CHUVA_PCT.itens,
      fonte: `${FONTE_CHUVA}${conjuntos.length ? `, ${FONTE_PREVISAO}` : ''}; contornos do IBGE; cálculo da central`,
      nota: conjuntos.length ? `A previsão é a média de muitos modelos e varia menos que um ano de verdade: compare o lado de cada bacia, não o tamanho.${conjuntos.includes('europeus') ? ' A dos europeus é contra a média de 1993 a 2016.' : ''}` : null,
      tituloCelula: (i, j) => `${c.bacias[i].nome}, ${j < anos.length ? `${quando} depois de ${anos[j]}` : colunas[j][0]}`,
      celula: (i, j) => { const v = colunas[j][1](i); if (v == null) return null; const k = CHUVA_PCT.itens[classeDe(CHUVA_PCT, v)]; return { valor: v, cor: k.cor, tinta: k.tinta, texto: num(v), dica: [[`${num(v)}%`, 'da média']] }; },
    });
  }

  /** O mapa do mar de agora e o de cada ano escolhido, como a conta os vê. */
  async function mar() {
    const f = r.fatores.find((x) => x.serie === PADRAO_DO_MAR);
    if (!f || f.velho || !(r.pesos[PADRAO_DO_MAR] > 0)) return null;
    const [campo, contornos] = await Promise.all([campoDe('mapa/mar'), dados('mapa/contornos')]);
    const ate = contar(f.ate), atual = Math.floor(ate / 12), meses = Array.from({ length: ate - contar(f.de) + 1 }, (_, i) => contar(f.de) + i), mapaDe = semAquecimento(campo, meses);
    const escolhidos = r.anos.filter((a) => cores.has(a.ano));
    return secao('O mar de agora e o dos anos escolhidos', null, h('div', { style: { 'margin-top': '8px' } }, mapas({
      titulo: `Temperatura do mar de ${mesDe(f.de)} a ${mesDe(f.ate)}`, sub: ['Diferença para a média em °C, já sem o aquecimento de cada ponto ao longo dos anos: é assim que a conta compara.', soNaPagina(' Clique nos anos da tabela para trocar os mapas.')],
      cores: MAR, area: AREA_PARECIDOS, campo, contornos, unidade: '°C', casas: 1, medida: 'Diferença', colunas: 2, ref: 'mar', fonte: 'NOAA, ERSST v5 em grade de 4°, pelo monitor de teleconexões; cálculo da central',
      itens: [{ titulo: `${atual}, agora`, valores: mapaDe(0) }, ...escolhidos.map((a) => ({ titulo: `${a.ano}, distância ${num(a.partes[PADRAO_DO_MAR], 2)}`, valores: mapaDe(atual - a.ano) }))],
      nota: 'Distância do mar: 0 é mapa igual ao de agora; 1,41 é mapa sem relação com ele.',
    })));
  }

  /** Ganho de cada receita sobre a mediana de todos os anos, por subsistema. */
  const comparacao = () => tabela({
    semOrdem: true, nome: 'Receitas no histórico', ref: 'ena.longa', escolhida: (l) => l.id === (r.receita || PROPRIOS), linhas: [...RECEITAS.filter(([id]) => r.provas[id]).map(([id, nome]) => ({ id, nome, p: r.provas[id] })), ...(r.receita ? [] : [{ id: PROPRIOS, nome: 'Pesos próprios', p: r.prova }])],
    nota: `Redução do erro, em %, contra usar a mediana de todos os anos. Entre parênteses, a margem de 90%. Cinza: a margem inclui o zero. Janela de ${meses} meses${r.prova.SIN ? `, ${num(r.prova.SIN.casos)} casos em ${r.prova.SIN.anos} anos` : ''}.${r.receita ? '' : ' Ganho achado por tentativa engana: veja se ele se repete com outra janela e com pesos vizinhos.'}`,
    colunas: [{ id: 'nome', nome: 'Receita', tipo: 'texto' }, ...LOCAIS.map((d) => ({ id: d, nome: CURTOS[d], tipo: 'numero', casas: 0, valor: (l) => l.p[d]?.ganho,
      ver: (l) => { const p = l.p[d], certo = p && veredito(p); return p ? h('span', { class: certo ? null : 'fino' }, certo ? h('strong', {}, sinal(p.ganho)) : sinal(p.ganho), ` (${sinal(p.de)} a ${sinal(p.ate)})`) : '–'; } }))],
  });
  const quadroReceitas = h('div'), contas = h('p', { class: 'fino tese' });
  function explicar() {
    const usa = (f) => r.pesos[f.serie] > 0, vivos = r.fatores.filter((f) => !f.velho), janela = (f) => `${mesDe(f.de)} a ${mesDe(f.ate)}`, outros = new Map();
    for (const f of vivos) if (!usa(f)) outros.set(janela(f), [...(outros.get(janela(f)) || []), f.curto]);
    const nesta = vivos.filter(usa).map((f) => { const p = r.pesos[f.serie]; return `${f.curto} (${janela(f)}${p === 1 ? '' : `, ${PESO_DITO[p] || `com peso ${num(p, 1)}`}`})`; });
    const velhos = r.fatores.filter((f) => f.velho && (usa(f) || !estatico)).map((f) => f.curto), tarde = r.fatores.filter((f) => f.inicio > r.desde).sort((a, b) => a.inicio - b.inicio).map((f) => `${f.curto} desde ${f.inicio}`);
    contas.replaceChildren(`Cada fator é comparado com o mesmo mês de cada ano desde ${r.desde} e dividido pelo desvio-padrão desse mês. A comparação escolhida usa os últimos ${meses} meses publicados: ${lista(nesta)}. `,
      vivos.some((f) => f.serie === PADRAO_DO_MAR && usa(f)) ? 'O padrão do mar é a exceção: em vez de um número, compara o mapa inteiro do Pacífico e do Atlântico entre 30°S e 30°N, sem a tendência, pela correlação entre os mapas. ' : '',
      'O peso de cada fator se divide entre os seus locais. O mês corrente usa, em todos os anos, só os dias já publicados. ', velhos.length ? `Sem dado recente, fora da conta: ${lista(velhos)}. ` : '',
      estatico || !outros.size ? '' : `Pesos próprios também oferece ${[...outros].map(([k, v]) => `${lista(v)} (${k})`).join('; ')}. `,
      estatico || !tarde.length ? '' : `Com peso alto, um fator que começa tarde tira da conta os anos anteriores: ${lista(tarde)}. `,
      estatico ? '' : 'Para acrescentar chuva, temperatura ou outro índice, ponha um CSV na pasta externos/ com "fator": true; o peso dele aparece em Pesos próprios.');
    quadroReceitas.replaceChildren(comparacao());
  }
  const desenhar = () => { trocar(alvoMar, mar); return trocar(alvo, async () => corpo()); };
  const recalcular = () => { guardar(); return trocar(alvo, async () => { try { await buscar(); } catch (e) { alvoMar.replaceChildren(); throw e; } cores.clear(); r.anos.slice(0, 3).forEach((a) => escolher(a.ano)); explicar(); trocar(alvoMar, mar); return corpo(); }); };

  function montarFiltros() {
    filtros.replaceChildren(...[
      segmentos({ rotulo: 'Subsistema', valor: dim, opcoes: LOCAIS.map((q) => [q, CURTOS[q]]), aoMudar: (v) => { dim = v; guardar(); desenhar(); } }),
      segmentos({ rotulo: 'Comparar por', valor: pesos ? PROPRIOS : receita, opcoes: [...RECEITAS, ...(estatico ? [] : [[PROPRIOS, 'Pesos próprios']])], aoMudar: (v) => {
        if (v === PROPRIOS) pesos = { ...r.pesos }; else { pesos = null; receita = v; }
        montarFiltros(); recalcular();
      } }),
      segmentos({ rotulo: 'Meses comparados', valor: meses, opcoes: [3, 6, 12, 24].map((n) => [n, String(n)]), aoMudar: (v) => { meses = v; recalcular(); } }),
      pesos ? h('div', { class: 'quebra' }) : null,
      ...(pesos ? r.fatores.map((f) => seletor({ rotulo: `Peso: ${f.curto}`, valor: String(pesos[f.serie] ?? 0), opcoes: PESOS, aoMudar: (v) => { pesos = { ...pesos, [f.serie]: +v }; recalcular(); } })) : []),
    ].filter(Boolean));
  }

  // Fora de trocar(): sem dados, quem explica é a casca da página.
  const [prevista] = await Promise.all([previsao(), buscar()]);
  r.anos.slice(0, 3).forEach((a) => escolher(a.ano));
  guardar();
  montarFiltros();
  explicar();
  await desenhar();
  const m0 = r.janela[0], m1 = r.janela.at(-1);
  return [
    cabeca('Anos de similaridade', `Quais anos mais se parecem com ${MESES_LONGOS[+m0.slice(5) - 1]} a ${MESES_LONGOS[+m1.slice(5) - 1]} de ${m1.slice(0, 4)}, e o que veio depois deles.`, ['ena.longa', 'ear.subsistema', 'clima.roni', 'mar']), filtros, alvo, alvoMar,
    secao('Qual receita acertou mais no histórico', 'A mesma conta, repetida para cada mês do passado como se fosse o atual.', quadroReceitas),
    secao('Como a conta é feita', null, contas),
  ];
}

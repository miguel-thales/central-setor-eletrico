// Chuva nos próximos 15 dias: por bacia e semana operativa, o que muda de uma rodada para outra, mapas, dia a dia, AAO e MJO.
import { h, s, dados, num, sinal, dia, ms, segmentos, cabeca, tabela, trocar, secao, aviso, soNaPagina } from '../nucleo.js';
import { grafico, matriz, moldura, area, mostrarDica, esconderDica } from '../graficos.js';
import { mapas, abrir, classeDe, AMERICA, CHUVA_DIA, CHUVA_PCT, CHUVA_SOMA } from '../mapas.js';
import { CC_BY, NMME, comSubsistema, creditoChirps, fatos, fora, notas, opcional, previsao } from '../clima/comum.js';

// Medido uma vez, em 101 rodadas (dezembro de 2024 a março de 2025 e novembro de 2025 a novembro de 2026), contra a chuva do CPTEC e com a média
// de cada modelo refeita sem o período testado. O acerto em %, e de quantos casos, nos dias 1 a 7 e nos dias 8 a 14.
const ACERTO = [
  ['Os dois em até 80%', [96, 335], [91, 204]], ['Só um em até 80%', [74, 134], [80, 213]],
  ['Os dois em 120% ou mais', [86, 246], [76, 227]], ['Só um em 120% ou mais', [62, 163], [48, 220]],
];
const NOMES = { gefs: 'GEFS', ecmwf: 'ECMWF' }, FONTES = { gefs: 'NOAA (GEFS)', ecmwf: 'ECMWF' }, SEMANA = ['domingo', 'segunda', 'terça', 'quarta', 'quinta', 'sexta', 'sábado'];
const refDe = (modelos) => modelos.map((m) => `chuva.${m}`); // a rodada das 00Z de cada modelo
const periodo = (j) => `${dia(j.inicio)} a ${dia(j.fim)}`, tamanho = (j) => (j.dias === 7 ? 'semana operativa' : `${j.dias} dias`);
const fonte = (modelos) => `${modelos.map((m) => FONTES[m]).join(' e ')}, média com CHIRPS v3; contornos do IBGE; cálculo da central`;

/** Célula em % da média do modelo. Onde a média é de menos de 1 mm por dia, a % diz pouco e fica sem cor. `k`: qual rodada; -1 é a mais nova. */
function celula(q, j, modelo, b, k = -1) {
  const dela = j.modelos[modelo], v = (campo) => dela[campo]?.[b].at(k), mm = v('mm'), media = v('media');
  if (mm == null) return null;
  const pct = (100 * mm) / media, seco = media < q.seca_dia * j.dias, c = CHUVA_PCT.itens[classeDe(CHUVA_PCT, Math.round(pct))];
  return { valor: pct, texto: num(pct), cor: seco ? 'transparent' : c.cor, tinta: seco ? 'var(--tinta3)' : c.tinta,
    dica: [[`${num(pct)}%`, `da média do ${NOMES[modelo]}`], [`${num(mm)} mm`, 'previstos'], [`${num(media)} mm`, 'média do modelo'], ...(v('p10') == null ? [] : [[`${num(v('p10'))} a ${num(v('p90'))} mm`, 'oito em cada dez cenários']]), [dia(dela.rodadas.at(k)), 'rodada']] };
}

function panorama(q) {
  const colunas = q.janelas.flatMap((j) => Object.keys(j.modelos).map((m) => ({ j, m }))), modelos = Object.keys(q.rodadas);
  return matriz({
    titulo: 'Chuva por semana operativa, em % da média de cada modelo', ref: refDe(modelos), sub: `Média na área de cada bacia. Rodada das 00Z de ${modelos.map((m) => `${dia(q.rodadas[m][0])} (${NOMES[m]})`).join(' e ')}. O último par soma os ${q.janelas.at(-1).dias} dias.`,
    linhas: q.bacias.map(comSubsistema), colunas: colunas.map((c) => NOMES[c.m]), curtas: colunas.map((c) => NOMES[c.m][0]), completas: colunas.map((c) => `${periodo(c.j)}, ${NOMES[c.m]}`), nomeLinhas: 'Bacia', alt: 24, classes: CHUVA_PCT.itens,
    grupos: q.janelas.map((j) => ({ nome: periodo(j), sub: tamanho(j), n: Object.keys(j.modelos).length })).filter((g) => g.n), fonte: fonte(modelos),
    nota: ['Cada modelo contra a média dele mesmo para a época. Onde ela é menor que 1 mm por dia, a % diz pouco e fica sem cor.', soNaPagina(' O acerto está em “Quanto confiar”, mais abaixo.')],
    tituloCelula: (i, k) => `${q.bacias[i].nome}, ${periodo(colunas[k].j)}`, celula: (i, k) => celula(q, colunas[k].j, colunas[k].m, q.bacias[i].id),
  });
}

function porBacia(q, j) {
  const n = (id, nome, valor, grupo, extra) => ({ id, nome, tipo: 'numero', casas: 0, valor, grupo, ...extra });
  return tabela({
    nome: `Chuva de ${periodo(j)} por bacia`, semOrdem: true, ref: refDe(Object.keys(j.modelos)), linhas: q.bacias, nota: `Fonte: ${fonte(Object.keys(j.modelos))}.`,
    colunas: [{ id: 'nome', nome: 'Bacia', tipo: 'texto', valor: comSubsistema }, ...Object.entries(j.modelos).flatMap(([m, d]) => {
      const v = (campo, k = -1) => (b) => d[campo][b.id].at(k), g = `${NOMES[m]}, rodada de ${dia(d.rodadas.at(-1))}`;
      return [n(`${m}mm`, 'Previsto, mm', v('mm'), g, { ver: (b) => h('strong', {}, num(v('mm')(b))) }), n(`${m}media`, 'Média, mm', v('media'), g), n(`${m}pct`, '% da média', (b) => (100 * v('mm')(b)) / v('media')(b), g),
        d.p10 && { id: `${m}faixa`, nome: '8 em 10 cenários, mm', tipo: 'texto', grupo: g, valor: (b) => `${num(v('p10')(b))} a ${num(v('p90')(b))}` },
        d.rodadas.length > 1 && n(`${m}dif`, `Desde ${dia(d.rodadas.at(-2))}, mm`, (b) => Math.round(v('mm')(b)) - Math.round(v('mm', -2)(b)), g, { sinal: true })]; // dos números mostrados, para a conta fechar na tela
    })].filter(Boolean),
  });
}

function evolucao(q, j) {
  const colunas = Object.entries(j.modelos).flatMap(([m, d]) => d.rodadas.map((r, k) => ({ m, r, k })));
  if (colunas.length <= Object.keys(j.modelos).length) return null; // uma rodada só não mostra evolução
  return matriz({
    titulo: `Como a previsão para ${periodo(j)} vem mudando`, ref: refDe(Object.keys(j.modelos)), sub: 'Em % da média de cada modelo, da rodada mais velha para a mais nova. Só entram as que alcançam o período inteiro.', linhas: q.bacias.map(comSubsistema),
    colunas: colunas.map((c) => dia(c.r)), curtas: colunas.map((c) => dia(c.r).slice(0, 2)), completas: colunas.map((c) => `${NOMES[c.m]} de ${dia(c.r)}`), nomeLinhas: 'Bacia', alt: 24, classes: CHUVA_PCT.itens,
    grupos: Object.entries(j.modelos).map(([m, d]) => ({ nome: NOMES[m], n: d.rodadas.length })), fonte: fonte(Object.keys(j.modelos)),
    tituloCelula: (i, k) => `${q.bacias[i].nome}, ${NOMES[colunas[k].m]} de ${dia(colunas[k].r)}`, celula: (i, k) => celula(q, j, colunas[k].m, q.bacias[i].id, colunas[k].k),
  });
}

async function onde(q, k, medida) {
  const [t, contornos] = await Promise.all([dados('mapa/quinzena'), dados('mapa/contornos')]), j = q.janelas[k], pct = medida === 'pct';
  const itens = Object.entries(t.modelos).filter(([m]) => j.modelos[m]).map(([m, c]) => {
    // No arquivo cada "mês" é um período, com a sua escala.
    const campos = { mm: abrir({ ...t.grade, ...c.mm }), media: abrir({ ...t.grade, ...c.media }) }, v = (nome, i) => campos[nome].valor(campos[nome].inicio + k, i) * c[nome].escala[k];
    const seco = (i) => v('media', i) < q.seca_dia * j.dias, daMedia = (i) => (100 * v('mm', i)) / v('media', i);
    return { titulo: `${NOMES[m]}, rodada ${dia(q.rodadas[m][0])} 00Z`, campo: campos.mm, valores: Array.from({ length: campos.mm.n }, (_, i) => (!pct ? v('mm', i) : seco(i) ? null : daMedia(i))),
      extra: (i) => [pct ? [`${num(v('mm', i))} mm`, 'previstos'] : seco(i) ? null : [`${num(daMedia(i))}%`, 'da média'], [`${num(v('media', i))} mm`, 'média do modelo']].filter(Boolean) };
  });
  return itens.length ? mapas({
    titulo: `Onde deve chover de ${periodo(j)}`, sub: `${pct ? 'Em % da média de cada modelo. Sem cor onde ela é menor que 1 mm por dia.' : `Soma dos ${j.dias} dias, em mm, como cada modelo publica.`} Linha forte: bacias; linha fina: estados.`,
    cores: pct ? CHUVA_PCT : CHUVA_SOMA, area: AMERICA, contornos, bacias: true, unidade: pct ? '%' : 'mm', casas: 0, sinal: false, medida: pct ? '% da média' : 'Chuva', itens, ref: refDe(Object.keys(t.modelos)), fonte: fonte(Object.keys(t.modelos)),
  }) : null;
}

function diaADia(q) {
  const d = q.diario, previsto = (i) => d.origem[i] != null, grupos = [];
  d.dias.forEach((x, i) => {
    if (!i || previsto(i) !== previsto(i - 1) || (previsto(i) && new Date(ms(x)).getUTCDay() === 6)) grupos.push({ inicio: x, n: 0, previsto: previsto(i) });
    Object.assign(grupos.at(-1), { fim: x, n: grupos.at(-1).n + 1 });
  });
  return matriz({
    titulo: 'Dia a dia: o que choveu e o que o GEFS prevê, em mm', ref: ['chuva.gefs', 'chuva.observada'], sub: 'Média na área de cada bacia. O dia vai das 9h da véspera às 9h, em Brasília, como nos pluviômetros.', linhas: q.bacias.map(comSubsistema), colunas: d.dias.map(dia), curtas: d.dias.map((x) => dia(x).slice(0, 2)),
    grupos: grupos.map((g) => ({ nome: g.previsto ? periodo(g) : 'observado', sub: g.previsto ? 'previsto' : null, n: g.n })), nomeLinhas: 'Bacia', alt: 24, casas: 1, classes: CHUVA_DIA.itens,
    fonte: 'NOAA, análise de pluviômetros (CPC) e GEFS; contornos do IBGE; cálculo da central', nota: 'O GEFS chove mais do que os pluviômetros medem: os dias previstos tendem a parecer mais molhados que os observados.',
    tituloCelula: (i, k) => `${q.bacias[i].nome}, ${SEMANA[new Date(ms(d.dias[k])).getUTCDay()]}, ${dia(d.dias[k])}`,
    celula: (i, k) => {
      const b = q.bacias[i].id, v = d.mm[b][k];
      if (v == null) return null;
      const c = CHUVA_DIA.itens[classeDe(CHUVA_DIA, v)];
      return { valor: v, texto: num(v), cor: c.cor, tinta: c.tinta, dica: [[`${num(v, 1)} mm`, previsto(k) ? 'previstos' : 'observados'], ...(previsto(k) ? [[`${num(d.media[b][k], 1)} mm`, 'média do GEFS para o dia'], [dia(d.origem[k]), 'rodada']] : [])] };
    },
  });
}

function antartica(a) {
  const n = a.obs.length, x = [...a.obs_dias, ...a.dias].map(ms), vazio = (k) => new Array(k).fill(null), ultimo = a.obs[n - 1];
  const emenda = (v) => [...vazio(n - 1), ultimo, ...v]; // a previsão parte da última observação
  return grafico({
    titulo: 'Oscilação Antártica, dia a dia', ref: 'aao', sub: 'Índice em desvios-padrão. Negativo costuma favorecer frentes e chuva no Sul do Brasil.', unidade: 'desvios', casas: 1, altura: 300, zero: true, x, fonte: `NOAA, observado e GEFS de ${dia(a.rodada)}, pelo monitor de teleconexões`,
    series: [{ nome: 'Observada', v: [...a.obs, ...vazio(a.dias.length)], cor: 'var(--agua)' }, { nome: 'Média do GEFS', v: emenda(a.media), cor: NMME.cor, traco: true }],
    faixa: { nome: 'Oito em cada dez membros', min: emenda(a.p10), max: emenda(a.p90), cor: NMME.cor }, marcas: [{ x: ms(a.obs_dias[n - 1]), nome: 'previsão', lado: 'dir' }],
  });
}

/** Diagrama de fases da MJO: longe do centro é forte; o ângulo diz onde está a convecção. */
function madden(j) {
  const LADO = 300, FASES = [['1', -157.5], ['2', -112.5], ['3', -67.5], ['4', -22.5], ['5', 22.5], ['6', 67.5], ['7', 112.5], ['8', 157.5]];
  const REGIOES = [['África e Oeste', 180], ['Índico', -90], ['Indonésia', 0], ['Pacífico Oeste', 90]], n = j.x.length;
  const max = Math.max(2.5, ...j.amp) * 1.08;
  const desenhar = (larg) => {
    const c = larg / 2, meio = LADO / 2, k = (meio - 16) / max, px = (v) => c + v * k, py = (v) => meio - v * k;
    const svg = s('svg', { viewBox: `0 0 ${larg} ${LADO}`, height: LADO, role: 'img', tabindex: 0, 'aria-label': `Diagrama da MJO nos últimos ${n} dias. Use as setas para ler os dias.` });
    for (const g of [0, 45, 90, 135]) { const a = (g * Math.PI) / 180, [dx, dy] = [Math.cos(a), Math.sin(a)]; for (const l of [1, -1]) svg.append(s('line', { x1: px(l * dx), y1: py(l * dy), x2: px(l * max * dx), y2: py(l * max * dy), stroke: 'var(--grade)' })); }
    // "fraca" fica no lugar do círculo por onde a linha menos passa.
    const vaga = [0, -0.7, 0.7].map((v) => [v, Math.min(...j.x.map((x, i) => Math.hypot(x / 2, j.y[i] - v)))]).sort((a, b) => b[1] - a[1])[0][0];
    svg.append(s('circle', { cx: c, cy: meio, r: k, fill: 'var(--leve)', stroke: 'var(--eixo)' }), s('text', { x: c, y: py(vaga) + 4, 'text-anchor': 'middle' }, 'fraca'));
    for (const [nome, g] of FASES) { const a = (g * Math.PI) / 180; svg.append(s('text', { x: px(max * 0.9 * Math.cos(a)), y: py(max * 0.9 * Math.sin(a)) + 4, 'text-anchor': 'middle', class: 'rotulo' }, nome)); }
    // Em tela estreita os nomes dos lados não cabem para fora: vão para a borda, acima da linha.
    const cabe = c - meio > 75;
    for (const [nome, g] of REGIOES) {
      const a = (g * Math.PI) / 180, lado = g === 0 || g === 180, esq = g === 180;
      svg.append(s('text', { x: !lado ? c : cabe ? px(max * 1.04 * Math.cos(a)) : esq ? 0 : larg, y: lado ? meio + (cabe ? 4 : -6) : py(max * 0.99 * Math.sin(a)) + 4, 'text-anchor': !lado ? 'middle' : esq === cabe ? 'end' : 'start', stroke: 'var(--quadro)', 'stroke-width': 3, 'paint-order': 'stroke' }, nome));
    }
    svg.append(s('path', { d: j.x.map((x, i) => `${i ? 'L' : 'M'}${px(x).toFixed(1)} ${py(j.y[i]).toFixed(1)}`).join(''), fill: 'none', stroke: 'var(--agua)', 'stroke-width': 2, 'stroke-linejoin': 'round' }));
    j.x.forEach((x, i) => { if ((n - 1 - i) % 10 === 0 && i < n - 1) svg.append(s('circle', { cx: px(x), cy: py(j.y[i]), r: 3, fill: 'var(--quadro)', stroke: 'var(--agua)', 'stroke-width': 1.5 }), s('text', { x: px(x) + (x < 0 ? -7 : 7), y: py(j.y[i]) + (j.y[i] < 0 ? 14 : -6), 'text-anchor': x < 0 ? 'end' : 'start', stroke: 'var(--quadro)', 'stroke-width': 3, 'paint-order': 'stroke' }, dia(j.dias[i]))); });
    svg.append(s('circle', { cx: px(j.x[n - 1]), cy: py(j.y[n - 1]), r: 5, fill: 'var(--agua)', stroke: 'var(--quadro)', 'stroke-width': 2 }), s('text', { x: px(j.x[n - 1]) + 9, y: py(j.y[n - 1]) + 4, class: 'rotulo', stroke: 'var(--quadro)', 'stroke-width': 3, 'paint-order': 'stroke' }, dia(j.dias[n - 1])));
    const ponto = s('circle', { r: 5, fill: 'none', stroke: 'var(--tinta)', 'stroke-width': 2, visibility: 'hidden' });
    svg.append(ponto);
    let foco = n - 1;
    const ler = (i, cx, cy) => {
      foco = i; ponto.setAttribute('cx', px(j.x[i])); ponto.setAttribute('cy', py(j.y[i])); ponto.setAttribute('visibility', 'visible');
      const r = svg.getBoundingClientRect(), fase = (Math.floor(((Math.atan2(j.y[i], j.x[i]) * 180) / Math.PI + 180) / 45) % 8) + 1;
      mostrarDica(dia(j.dias[i]), [[num(j.amp[i], 1), 'amplitude', 'var(--agua)', 'cheia'], [String(fase), j.amp[i] >= 1 ? 'fase' : 'fase, mas fraca']], cx ?? r.left + px(j.x[i]), cy ?? r.top + py(j.y[i]));
    };
    const sair = () => { ponto.setAttribute('visibility', 'hidden'); esconderDica(); };
    svg.addEventListener('pointermove', (e) => {
      const r = svg.getBoundingClientRect(), mx = ((e.clientX - r.left) * larg) / r.width, my = ((e.clientY - r.top) * larg) / r.width;
      const d = j.x.map((x, i) => Math.hypot(px(x) - mx, py(j.y[i]) - my)), i = d.indexOf(Math.min(...d));
      if (d[i] < 30) ler(i, e.clientX, e.clientY); else sair();
    });
    svg.addEventListener('pointerleave', sair); svg.addEventListener('blur', sair);
    svg.addEventListener('keydown', (e) => { const p = { ArrowLeft: -1, ArrowRight: 1 }[e.key]; if (e.key === 'Escape') sair(); if (p) { e.preventDefault(); ler(Math.max(0, Math.min(n - 1, foco + p))); } });
    return svg;
  };
  return moldura({
    titulo: 'MJO: onda de chuva dos trópicos', ref: 'mjo', sub: `Últimos ${n} dias. Fora do círculo a onda está ativa; o número é a fase.`, fonte: 'NOAA, ROMI, pelo monitor de teleconexões', desenho: area(desenhar),
    pegar: () => [[['Data', 'data'], ['Eixo x', 'numero', 2], ['Eixo y', 'numero', 2], ['Amplitude', 'numero', 2]], j.dias.map((d, i) => [d, j.x[i], j.y[i], j.amp[i]])],
  });
}

function confianca(q) {
  const j = q.janelas[q.principal], ordem = (d) => Math.round((Date.parse(d) - Date.parse(q.rodada)) / 864e5);
  const coluna = (nome, k) => ({ id: `d${k}`, nome, tipo: 'numero', valor: (l) => l[k][0], ver: (l) => [h('strong', {}, `${l[k][0]}%`), ` de ${l[k][1]}`] });
  return secao('Quanto confiar', `Em quantos casos choveu do lado que GEFS e ECMWF apontavam: abaixo da média nas duas primeiras linhas, acima dela nas outras. O período de ${dia(j.inicio)} a ${dia(j.fim)} vai do dia ${ordem(j.inicio)} ao dia ${ordem(j.fim)} da rodada de ${dia(q.rodada)}.`, tabela({
    semOrdem: true, linhas: ACERTO, ref: [{ nome: 'GEFS e ECMWF, rodadas das 00Z', ate: '2026-11' }], colunas: [{ id: 'sinal', nome: 'Previsão, % da média', tipo: 'texto', valor: (l) => l[0] }, coluna('Dias 1 a 7', 1), coluna('Dias 8 a 14', 2)],
    nota: 'Um caso é uma bacia em uma rodada. São 101 rodadas, de dezembro de 2024 a março de 2025 e de novembro de 2025 a novembro de 2026, conferidas com a chuva do CPTEC. Sem previsão nenhuma, apostar em chuva abaixo da média acertaria 61% das vezes, e acima, 39%. Bacias vizinhas e rodadas seguidas veem a mesma chuva, então a amostra vale menos do que o número de casos sugere.',
  }));
}

const COMO_LER = [
  'A semana operativa vai de sábado a sexta. O dia da chuva vai das 9h da véspera às 9h, em Brasília.',
  'GEFS e ECMWF chovem mais do que os pluviômetros medem: nas rodadas conferidas, cerca de 30% a mais nos dias 1 a 7 e 45% a mais nos dias 8 a 14. Por isso a % compara cada modelo com a média dele mesmo para a época, tirada de rodadas passadas e da chuva observada (CHIRPS v3). Contra a média observada, quase tudo pareceria acima do normal.',
  'Os mm são os que o modelo publica, sem correção. Não os some à chuva observada.',
  ['A chuva observada é a análise de pluviômetros da NOAA. Ela soma de 10% a 15% menos que o MERGE, do INPE, que está em ', h('a', { href: '#chuva-observada' }, 'Chuva observada'), ', e tem poucos postos no Tocantins, no Teles Pires e no Xingu; por isso aparece só em mm.'],
  'O contorno das bacias no mapa é a área em que a média é medida. No Madeira, no São Francisco, no Uruguai e no Tocantins ela para perto de Santo Antônio, Sobradinho, Foz do Chapecó e Tucuruí: a chuva que cai dali até a foz não entra na conta.',
  'Isto é previsão de chuva, não de vazão: quanto dela vira ENA depende do solo e da chuva das semanas anteriores.',
];

function tela(q) {
  let k = q.principal, medida = 'mm';
  const alvo = h('div'), ondeChove = h('div'), modelos = Object.keys(q.rodadas);
  const mapa = () => trocar(ondeChove, async () => (await onde(q, k, medida)) || h('p', { class: 'vazio' }, 'Sem mapa para este período.')), desenhar = () => Promise.all([trocar(alvo, async () => h('div', { class: 'pilha' }, porBacia(q, q.janelas[k]), evolucao(q, q.janelas[k]))), mapa()]);
  return desenhar().then(() => [
    fatos(q.fatos), panorama(q),
    secao('Um período por vez', null, h('div', { class: 'filtros', style: { margin: '8px 0 12px' } },
      segmentos({ rotulo: 'Período', valor: k, opcoes: q.janelas.map((j, i) => [i, i === q.janelas.length - 1 ? `Os ${j.dias} dias` : periodo(j)]), aoMudar: (v) => { k = v; desenhar(); } })), alvo,
      h('div', { class: 'filtros', style: { margin: '20px 0 12px' } }, segmentos({ rotulo: 'Medida do mapa', valor: medida, opcoes: [['mm', 'mm'], ['pct', '% da média']], aoMudar: (v) => { medida = v; mapa(); } })), ondeChove),
    h('div', { style: { 'margin-top': '32px' } }, diaADia(q)), confianca(q),
  ]);
}

export default async function chuva() {
  const [q, p] = await Promise.all([opcional('quinzena'), previsao()]);
  if (!q && !p?.curto) return [cabeca('Chuva nos próximos 15 dias'), aviso('atencao', h('strong', {}, 'Ainda sem a previsão de 15 dias. '), 'Atualize a central para baixar.')];
  return [
    cabeca('Chuva nos próximos 15 dias', 'Por bacia e semana operativa, sempre contra a média de cada modelo. Só rodadas das 00Z.', ['chuva.gefs', 'chuva.ecmwf', 'chuva.observada']),
    q ? await tela(q) : aviso('atencao', h('strong', {}, 'Ainda sem a chuva por bacia. '), 'Atualize a central para baixar.'),
    p?.curto ? secao('O que costuma mexer com a chuva', 'Dois índices que mudam em dias.', h('div', { class: 'grade', style: { 'margin-top': '8px' } }, antartica(p.curto.aao), madden(p.curto.mjo))) : null,
    q ? secao('Como ler', null, notas(COMO_LER), h('p', { class: 'fino' }, 'Chuva de referência: ', creditoChirps(),
      q.rodadas.ecmwf ? [`Previsão do ECMWF: Copyright © ${q.rodada.slice(0, 4)} European Centre for Medium-Range Weather Forecasts, `, fora('https://www.ecmwf.int', 'www.ecmwf.int'), ', licença ', fora(CC_BY, 'CC BY 4.0'), '. O ECMWF não responde por erro ou omissão nos dados. '] : null,
      'A central modificou os dois: médias por bacia e por período.')) : null,
  ];
}

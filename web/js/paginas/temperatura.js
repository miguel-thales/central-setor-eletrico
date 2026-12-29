// Temperatura nos próximos 15 dias: por semana, por dia em cada subsistema e cidade, em mapa e contra a carga. Só rodadas das 00Z.
import { h, dados, serie, num, sinal, dia, data, ms, iso, NOMES, SUBS, segmentos, cabeca, tabela, trocar, gravar, secao, aviso } from '../nucleo.js';
import { grafico, dispersao } from '../graficos.js';
import { calor, divergente } from '../calor.js';
import { mapas, abrir, AMERICA, TEMPERATURA, DESVIO_DIAS, contornosInteiros } from '../mapas.js';
import { CC_BY, fatos, fora, notas } from '../clima/comum.js';

const MODELOS = { gefs: 'GEFS', ecmwf: 'ECMWF' }, SEMANA = ['dom', 'seg', 'ter', 'qua', 'qui', 'sex', 'sáb'];
const MEDIDAS = [['media', 'Média do dia'], ['max', 'Máxima'], ['min', 'Mínima']], MOSTRA = [['valor', 'Temperatura'], ['dif', 'Diferença da média'], ['mudou', 'Mudança desde a véspera']];
const LOCAIS = [['SIN', 'SIN'], ['SE', 'SE/CO'], ['S', 'Sul'], ['NE', 'Nordeste'], ['N', 'Norte'], ['USO', 'SE/CO, pesos em uso']];
const ESCALAS = { media: divergente(14, 23, 33), max: divergente(18, 28, 40), min: divergente(8, 19, 28), dif: divergente(-6, 0, 6), mudou: divergente(-3, 0, 3) };
const REF = ['temperatura.gefs', 'temperatura.ecmwf'], REF_MEDIDO = [...REF, 'temperatura.aeroportos'];
const FONTE = 'NOAA (GEFS) e ECMWF, com o viés de cada cidade corrigido; aeroportos (METAR); cálculo da central';
const semana = (d) => SEMANA[new Date(ms(d)).getUTCDay()], periodo = (s) => `${dia(s.inicio)} a ${dia(s.fim)}`, media = (v) => v.reduce((a, b) => a + b, 0) / v.length;

/** Leitura comum: em cada dia, o que os aeroportos mediram ou, dali em diante, o que o modelo prevê. */
function leitor(t) {
  const divisa = t.medido_ate >= t.dias[0] ? t.dias.findIndex((d) => d > t.medido_ate) : t.dias.indexOf(t.rodada); // sem boletins recentes, o medido fica vazio
  const modelos = Object.keys(MODELOS).filter((m) => t.previsto[m]);
  const bruto = (id, m, medida, j) => (j < divisa ? t.medido[id][medida][j] : t.previsto[m][id][medida][j]);
  const valor = (id, m, medida, mostra, j) => {
    const v = bruto(id, m, medida, j);
    if (v == null || mostra === 'valor') return v;
    if (mostra === 'dif') return v - t.normal[id][medida][j];
    const antes = j < divisa ? null : t.antes[m]?.[id][medida][j];
    return antes == null ? null : v - antes;
  };
  const dica = (id, m, medida, j) => {
    const v = bruto(id, m, medida, j), normal = t.normal[id][medida][j], p = j < divisa ? t.medido[id] : t.previsto[m][id], antes = j < divisa ? null : t.antes[m]?.[id][medida][j];
    return [[`${num(v, 1)} °C`, j < divisa ? 'medidos' : 'previstos'], [`${sinal(v - normal, 1)} °C`, `contra a média da época, ${num(normal, 1)} °C`],
      ...(p.max[j] != null ? [[`${num(p.min[j], 1)} a ${num(p.max[j], 1)} °C`, 'da mínima à máxima']] : []), ...(medida === 'media' && j >= divisa && p.p10 ? [[`${num(p.p10[j], 1)} a ${num(p.p90[j], 1)} °C`, 'oito em cada dez cenários']] : []),
      ...(antes != null ? [[`${num(antes, 1)} °C`, `na rodada de ${dia(t.rodadas[m][1])}`]] : []), ...(j < divisa ? [] : [[`${dia(t.rodadas[m][0])} 00Z`, `rodada do ${MODELOS[m]}`]])];
  };
  const colunas = t.dias.map((d) => ({ nome: dia(d).slice(0, 2), completo: `${semana(d)}, ${data(d)}`, leve: ['sáb', 'dom'].includes(semana(d)) }));
  const faixas = [{ nome: 'Medido', n: divisa }, ...t.semanas.map((s) => ({ nome: s.dias > 2 ? periodo(s) : dia(s.inicio), n: t.dias.filter((d, j) => j >= divisa && d >= s.inicio && d <= s.fim).length })).filter((f) => f.n)];
  return { divisa, modelos, valor, dica, colunas, faixas: faixas.filter((f) => f.n) };
}

const comoMostra = (medida, mostra) => ({ escala: mostra === 'valor' ? ESCALAS[medida] : ESCALAS[mostra], casas: 1, unidade: '°C', nomeMeio: mostra === 'valor' ? undefined : mostra === 'dif' ? 'na média da época' : 'sem mudança', texto: (v) => (mostra === 'valor' ? num(v, 1) : sinal(v, 1)) });
const dito = (medida, mostra) => `${MEDIDAS.find(([k]) => k === medida)[1]}${mostra === 'dif' ? ', diferença para a média da época' : mostra === 'mudou' ? ', mudança desde a rodada da véspera' : ''}`;

/** Diferença para a média em cada semana operativa, um modelo ao lado do outro. */
function porSemana(t, l) {
  const semanas = t.semanas.filter((s) => s.dias > 2), colunas = [{ nome: '7 dias', completo: 'Últimos sete dias medidos', medido: true }, ...semanas.flatMap((s) => l.modelos.map((m) => ({ nome: MODELOS[m], completo: `${periodo(s)}, ${MODELOS[m]}`, s, m })))];
  const quando = (c) => (c.medido ? t.dias.map((_, j) => j).slice(Math.max(0, l.divisa - 7), l.divisa) : t.dias.flatMap((d, j) => (d >= c.s.inicio && d <= c.s.fim ? [j] : [])));
  return calor({
    titulo: 'Quanto cada semana foge da média', sub: `Média do dia contra a da época (${t.base}), em °C. Subsistema: cidades da previsão de carga do DESSEM, com o peso de cada área.`, nomeLinhas: 'Subsistema', ref: REF_MEDIDO, fonte: FONTE,
    linhas: LOCAIS.map(([, nome]) => ({ nome })), colunas, faixas: [{ nome: 'Medido', n: 1 }, ...semanas.map((s) => ({ nome: periodo(s), n: l.modelos.length }))], escala: ESCALAS.dif, unidade: '°C', nomeMeio: 'na média da época',
    celula: (i, j) => {
      const id = LOCAIS[i][0], c = colunas[j], q = quando(c), fonteDe = c.medido ? t.medido[id].media : t.previsto[c.m][id].media, v = q.map((k) => fonteDe[k]), n = q.map((k) => t.normal[id].media[k]);
      if (!v.length || v.some((x) => x == null)) return null;
      const m = +media(v).toFixed(1), d = c.medido ? m - +media(n).toFixed(1) : c.s.desvio[c.m][id]; // o desvio previsto vem pronto, para bater com o texto
      return { valor: d, texto: sinal(d, 1), titulo: `${LOCAIS[i][1]}, ${c.medido ? 'últimos sete dias' : periodo(c.s)}`, dica: [[`${sinal(d, 1)} °C`, 'contra a média da época'], [`${num(m, 1)} °C`, c.medido ? 'medidos' : 'previstos'], [`${num(m - d, 1)} °C`, 'média da época'], ...(c.medido ? [] : [[`${dia(t.rodadas[c.m][0])} 00Z`, `rodada do ${MODELOS[c.m]}`]])] };
    },
  });
}

function porSubsistema(t, l, medida, mostra) {
  const c = comoMostra(medida, mostra), n = l.modelos.length;
  return calor({
    titulo: 'Média por subsistema, dia a dia', sub: `${dito(medida, mostra)}, em °C. Cada área de carga entra com o peso da carga dela.`, nomeLinhas: 'Subsistema', nomeDetalhe: 'Modelo', ref: REF_MEDIDO, fonte: FONTE, ...c, colunas: l.colunas, faixas: l.faixas, divisa: l.divisa,
    linhas: LOCAIS.flatMap(([, nome]) => l.modelos.map((m, k) => ({ nome: k ? null : nome, altura: n, detalhe: MODELOS[m] }))),
    celula: (i, j) => {
      const [id, nome] = LOCAIS[Math.floor(i / n)], m = l.modelos[i % n];
      if (j < l.divisa && i % n) return undefined; // o medido vale para os dois modelos
      const v = l.valor(id, m, medida, mostra, j);
      return v == null ? (j < l.divisa ? { valor: null, linhas: n } : null) : { valor: v, texto: c.texto(v), linhas: j < l.divisa ? n : null, titulo: `${nome}, ${l.colunas[j].completo}`, dica: l.dica(id, m, medida, j) };
    },
  });
}

function porCidade(t, l, modelo, medida, mostra, quais, op) {
  const c = comoMostra(medida, mostra);
  return calor({
    ...op, sub: `${dito(medida, mostra)}, em °C. Previsão do ${MODELOS[modelo]}.`, nomeLinhas: 'Cidade', ref: [`temperatura.${modelo}`, 'temperatura.aeroportos'], fonte: FONTE, ...c, colunas: l.colunas, faixas: l.faixas, divisa: l.divisa,
    linhas: quais.map(op.linha),
    celula: (i, j) => { const v = l.valor(quais[i].id, modelo, medida, mostra, j); return v == null ? null : { valor: v, texto: c.texto(v), titulo: `${quais[i].nome} (${quais[i].uf}), ${l.colunas[j].completo}`, dica: l.dica(quais[i].id, modelo, medida, j) }; },
  });
}

const LINHAS = 'Linha forte: bacias; linha fina: estados.';
/** Mapas dos dois modelos no mesmo período. No arquivo, cada "mês" é um dia da rodada. */
async function painelDeMapas(t) {
  const [m, contornos] = await Promise.all([dados('mapa/temperatura'), contornosInteiros()]), modelos = Object.keys(MODELOS).filter((k) => m.modelos[k]);
  const campos = Object.fromEntries(modelos.map((k) => [k, Object.fromEntries(['max', 'min', 'dif'].map((v) => [v, abrir({ ...m.grade, b64: m.modelos[k][v] })]))]));
  const semanas = t.semanas.filter((s) => s.dias > 2), PERIODOS = [...semanas.map((s, i) => [`s${i}`, periodo(s)]), ['dia', 'Um dia']], MEDIDA = [['max', 'Máxima'], ['min', 'Mínima'], ['dif', 'Diferença da média']];
  let quando = `s${Math.min(t.principal, semanas.length - 1)}`, medida = 'max', n = 1;
  const alvo = h('div'), dias = m.modelos[modelos[0]].dias, rotulo = h('output', { style: { color: 'var(--tinta)', 'min-width': '9ch' } });
  const regua = h('label', { class: 'campo' }, 'Dia', h('span', { style: { display: 'flex', gap: '10px', 'align-items': 'center', height: '36px' } }, h('input', { type: 'range', min: 0, max: dias.length - 1, value: n, oninput: (e) => { n = +e.target.value; desenhar(); } }), rotulo));
  const desenhar = () => trocar(alvo, async () => {
    const unico = quando === 'dia', s = unico ? { inicio: dias[n], fim: dias[n] } : semanas[+quando.slice(1)], [base, q] = m.escala[medida], dif = medida === 'dif';
    regua.hidden = !unico; rotulo.textContent = `${semana(dias[n])}, ${dia(dias[n])}`;
    const itens = modelos.map((k) => {
      const c = campos[k][medida], js = m.modelos[k].dias.flatMap((d, j) => (d >= s.inicio && d <= s.fim ? [j] : [])), inteiro = js.length === Math.round((ms(s.fim) - ms(s.inicio)) / 864e5) + 1;
      return inteiro && { titulo: `${MODELOS[k]}, rodada ${dia(m.modelos[k].rodada)} 00Z`, campo: c, valores: Array.from({ length: c.n }, (_, i) => { let soma = 0; for (const j of js) soma += c.valor(c.inicio + j, i); return base + (q * soma) / js.length; }) };
    }).filter(Boolean);
    const que = MEDIDA.find(([k]) => k === medida)[1];
    return mapas({ titulo: `${dif ? 'Diferença da média da época' : `Temperatura ${que.toLowerCase()}`}, ${unico ? `${semana(dias[n])}, ${data(dias[n])}` : `média de ${periodo(s)}`}`,
      sub: dif ? `Média do dia de cada modelo contra a média dele mesmo para a época, ${t.base}, em °C. ${LINHAS}` : `Em °C, como cada modelo publica, em células de 0,5°. ${LINHAS}`, cores: dif ? DESVIO_DIAS : TEMPERATURA, area: AMERICA, contornos, bacias: true, estados: true, unidade: '°C', casas: 1, sinal: dif, medida: que, itens, colunas: 2, ref: REF, fonte: 'NOAA (GEFS) e ECMWF; contornos do IBGE; cálculo da central' });
  });
  await desenhar();
  return h('div', {}, h('div', { class: 'filtros', style: { margin: '8px 0 12px' } }, segmentos({ rotulo: 'Medida', valor: medida, opcoes: MEDIDA, aoMudar: (v) => { medida = v; desenhar(); } }),
    segmentos({ rotulo: 'Período', valor: quando, opcoes: PERIODOS, aoMudar: (v) => { quando = v; desenhar(); } }), regua), alvo);
}

const mediana = (v) => { const o = [...v].sort((a, b) => a - b), m = o.length >> 1; return o.length % 2 ? o[m] : (o[m - 1] + o[m]) / 2; };

/** A semana medida e os 15 dias previstos, com a faixa dos cenários. */
function linhaDoTempo(t, l, dim, nome) {
  const ini = Math.max(0, l.divisa - 7), eixo = t.dias.slice(ini), linha = (f) => eixo.map((_, i) => f(i + ini) ?? null), p = t.previsto, cor = { ecmwf: 'var(--c1)', gefs: 'var(--c2)' };
  return grafico({ titulo: `Temperatura média do dia, ${nome}`, sub: 'Em °C: medida, prevista por cada modelo e a média da época', unidade: '°C', casas: 1, altura: 300, x: eixo.map(ms), ref: REF_MEDIDO, fonte: FONTE,
    series: [{ nome: 'Medida', v: linha((j) => (j < l.divisa ? t.medido[dim].media[j] : null)), cor: 'var(--tinta)' }, ...l.modelos.map((q) => ({ nome: MODELOS[q], v: linha((j) => (j >= l.divisa - 1 ? (j < l.divisa ? t.medido[dim].media[j] : p[q][dim].media[j]) : null)), cor: cor[q] })),
      { nome: `Média de ${t.base}`, v: linha((j) => t.normal[dim].media[j]), cor: 'var(--tinta2)', traco: true, largura: 1.5 }],
    faixa: p.ecmwf && { nome: 'Oito em cada dez cenários do ECMWF', min: linha((j) => (j >= l.divisa ? p.ecmwf[dim].p10[j] : null)), max: linha((j) => (j >= l.divisa ? p.ecmwf[dim].p90[j] : null)), cor: 'var(--c1)' }, marcas: [{ x: ms(t.dias[l.divisa - 1]), nome: 'previsão', lado: 'dir' }] });
}

/** A temperatura e a carga do mesmo dia, nos dias úteis. A inclinação é a mediana entre pares de dias, para feriado não puxar a reta. */
async function comCarga(t, l, dim) {
  const [c, m] = await Promise.all([serie('carga.diaria', dim), serie('temperatura.medida', dim)]), nome = NOMES[dim], temp = new Map(m.datas.map((d, i) => [d, m.campos.media[i]]));
  const desde = iso(ms(c.datas.at(-1)) - 364 * 864e5), corte = iso(ms(c.datas.at(-1)) - 13 * 864e5);
  const pontos = c.datas.flatMap((d, i) => { const w = new Date(ms(d)).getUTCDay(), x = temp.get(d); return d < desde || w === 0 || w === 6 || x == null || c.campos.mwmed[i] == null ? [] : [{ d, x, y: c.campos.mwmed[i], titulo: `${semana(d)}, ${data(d)}` }]; });
  const temporal = () => linhaDoTempo(t, l, dim, nome);
  if (pontos.length < 60) return temporal(); // sem um ano de dado, a relação não diz nada
  const quentes = pontos.filter((p) => p.x >= mediana(pontos.map((q) => q.x))), inclinacoes = [];
  for (let a = 0; a < quentes.length; a++) for (let b = a + 1; b < quentes.length; b++) if (Math.abs(quentes[a].x - quentes[b].x) >= 0.5) inclinacoes.push((quentes[b].y - quentes[a].y) / (quentes[b].x - quentes[a].x));
  const k = mediana(inclinacoes), corta = mediana(quentes.map((p) => p.y - k * p.x)), xs = quentes.map((p) => p.x), pct = (100 * k) / mediana(quentes.map((p) => p.y));
  return h('div', { class: 'grade' }, temporal(),
    dispersao({ titulo: `Temperatura e carga nos dias úteis, ${nome}`, sub: `Cada ponto é um dia dos últimos 12 meses. Na metade mais quente, 1 °C a mais veio com cerca de ${num(Math.round(k / 10) * 10)} MWmed a mais (${num(pct, 1)}% da carga).`, nomeX: 'Temperatura média do dia', unidadeX: '°C', nomeY: 'Carga', unidadeY: 'MWmed',
      grupos: [{ nome: 'Últimos 12 meses', cor: 'var(--neutro)', pontos: pontos.filter((q) => q.d < corte) }, { nome: 'Últimos 14 dias com carga', cor: 'var(--c1)', pontos: pontos.filter((q) => q.d >= corte) }], reta: { x0: Math.min(...xs), x1: Math.max(...xs), y0: corta + k * Math.min(...xs), y1: corta + k * Math.max(...xs), nome: 'Metade mais quente' },
      ref: ['carga.diaria', 'temperatura.aeroportos'], fonte: 'ONS, carga de energia; aeroportos (METAR); cálculo da central', nota: 'Mostra o que andou junto, não o efeito isolado: feriado, crescimento do mercado e geração distribuída também mexem na carga.' }));
}

function confianca(t) {
  const n = (k, nome) => ({ id: `e${k}`, nome, tipo: 'numero', casas: 1, valor: (l) => l[2][k] });
  return secao('Quanto confiar', 'Erro típico da média do dia, em °C, conforme a antecedência. A última coluna é o erro de quem usasse só a média da época.', tabela({ nome: 'Erro da temperatura prevista', semOrdem: true, linhas: LOCAIS.slice(0, 5).map(([id, nome]) => [id, nome, t.erro[id]]),
    colunas: [{ id: 'l', nome: 'Subsistema', tipo: 'texto', valor: (l) => l[1] }, n(0, '1 dia antes'), n(1, '6 dias antes'), n(2, '12 dias antes'), n(3, 'Só a média da época')],
    nota: 'Medido no GEFS, em 735 rodadas das 00Z de dezembro de 2020 a dezembro de 2026, sempre em um ano que não entrou na correção. O ECMWF passa pela mesma correção; o erro da média dos 50 cenários dele não foi medido.' }));
}

function metodo(t) {
  const da = t.locais.filter((c) => c.area || c.peso_uso).sort((a, b) => SUBS.indexOf(a.subsistema) - SUBS.indexOf(b.subsistema) || b.peso - a.peso);
  return secao('De onde vêm as cidades e os pesos', null, notas([
    'O ONS prevê a carga do DESSEM com o PrevCargaDESSEM. A versão 3.0, que ONS e CCEE aprovaram para o PMO de fevereiro de 2027, separa o país em 24 áreas, cada uma com a temperatura de um lugar.',
    'O ONS publicou os dados de entrada do modelo, mas não a lista de estações. A central as identificou comparando as séries de 2026 com os boletins dos aeroportos: em 21 áreas a temperatura é igual à de um aeroporto em 98% a 99,6% das horas. A de São Paulo é 60% Presidente Prudente, 30% Campinas e 10% Guarulhos, conta que fecha em 98,9% das horas.',
    'Barreiras é uma estação do INMET, identificada com poucas horas em comum e sem boletim público: aparece só com previsão. Em Minas, o ONS usou a Pampulha até 2024 e, desde 2025, outra estação da região de Belo Horizonte, que a central não identificou; ela usa Confins, e a diferença típica é de 1 °C.',
    'O peso da área na média do subsistema é a carga dela de novembro de 2025 a outubro de 2026, também do ONS. É uma escolha da central: o modelo novo prevê a carga de cada área e soma, sem calcular uma temperatura do subsistema.',
    '“SE/CO, pesos em uso” segue a versão atual do modelo, com uma temperatura só para o subsistema. Os pesos saíram do deck de junho de 2021 que o ONS publicou: a conta fecha em 97,7% das horas. Se o ONS os mudou depois, isto não mostra. Os do Sul, do Nordeste e do Norte não são públicos.',
    'O dia medido vai de 0h a 24h, em Brasília; o previsto, das 21h da véspera às 21h.', 'O NMME não prevê dias, só meses. Para 15 dias, o modelo da NOAA é o GEFS; o NMME está em Temperatura, na previsão para meses.',
  ]), tabela({ nome: 'Cidades e pesos da temperatura', linhas: da, semOrdem: true, altura: '420px', ref: [{ nome: 'ONS, deck do PrevCargaDESSEM', ate: '2026-11-04' }], nota: 'Fonte: ONS (deck do PrevCargaDESSEM 3.0, no GitHub) e NOAA (boletins dos aeroportos); cálculo da central.',
    colunas: [{ id: 'subsistema', nome: 'Subsistema', tipo: 'texto', valor: (c) => (c.subsistema === 'SE' ? 'SE/CO' : c.subsistema) }, { id: 'area', nome: 'Área de carga', tipo: 'texto' }, { id: 'nome', nome: 'Cidade', tipo: 'texto', valor: (c) => `${c.nome} (${c.uf})` }, { id: 'estacao', nome: 'Estação', tipo: 'texto', valor: (c) => c.estacao || 'INMET' },
      { id: 'pa', nome: 'Peso na área, %', tipo: 'numero', valor: (c) => (c.area ? 100 * c.peso_area : null) }, { id: 'ps', nome: 'Peso no subsistema, %', tipo: 'numero', casas: 1, valor: (c) => (c.area ? c.peso : null) }, { id: 'pu', nome: 'Peso em uso, SE/CO, %', tipo: 'numero', casas: 1, valor: (c) => c.peso_uso || null }] }),
  h('p', { class: 'fino', style: { 'margin-top': '10px' } }, 'Modelo e dados do ONS: ', fora('https://github.com/ONSBR/prevcarga', 'PrevCarga-DESSEM no GitHub'), '. ', t.rodadas.ecmwf ? [`Previsão do ECMWF: Copyright © ${t.rodada.slice(0, 4)} European Centre for Medium-Range Weather Forecasts, `, fora('https://www.ecmwf.int', 'www.ecmwf.int'), ', licença ', fora(CC_BY, 'CC BY 4.0'), ', modificada pela central. O ECMWF não responde por erro ou omissão nos dados. '] : null, 'População: IBGE, estimativa de 2026.'));
}

export default async function temperatura(params) {
  const t = await dados('temperatura'), l = leitor(t);
  let medida = MEDIDAS.some(([k]) => k === params.medida) ? params.medida : 'media', mostra = MOSTRA.some(([k]) => k === params.mostra) ? params.mostra : 'valor', modelo = l.modelos.includes(params.modelo) ? params.modelo : l.modelos.at(-1), dim = NOMES[params.sub] ? params.sub : 'SE';
  const alvoSub = h('div'), alvoCidades = h('div', { class: 'pilha' }), alvoCarga = h('div');
  const guardar = () => gravar({ medida: medida === 'media' ? '' : medida, mostra: mostra === 'valor' ? '' : mostra, modelo: modelo === l.modelos.at(-1) ? '' : modelo, sub: dim === 'SE' ? '' : dim });
  const doMetodo = t.locais.filter((c) => c.area).sort((a, b) => SUBS.indexOf(a.subsistema) - SUBS.indexOf(b.subsistema) || b.peso - a.peso), populosas = t.locais.filter((c) => c.posicao).sort((a, b) => a.posicao - b.posicao);
  const cidades = () => trocar(alvoCidades, async () => [
    porCidade(t, l, modelo, medida, mostra, doMetodo, { titulo: 'Cidades da previsão de carga do DESSEM', nomePeso: 'Peso', linha: (c) => ({ nome: h('span', { title: `${c.uf}, estação ${c.estacao || 'do INMET'}` }, c.nome), peso: `${num(c.peso, 1)}%`, secao: NOMES[c.subsistema] }), nota: 'Peso: parte da cidade na média do subsistema.' }),
    porCidade(t, l, modelo, medida, mostra, populosas, { titulo: 'As 20 cidades mais populosas do Brasil', nomePeso: 'Habitantes', linha: (c) => ({ nome: h('span', { title: `${c.uf}, medida em ${c.estacao}` }, c.nome), peso: `${num(c.populacao / 1e6, 1)} mi` }), nota: 'Medida no aeroporto da cidade ou no mais próximo: em São Gonçalo, o do Galeão. População: IBGE, 2026.' }),
  ]);
  const desenhar = () => { alvoSub.replaceChildren(porSubsistema(t, l, medida, mostra)); return cidades(); };
  const [mapa] = await Promise.all([painelDeMapas(t), desenhar(), trocar(alvoCarga, () => comCarga(t, l, dim))]);
  return [
    cabeca('Temperatura nos próximos 15 dias', 'Para acompanhar a carga: as cidades que a previsão do DESSEM usa, as mais populosas e o mapa do país. Só rodadas das 00Z.', REF_MEDIDO),
    !t.medido_ate || ms(t.rodada) - ms(t.medido_ate) > 3 * 864e5 ? aviso('atencao', h('strong', {}, 'Sem temperatura medida recente. '), t.medido_ate ? `Os boletins dos aeroportos vão até ${data(t.medido_ate)}. ` : 'Os boletins dos aeroportos ainda não chegaram. ', 'A previsão não depende deles.') : null,
    fatos(t.fatos), porSemana(t, l),
    h('div', { class: 'filtros' }, segmentos({ rotulo: 'Medida', valor: medida, opcoes: MEDIDAS, aoMudar: (v) => { medida = v; guardar(); desenhar(); } }), segmentos({ rotulo: 'Mostrar', valor: mostra, opcoes: MOSTRA, aoMudar: (v) => { mostra = v; guardar(); desenhar(); } }),
      l.modelos.length > 1 ? segmentos({ rotulo: 'Modelo nas cidades', valor: modelo, opcoes: l.modelos.map((m) => [m, MODELOS[m]]), aoMudar: (v) => { modelo = v; guardar(); cidades(); } }) : null),
    h('div', { class: 'pilha' }, alvoSub, alvoCidades), secao('No mapa', null, mapa),
    secao('Temperatura e carga', null, h('div', { class: 'filtros', style: { margin: '8px 0 12px' } }, segmentos({ rotulo: 'Subsistema', valor: dim, opcoes: ['SIN', ...SUBS].map((q) => [q, q === 'SE' ? 'SE/CO' : q]), aoMudar: (v) => { dim = v; guardar(); trocar(alvoCarga, () => comCarga(t, l, dim)); } })), alvoCarga),
    confianca(t), metodo(t),
  ];
}

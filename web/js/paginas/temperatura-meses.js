// Temperatura nos próximos meses: quanto NMME e modelos europeus se afastam da média, por subsistema, por cidade e em mapa.
import { h, dados, num, sinal, MESES, MESES_LONGOS, NOMES, SUBS, segmentos, cabeca, trocar, gravar, secao } from '../nucleo.js';
import { calor, divergente } from '../calor.js';
import { mapas, abrir, media, mesDe, AMERICA, DESVIO_MESES, COPERNICUS, contornosInteiros } from '../mapas.js';
import { fatos, mesAno, notas } from '../clima/comum.js';

const CONJUNTOS = { nmme: 'NMME', europeus: 'Europeus' }, REF = ['nmme', 'europeus'], ESCALA = divergente(-3, 0, 3);
const LOCAIS = [['SIN', 'SIN'], ['SE', 'SE/CO'], ['S', 'Sul'], ['NE', 'Nordeste'], ['N', 'Norte']];
const FONTE = 'NOAA (NMME) e Copernicus (C3S), pelo monitor de teleconexões; cálculo da central', BASES = { nmme: '1991 a 2020', europeus: '1993 a 2016' };
const colunas = (t) => t.eixo.map((m) => ({ nome: `${MESES[+m.slice(5) - 1]}${m.endsWith('-01') || m === t.eixo[0] ? `/${m.slice(2, 4)}` : ''}`, completo: mesAno(m) }));

function celula(t, id, nome, c, j) {
  const v = t.previsto[c]?.[id][j], antes = t.antes[c]?.[id][j];
  return v == null ? null : { valor: v, texto: sinal(v, 1), titulo: `${nome}, ${mesAno(t.eixo[j])}`, dica: [[`${sinal(v, 1)} °C`, `${CONJUNTOS[c]}, contra a média de ${BASES[c]}`], ...(antes == null ? [] : [[`${sinal(antes, 1)} °C`, `na rodada de ${mesAno(t.rodadas_antes[c])}`]]), [mesAno(t.rodadas[c]), 'rodada']] };
}

function porSubsistema(t, conjuntos) {
  return calor({
    titulo: 'Diferença para a média, por subsistema', sub: `Temperatura média do mês, em °C: ${conjuntos.map((c) => `${CONJUNTOS[c]} contra ${BASES[c]}`).join(', ')}. Mesmas cidades e pesos da previsão de 15 dias.`, nomeLinhas: 'Subsistema', nomeDetalhe: 'Conjunto', ref: REF, fonte: FONTE, escala: ESCALA, unidade: '°C', nomeMeio: 'na média do mês',
    linhas: LOCAIS.flatMap(([, nome]) => conjuntos.map((c, k) => ({ nome: k ? null : nome, altura: conjuntos.length, detalhe: CONJUNTOS[c] }))), colunas: colunas(t), nota: 'Média de muitos modelos suaviza extremos: ela mostra a direção do mês, não o pico de calor de uma semana.',
    celula: (i, j) => { const [id, nome] = LOCAIS[Math.floor(i / conjuntos.length)]; return celula(t, id, nome, conjuntos[i % conjuntos.length], j); },
  });
}

function porCidade(t, conjunto, quais, op) {
  return calor({ ...op, sub: `Temperatura média do mês, em °C, contra ${BASES[conjunto]}. Previsão ${conjunto === 'nmme' ? 'do NMME' : 'dos modelos europeus'}.`, nomeLinhas: 'Cidade', ref: conjunto, fonte: FONTE, escala: ESCALA, unidade: '°C', nomeMeio: 'na média do mês', linhas: quais.map(op.linha), colunas: colunas(t),
    celula: (i, j) => celula(t, quais[i].id, `${quais[i].nome} (${quais[i].uf})`, conjunto, j) });
}

async function painelDeMapas(t) {
  const [m, contornos] = await Promise.all([dados('mapa/meses'), contornosInteiros()]), campos = Object.fromEntries(Object.entries(m.temperatura).filter(([, c]) => c).map(([k, c]) => [k, abrir(c)]));
  const conjuntos = Object.keys(CONJUNTOS).filter((c) => campos[c]), inicio = mesDe(t.eixo[0]), tres = (k) => [0, 1, 2].map((i) => inicio + 3 * k + i), quantos = Math.ceil(t.eixo.length / 3);
  let bloco = 0;
  const alvo = h('div', { class: 'pilha' }), nome = (ms) => `${MESES[ms[0] % 12]} a ${MESES[ms.at(-1) % 12]}/${Math.floor(ms.at(-1) / 12)}`;
  const desenhar = () => trocar(alvo, async () => conjuntos.map((c) => {
    const quais = tres(bloco).filter(campos[c].tem);
    if (!quais.length) return h('p', { class: 'vazio' }, `${c === 'nmme' ? 'O NMME não prevê' : 'Os modelos europeus não preveem'} estes meses.`);
    return mapas({ titulo: `Temperatura prevista ${c === 'nmme' ? 'pelo NMME' : 'pelos modelos europeus'}`, sub: `Diferença para a média do mês, em °C, contra ${BASES[c]}. Linha forte: bacias; linha fina: estados.`, cores: DESVIO_MESES, area: AMERICA, contornos, bacias: true, estados: true, unidade: '°C', casas: 1, medida: 'Diferença', colunas: 3, campo: campos[c],
      itens: quais.map((x) => ({ titulo: `${MESES_LONGOS[x % 12]} de ${Math.floor(x / 12)}`, valores: media(campos[c], [x]) })), ref: c, fonte: `${c === 'nmme' ? 'NOAA, NMME' : 'Copernicus, C3S'} em grade de 2°, pelo monitor de teleconexões; contornos do IBGE`, nota: c === 'europeus' ? COPERNICUS : null });
  }));
  await desenhar();
  return h('div', {}, h('div', { class: 'filtros', style: { margin: '8px 0 12px' } }, segmentos({ rotulo: 'Meses', valor: 0, opcoes: Array.from({ length: quantos }, (_, k) => [k, nome(tres(k).filter((x) => x < inicio + t.eixo.length))]), aoMudar: (v) => { bloco = v; desenhar(); } })), alvo);
}

/** O que mudou desde a rodada anterior. Só existe a partir da segunda rodada guardada. */
function mudanca(t, conjuntos) {
  const quais = conjuntos.filter((c) => t.antes[c]);
  if (!quais.length) return null;
  return calor({ titulo: 'O que mudou desde a rodada anterior', sub: 'Em °C, rodada nova menos a do mês passado.', nomeLinhas: 'Subsistema', nomeDetalhe: 'Conjunto', ref: quais, fonte: FONTE, escala: divergente(-1.5, 0, 1.5), unidade: '°C', nomeMeio: 'sem mudança', colunas: colunas(t),
    linhas: LOCAIS.flatMap(([, nome]) => quais.map((c, k) => ({ nome: k ? null : nome, altura: quais.length, detalhe: CONJUNTOS[c] }))),
    celula: (i, j) => { const [id, nome] = LOCAIS[Math.floor(i / quais.length)], c = quais[i % quais.length], a = t.antes[c][id][j], b = t.previsto[c][id][j]; return a == null || b == null ? null : { valor: b - a, texto: sinal(b - a, 1), titulo: `${nome}, ${mesAno(t.eixo[j])}`, dica: [[`${sinal(b, 1)} °C`, mesAno(t.rodadas[c])], [`${sinal(a, 1)} °C`, mesAno(t.rodadas_antes[c])]] }; } });
}

export default async function temperaturaMeses(params) {
  const t = await dados('temperatura-meses'), conjuntos = Object.keys(CONJUNTOS).filter((c) => t.previsto[c]);
  let conjunto = conjuntos.includes(params.previsao) ? params.previsao : conjuntos[0];
  const alvo = h('div', { class: 'pilha' }), doMetodo = t.locais.filter((c) => c.area).sort((a, b) => SUBS.indexOf(a.subsistema) - SUBS.indexOf(b.subsistema) || b.peso - a.peso), populosas = t.locais.filter((c) => c.posicao).sort((a, b) => a.posicao - b.posicao);
  const desenhar = () => trocar(alvo, async () => [
    porCidade(t, conjunto, doMetodo, { titulo: 'Cidades da previsão de carga do DESSEM', linha: (c) => ({ nome: c.nome, peso: `${num(c.peso, 1)}%`, secao: NOMES[c.subsistema] }) }),
    porCidade(t, conjunto, populosas, { titulo: 'As 20 cidades mais populosas do Brasil', nomePeso: 'Habitantes', linha: (c) => ({ nome: c.nome, peso: `${num(c.populacao / 1e6, 1)} mi` }) }),
  ]);
  const [mapa] = await Promise.all([painelDeMapas(t), desenhar()]);
  return [
    cabeca('Temperatura nos próximos meses', 'Para onde apontam os modelos sazonais, que saem uma vez por mês.', REF), t.fatos.length ? fatos(t.fatos) : null, h('div', { class: 'pilha' }, porSubsistema(t, conjuntos), mudanca(t, conjuntos)), secao('No mapa', null, mapa),
    secao('Por cidade', null, h('div', { class: 'filtros', style: { margin: '8px 0 12px' } }, segmentos({ rotulo: 'Previsão', valor: conjunto, opcoes: conjuntos.map((c) => [c, CONJUNTOS[c]]), aoMudar: (v) => { conjunto = v; gravar({ previsao: v === conjuntos[0] ? '' : v }); desenhar(); } })), alvo),
    secao('Como ler', null, notas([
      'NMME é o conjunto de modelos sazonais da América do Norte; os europeus são ECMWF, Met Office, Météo-France, DWD e CMCC, pelo Copernicus. Quando os dois apontam para o mesmo lado, o sinal merece mais confiança.',
      'Os valores são diferenças para a média de cada conjunto, como os centros publicam: a de 1991 a 2020 no NMME e a de 1993 a 2016 nos europeus. Cada célula tem 2°, uns 220 km: serve para o subsistema, não para o detalhe da cidade.',
      'A central guarda cada rodada a partir de dezembro de 2026, e com o tempo dará para medir o acerto. Por enquanto ele não foi medido.',
    ])),
  ];
}

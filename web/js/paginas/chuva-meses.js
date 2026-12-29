// Chuva nos próximos meses: por bacia, mapas e a ENA que combina com ela.
import { h, dados, num, sinal, MESES, MESES_LONGOS, NOMES, CURTOS, SUBS, segmentos, cabeca, tabela, trocar, secao, aviso } from '../nucleo.js';
import { matriz } from '../graficos.js';
import { mapas, abrir, media, mesDe, textoDe, diasDe, classeDe, AMERICA, CHUVA_MM, CHUVA_PCT, COPERNICUS } from '../mapas.js';
import { CONJUNTOS, FONTE_PREVISAO, comSubsistema, creditoChirps, fatos, mesAno, notas, previsao } from '../clima/comum.js';

const mediana = (v) => { const o = [...v].sort((a, b) => a - b), m = o.length >> 1; return o.length ? (o.length % 2 ? o[m] : (o[m - 1] + o[m]) / 2) : null; };
const curto = (lista) => `${MESES[+lista[0].slice(5) - 1]} a ${MESES[+lista.at(-1).slice(5) - 1]}`;

/** Três leituras da ENA do próximo trimestre: a história, os anos similares e a chuva prevista. */
function leituras(p, similares) {
  const conjuntos = Object.keys(CONJUNTOS).filter((c) => Object.values(p.ena).some((e) => e.ena[c] != null)), quando = curto(p.trimestre);
  const linhas = ['SIN', ...SUBS].filter((d) => p.ena[d]).map((d) => {
    const deles = similares ? similares.anos.map((a) => similares.trajetorias.dims[d][a.ano].seguinte?.ena).filter((v) => v != null).slice(0, similares.vizinhos) : [];
    return { d, ...p.ena[d], similares: mediana(deles), faixa: deles.length ? `${num(Math.min(...deles))} a ${num(Math.max(...deles))}` : null };
  });
  const n = (id, nome, valor, grupo, extra) => ({ id, nome, tipo: 'numero', casas: 0, valor, grupo, ...extra }), SE = 'Se a chuva vier como prevista';
  return tabela({
    nome: `ENA de ${quando}, três leituras`, semOrdem: true, linhas, ref: ['ena.subsistema', ...conjuntos],
    nota: 'ENA em % da MLT; chuva em % da média. O erro típico supõe a chuva já conhecida; o da previsão se soma. Não é a previsão do ONS. Fonte: ONS, CHIRPS v3, NOAA e Copernicus; cálculo da central.',
    colunas: [
      { id: 'd', nome: 'Subsistema', tipo: 'texto', valor: (l) => CURTOS[l.d], ver: (l) => h('span', { title: NOMES[l.d] }, CURTOS[l.d]) },
      n('mediana', 'Mediana', (l) => l.mediana, 'Todos os anos desde 1970'), { id: 'historia', nome: 'Do menor ao maior', tipo: 'texto', grupo: 'Todos os anos desde 1970', valor: (l) => `${num(l.minimo.valor)} a ${num(l.maximo.valor)}` },
      n('similares', 'Mediana', (l) => l.similares, '10 anos mais similares'), { id: 'faixa', nome: 'Do menor ao maior', tipo: 'texto', grupo: '10 anos mais similares' },
      ...conjuntos.map((c) => n(`c${c}`, `Chuva ${c === 'nmme' ? 'NMME' : 'europeus'}`, (l) => l.chuva[c], SE)), ...conjuntos.map((c) => n(`e${c}`, `ENA ${c === 'nmme' ? 'NMME' : 'europeus'}`, (l) => l.ena[c], SE, { ver: (l) => h('strong', {}, num(l.ena[c])) })),
      n('erro', 'Erro típico', (l) => l.erro, SE, { ver: (l) => `±${num(l.erro)}` }),
    ],
  });
}

function porBacia(p, conjunto, medida) {
  const pct = medida === 'pct', divisa = p.eixo.findIndex((m) => m > p.observada_ate), colunas = p.eixo.map((m) => MESES[+m.slice(5) - 1]);
  const fim = p.bacias.some((b) => b.previsto[conjunto].at(-1) != null) ? p.eixo.length : p.eixo.findLastIndex((_, j) => p.bacias.some((b) => b.previsto[conjunto][j] != null)) + 1;
  const novos = p.preliminares.filter((m) => p.eixo.includes(m)), preliminar = (j) => novos.includes(p.eixo[j]);
  const total = (b, j) => (j < divisa ? b.observado[j] : b.previsto[conjunto][j] == null ? null : Math.max(0, b.normal[j] + b.previsto[conjunto][j]));
  return matriz({
    titulo: `Chuva por bacia, ${pct ? 'em % da média' : 'diferença para a média em mm'}: observada e prevista ${conjunto === 'nmme' ? 'pelo NMME' : 'pelos modelos europeus'}`,
    sub: `Média na área de cada bacia, contra 1991 a 2020${conjunto === 'europeus' ? ' no observado e 1993 a 2016 no previsto' : ''}. Rodada de ${mesAno(p.rodadas[conjunto])}, média do conjunto.`, linhas: p.bacias.map(comSubsistema), ref: [conjunto, 'chuva.bacia'], colunas: colunas.slice(0, fim), divisa, alt: 24, casas: 0, nomeLinhas: 'Bacia',
    classes: (pct ? CHUVA_PCT : CHUVA_MM).itens, fonte: `CHIRPS v3 (observada), ${FONTE_PREVISAO}; contornos do IBGE; cálculo da central`,
    nota: `${novos.length ? `A chuva de ${novos.map(mesAno).join(' e de ')} ainda é a preliminar do CHIRPS. ` : ''}${pct ? `Em mês com média abaixo de ${p.seca} mm a % diz pouco e fica sem cor. ` : ''}Média de conjunto suaviza extremos: ela mostra a direção, não a chuva que vai cair.${conjunto === 'europeus' ? ` ${COPERNICUS}` : ''}`,
    tituloCelula: (i, j) => `${p.bacias[i].nome}, ${mesAno(p.eixo[j])}${j >= divisa ? ', previsão' : preliminar(j) ? ', preliminar' : ''}`,
    celula: (i, j) => {
      const b = p.bacias[i], v = total(b, j), normal = b.normal[j];
      if (v == null) return null;
      const r = (100 * v) / normal, d = v - normal, seco = pct && normal < p.seca, escala = pct ? CHUVA_PCT : CHUVA_MM, k = escala.itens[classeDe(escala, pct ? r : d)], antes = b.antes[conjunto]?.[j];
      return { valor: pct ? r : d, texto: pct ? num(r) : sinal(d), cor: seco ? 'transparent' : k.cor, tinta: seco ? 'var(--tinta3)' : k.tinta,
        dica: [[`${num(r)}%`, 'da média'], [`${num(v)} mm`, j < divisa ? 'no mês' : 'previstos'], [`${num(normal)} mm`, 'média do mês'], ...(j >= divisa && antes != null ? [[`${num((100 * Math.max(0, normal + antes)) / normal)}%`, 'na rodada anterior']] : [])] };
    },
  });
}

/** O que mudou no trimestre desde a rodada anterior. Só existe a partir da segunda rodada guardada. */
function mudanca(p) {
  const quais = Object.keys(CONJUNTOS).filter((c) => p.rodadas_antes[c] && p.bacias.some((b) => b.trimestre_antes[c] != null));
  if (!quais.length) return null;
  const n = (id, nome, valor, grupo, extra) => ({ id, nome, tipo: 'numero', casas: 0, valor, grupo, ...extra });
  return secao('O que mudou na previsão', `Chuva de ${curto(p.trimestre)}, em % da média, contra a rodada anterior.`, tabela({
    nome: 'Mudança na chuva prevista', semOrdem: true, ref: quais, linhas: p.bacias, nota: `Fonte: ${FONTE_PREVISAO}.`,
    colunas: [{ id: 'nome', nome: 'Bacia', tipo: 'texto', valor: comSubsistema }, ...quais.flatMap((c) => {
      const g = CONJUNTOS[c].nome;
      return [n(`a${c}`, mesAno(p.rodadas_antes[c]), (b) => b.trimestre_antes[c], g), n(`b${c}`, mesAno(p.rodadas[c]), (b) => b.trimestre[c], g),
        n(`d${c}`, 'Mudança, pontos', (b) => (b.trimestre_antes[c] == null || b.trimestre[c] == null ? null : Math.round(b.trimestre[c]) - Math.round(b.trimestre_antes[c])), g, { sinal: true })]; // dos números mostrados, para a conta fechar na tela
    })],
  }));
}

async function painelDeMapas(p) {
  const [t, contornos] = await Promise.all([dados('mapa/meses'), dados('mapa/contornos')]);
  const campos = Object.fromEntries(Object.entries(t.chuva).filter(([, c]) => c).map(([k, c]) => [k, abrir(c)]));
  const inicio = mesDe(p.trimestre[0]), obs = campos.observado, ultimo = obs.inicio + obs.meses - 1, tres = (m) => [m, m + 1, m + 2];
  const PERIODOS = [['obs', `${curto(tres(ultimo - 2).map(textoDe))}, observada`], ['prox', curto(tres(inicio).map(textoDe))], ['dep', curto(tres(inicio + 3).map(textoDe))]];
  let periodo = 'prox', conjunto = 'nmme';
  const alvo = h('div'), desenhar = () => trocar(alvo, async () => {
    const k = periodo === 'obs' ? 'observado' : conjunto, meses = tres(periodo === 'obs' ? ultimo - 2 : periodo === 'prox' ? inicio : inicio + 3).filter(campos[k].tem);
    if (!meses.length) return h('p', { class: 'vazio' }, 'Este conjunto não prevê estes meses.');
    return mapas({
      titulo: periodo === 'obs' ? 'Chuva observada: diferença para a média' : `Chuva prevista ${conjunto === 'nmme' ? 'pelo NMME' : 'pelos modelos europeus'}: diferença para a média`, sub: `Em mm no mês, contra ${conjunto === 'europeus' && periodo !== 'obs' ? '1993 a 2016' : '1991 a 2020'}. Linha forte: bacias; linha fina: estados.`,
      cores: CHUVA_MM, area: AMERICA, contornos, bacias: true, unidade: 'mm no mês', casas: 0, medida: 'Diferença', colunas: 3, campo: campos[k],
      itens: meses.map((m) => ({ titulo: `${MESES_LONGOS[m % 12]} de ${Math.floor(m / 12)}${periodo === 'obs' && p.preliminares.includes(textoDe(m)) ? ', preliminar' : ''}`, valores: media(campos[k], [m], diasDe) })),
      ref: periodo === 'obs' ? 'chuva.bacia' : conjunto, fonte: periodo === 'obs' ? 'CHIRPS v3 em células de 0,5°; contornos do IBGE; cálculo da central' : `${conjunto === 'nmme' ? 'NOAA, NMME' : 'Copernicus, C3S'} em grade de 2°, pelo monitor de teleconexões; contornos do IBGE`,
      nota: conjunto === 'europeus' && periodo !== 'obs' ? COPERNICUS : null,
    });
  });
  await desenhar();
  return h('div', {}, h('div', { class: 'filtros', style: { margin: '0 0 12px' } },
    segmentos({ rotulo: 'Meses', valor: periodo, opcoes: PERIODOS, aoMudar: (v) => { periodo = v; desenhar(); } }),
    segmentos({ rotulo: 'Previsão', valor: conjunto, opcoes: [['nmme', 'NMME'], ['europeus', 'Europeus']].filter(([c]) => campos[c]), aoMudar: (v) => { conjunto = v; desenhar(); } })), alvo);
}

const TITULO = 'Chuva nos próximos meses';
export default async function chuvaMeses() {
  const p = await previsao();
  if (!p) return [cabeca(TITULO), aviso('atencao', h('strong', {}, 'Ainda sem previsões. '), 'Elas vêm do monitor de teleconexões. Atualize a central para baixar.')];
  let conjunto = 'nmme', medida = 'pct';
  const alvo = h('div'), desenhar = () => trocar(alvo, async () => porBacia(p, conjunto, medida));
  const [similares, painel] = await Promise.all([dados('similares/hidrologia-e-clima').catch(() => null), painelDeMapas(p), desenhar()]), quando = curto(p.trimestre);
  return [
    cabeca(TITULO, 'Para onde apontam os modelos sazonais, que saem uma vez por mês, e a ENA que combina com essa chuva.', ['nmme', 'europeus', 'chuva.bacia']),
    fatos(p.fatos.filter((f) => f.tema !== 'Previsão')),
    Object.keys(p.ena).length ? [h('h2', { style: { margin: '0 0 8px' } }, `ENA de ${quando}: três leituras`), leituras(p, similares), h('p', { class: 'fino', style: { 'margin-top': '8px' } }, `Só com a mediana da história, o erro típico seria de ${num(p.ena.SE?.erro_mediana)} pontos em SE/CO e ${num(p.ena.S?.erro_mediana)} no Sul. Leituras distantes entre si indicam mais incerteza. `, h('a', { href: '#similares' }, 'Ver os anos similares e a chuva que cada um teve'))] : null,
    secao('Chuva por bacia', null, h('div', { class: 'filtros', style: { margin: '8px 0 12px' } },
      segmentos({ rotulo: 'Previsão', valor: conjunto, opcoes: [['nmme', 'NMME'], ['europeus', 'Europeus']].filter(([c]) => p.rodadas[c]), aoMudar: (v) => { conjunto = v; desenhar(); } }),
      segmentos({ rotulo: 'Medida', valor: medida, opcoes: [['pct', '% da média'], ['mm', 'mm']], aoMudar: (v) => { medida = v; desenhar(); } })), alvo),
    mudanca(p),
    secao('Onde a chuva foge da média', null, h('div', { style: { 'margin-top': '8px' } }, painel)),
    secao('Como ler', null, notas([
      'NMME é o conjunto de modelos sazonais da América do Norte; os europeus são ECMWF, Met Office, Météo-France, DWD e CMCC, pelo Copernicus. Saem uma vez por mês.',
      'Quando os dois conjuntos apontam para o mesmo lado, o sinal merece mais confiança. Aqui um sinal conta a partir de 10% fora da média.',
      'A central guarda cada rodada a partir de dezembro de 2026. Com o tempo dará para medir o acerto; por enquanto ele não foi medido.',
      'A chuva observada por mês é a do CHIRPS v3, que junta satélite e pluviômetros. Até 1980, antes do satélite, é a PREC/L da NOAA, levada ao nível do CHIRPS. O mês mais novo entra como preliminar por volta do dia 2 e vira definitivo na terceira semana: em 15 meses, um diferiu do outro em 11 pontos da média; de dezembro a março, em 5.',
      'Em 25 meses conferidos, sem contar os secos, a % da média do CHIRPS ficou a uma distância típica de 6 a 17 pontos da do CPTEC, conforme a bacia; a maior é no Teles Pires. No Norte ele leu setembro e outubro de 2026 bem mais secos: Xingu com 62% e 71%, contra 112% e 90% no CPTEC. Em mm, soma de 16% a 51% mais que o CPTEC: compare em % da média.',
      'O contorno das bacias no mapa é a área em que a média é medida. No Madeira, no São Francisco, no Uruguai e no Tocantins ela para perto de Santo Antônio, Sobradinho, Foz do Chapecó e Tucuruí: a chuva que cai dali até a foz não entra na conta.',
      'Paraná até Itaipu é toda a área rio acima, com Paranaíba, Grande, Tietê e Paranapanema. Tocantins tem usinas que o ONS conta no SE/CO.',
      'A ENA que combina com a chuva sai de uma regressão entre os anos desde 1970: a ENA do mês atual e a chuva do trimestre nas bacias do subsistema, pesadas pela MLT.',
    ]), h('p', { class: 'fino' }, 'Chuva observada: ', creditoChirps(), 'A central modificou os dados: médias em células de 0,5° e por bacia.')),
  ];
}

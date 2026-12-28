// Clima e ENA: matriz de índices por mês, mapa de correlação e o que veio depois de cada episódio.
import { h, dados, num, sinal, MESES, NOMES, CURTOS, SUBS, segmentos, seletor, cabeca, tabela, trocar, gravar, secao, ErroDados } from '../nucleo.js';
import { matriz } from '../graficos.js';
import { mapa, campoDe, correlacao, AMERICA, OCEANOS } from '../mapas.js';
import { FONTE_CHUVA, de, episodio, fatos, mesAno, notas } from '../clima/comum.js';

const LOCAIS = ['SIN', ...SUBS];
// Cor forte só para o que resiste ao controle de falsas descobertas; clara para o que passa sozinho do limite de 5%.
const CLASSES = [
  { cor: 'var(--div-neg3)', nome: 'negativa, firme', tinta: 'var(--tinta-inv)' }, { cor: 'var(--div-neg1)', nome: 'negativa, só acima do limite de 5%' }, { cor: 'var(--div-0)', nome: 'dentro do acaso', tinta: 'var(--tinta2)' },
  { cor: 'var(--div-pos1)', nome: 'positiva, só acima do limite de 5%' }, { cor: 'var(--div-pos3)', nome: 'positiva, firme', tinta: 'var(--tinta-inv)' },
];
const classe = (c) => CLASSES[!c.passa ? 2 : c.r < 0 ? (c.firme ? 0 : 1) : c.firme ? 4 : 3];
const trimestre = (m) => `${MESES[m % 12]} a ${MESES[(m + 2) % 12]}`; // m: primeiro mês, de 0 a 11

function quadro(rel, dim, todos) {
  const quais = rel.linhas.map((_, i) => i).filter((i) => todos || !i || rel.dims[dim][i].some((c) => c?.firme)), k = rel.contagem;
  return matriz({
    titulo: `Índices e a ENA ${de(dim)} nos três meses seguintes`, ref: ['ena.longa', 'clima.roni'], fonte: 'NOAA, UNIFEI, monitor de teleconexões e ONS; cálculo da central', nomeLinhas: 'Índice', linhas: quais.map((i) => rel.linhas[i].nome), colunas: MESES, casas: 2, classes: CLASSES, destaque: rel.mes - 1, alt: 20,
    sub: `Correlação entre anos, de ${rel.desde} em diante, sem a tendência. A coluna é o mês em que se olha, com o que costuma estar publicado no fim dele; o contorno marca o mês atual.`,
    nota: `Nos cinco locais, ${num(k.passam)} das ${num(k.celulas)} células dos índices passam sozinhas do limite de 5%; por acaso passariam umas ${num(k.celulas * 0.05)}. As ${num(k.firmes)} firmes resistem ao controle feito com todas de uma vez, em que se aceita até ${num(100 * rel.falsas)}% de falsas.`,
    tituloCelula: (i, j) => `${rel.linhas[quais[i]].nome}: de ${MESES[j]} para ${trimestre(j + 1)}`,
    celula: (i, j) => {
      const c = rel.dims[dim][quais[i]][j];
      if (!c) return null;
      const q = classe(c);
      return { valor: c.r, cor: q.cor, texto: sinal(c.r, 2), tinta: q.tinta, dica: [[sinal(c.r, 2), 'correlação'], [`±${num(c.limite, 2)}`, 'limite do acaso, 5%'], [num(c.anos), 'anos'], ...(c.passa ? [[c.firme ? 'sim' : 'não', 'resiste ao controle']] : [])] };
    },
  });
}

/** Onde o mar, ou a chuva, anda junto com a ENA ou com um índice. */
async function correlacoes(rel, inicial) {
  const [t, contornos] = await Promise.all([dados('mapa/series'), dados('mapa/contornos'), campoDe('mapa/mar')]); // sem o monitor, para aqui e a seção não aparece
  let alvoSerie = inicial, primeiro = rel.mes % 12, onde = 'mar', antes = 1;
  const alvo = h('div', { style: { 'min-height': '320px' } }), nome = (id) => (NOMES[id] ? `ENA ${de(id)}` : t.indices.find((i) => i.id === id).nome.split(',')[0]);
  /** Um valor por ano no trimestre que começa em `primeiro`. */
  const porAno = () => {
    const anos = t.ano - t.ano0 + 1;
    if (NOMES[alvoSerie]) return Array.from({ length: anos }, (_, a) => t.ena[alvoSerie][primeiro ? a : a - 1]?.[(primeiro + 11) % 12] ?? null); // a ENA guardada em cada mês é a dos três seguintes
    const i = t.indices.find((x) => x.id === alvoSerie), ini = (+i.inicio.slice(0, 4) - t.ano0) * 12 + +i.inicio.slice(5, 7) - 1;
    return Array.from({ length: anos }, (_, a) => { const v = [0, 1, 2].map((k) => i.v[a * 12 + primeiro + k - ini]); return v.some((x) => x == null) ? null : v.reduce((p, q) => p + q, 0) / 3; });
  };
  const desenhar = () => trocar(alvo, async () => {
    const campo = await campoDe(`mapa/${onde}`), meses = (a) => [0, 1, 2].map((k) => (t.ano0 + a) * 12 + primeiro - 3 * antes + k);
    const c = correlacao(campo, porAno(), meses), lim = c.limite || 1, itens = c.r.filter((v) => v != null);
    let peso = 0, passam = 0;
    c.r.forEach((v, i) => { if (v != null) { const w = Math.cos((campo.lat(i) * Math.PI) / 180); peso += w; if (Math.abs(v) > lim) passam += w; } });
    const mapaDe = trimestre((primeiro - 3 * antes + 24) % 12), doMar = onde === 'mar';
    if (!itens.length) return h('p', { class: 'vazio' }, 'Esta série não tem anos suficientes neste trimestre.');
    return mapa({
      titulo: `${nome(alvoSerie)} de ${trimestre(primeiro)} e ${doMar ? 'a temperatura do mar' : 'a chuva'} de ${mapaDe}${antes ? `, ${3 * antes} meses antes` : ''}`,
      sub: `Correlação entre anos, em ${c.anos} anos, sem a tendência. Cor só além do limite de 5% (±${num(lim, 2)}).`, campo, valores: c.r, casas: 2, medida: 'Correlação',
      cores: { itens: [{ nome: '−0,50 ou menos', cor: 'var(--div-neg3)' }, { nome: 'negativa', cor: 'var(--div-neg1)' }, { nome: 'dentro do acaso', cor: 'var(--div-0)' }, { nome: 'positiva', cor: 'var(--div-pos1)' }, { nome: '+0,50 ou mais', cor: 'var(--div-pos3)' }] },
      classe: (v) => (Math.abs(v) <= lim ? 2 : v <= -0.5 ? 0 : v < 0 ? 1 : v < 0.5 ? 3 : 4), area: doMar ? OCEANOS : AMERICA, contornos, bacias: !doMar, unidade: 'de correlação', ref: [NOMES[alvoSerie] ? 'ena.longa' : 'clima.roni', doMar ? 'mar' : 'chuva.bacia'],
      nota: `${num((100 * passam) / peso)}% da área passa do limite. Por acaso passariam 5%, em manchas, porque células vizinhas repetem o mesmo sinal: mancha pequena e isolada não diz nada.`,
      fonte: `${doMar ? 'NOAA, ERSST v5, pelo monitor de teleconexões' : `${FONTE_CHUVA}; contornos do IBGE`}; ${NOMES[alvoSerie] ? 'ENA do ONS' : 'índices das fontes do quadro'}; cálculo da central`,
    });
  });
  const grupos = [...new Set(t.indices.map((i) => i.grupo))].map((g) => ({ grupo: g, itens: t.indices.filter((i) => i.grupo === g).map((i) => [i.id, i.nome]) }));
  await desenhar();
  const el = h('div', {}, h('div', { class: 'filtros', style: { margin: '0 0 12px' } },
    seletor({ rotulo: 'Série', valor: alvoSerie, opcoes: [{ grupo: 'ENA', itens: LOCAIS.map((d) => [d, `ENA ${CURTOS[d]}`]) }, ...grupos], aoMudar: (v) => { alvoSerie = v; desenhar(); } }),
    seletor({ rotulo: 'Trimestre da série', valor: String(primeiro), opcoes: MESES.map((_, m) => [String(m), trimestre(m)]), aoMudar: (v) => { primeiro = +v; desenhar(); } }),
    segmentos({ rotulo: 'Mapa', valor: onde, opcoes: [['mar', 'Temperatura do mar'], ['chuva', 'Chuva']], aoMudar: (v) => { onde = v; desenhar(); } }),
    segmentos({ rotulo: 'Mapa de quando', valor: antes, opcoes: [[0, 'Mesmos meses'], [1, '3 meses antes'], [2, '6 meses antes']], aoMudar: (v) => { antes = v; desenhar(); } })), alvo);
  return el;
}

function episodios(ep) {
  const atual = ep.linhas.find((l) => l.ano === ep.atual), outros = ep.linhas.filter((l) => l !== atual && l.depois.SE != null).sort((a, b) => Math.abs(b.pico) - Math.abs(a.pico));
  const grupo = (k, nome) => LOCAIS.map((d) => ({ id: k + d, nome: CURTOS[d], tipo: 'numero', grupo: nome, valor: (l) => l[k][d] }));
  return tabela({
    nome: `Episódios de ${ep.tipo}`, semOrdem: true, densa: true, ref: ['ena.longa', 'clima.roni'], escolhida: (l) => l === atual, nota: 'ENA em % da MLT. Fonte: NOAA e ONS; até 1999, ENA estimada pela central com a vazão natural do ONS.',
    linhas: [atual, ...outros, { resumo: `Mediana dos ${outros.length} anteriores`, ...ep.mediana }, { resumo: 'Mediana de todos os anos', ...ep.todos }],
    colunas: [
      { id: 'ano', nome: 'Episódio', tipo: 'texto', valor: (l) => l.resumo || episodio(l.ano), ver: (l) => (l.resumo ? h('strong', {}, l.resumo) : episodio(l.ano)) },
      { id: 'pico', nome: 'Máximo do RONI, °C', tipo: 'numero', casas: 2, sinal: true, ver: (l) => (l.resumo ? '' : [sinal(l.pico, 2), h('span', { class: 'fino' }, ` ${mesAno(l.mes_pico)}`)]) },
      ...grupo('antes', `ENA de ${ep.antes}`), ...grupo('depois', `ENA de ${ep.depois} seguinte`),
    ],
  });
}

export default async function climaEna(params) {
  const r = await dados('clima'), ep = r.episodios;
  let dim = NOMES[params.sub] ? params.sub : 'SE', todos = false;
  const alvo = h('div'), desenhar = () => trocar(alvo, async () => quadro(r.relacoes, dim, todos));
  const [mapaDe] = await Promise.all([correlacoes(r.relacoes, dim).catch((e) => { if (e instanceof ErroDados && e.status === 404) return null; throw e; }), desenhar()]);
  return [
    cabeca('Clima e ENA', 'O que cada índice costuma dizer sobre a ENA dos três meses seguintes.', ['ena.longa', 'clima.roni', 'mar']),
    fatos(r.fatos.filter((f) => ['Relação', 'Episódios'].includes(f.tema))),
    h('div', { class: 'filtros', style: { margin: '0 0 12px' } },
      segmentos({ rotulo: 'Subsistema', valor: dim, opcoes: LOCAIS.map((q) => [q, CURTOS[q]]), aoMudar: (v) => { dim = v; gravar({ sub: v }); desenhar(); } }),
      segmentos({ rotulo: 'Índices', valor: todos, opcoes: [[false, 'Com relação firme'], [true, `Todos os ${r.relacoes.linhas.length - 1}`]], aoMudar: (v) => { todos = v; desenhar(); } })),
    alvo, h('p', { class: 'fino', style: { 'margin-top': '8px' } }, 'A primeira linha é a referência: quanto a própria ENA do mês diz sobre os três meses seguintes.'),
    mapaDe ? secao('Mapa de correlação', 'De onde vem o sinal: em que parte do oceano, ou da América do Sul, os anos altos e baixos da série se repetem.', mapaDe) : null,
    secao(`Episódios de ${ep.tipo} desde ${r.relacoes.desde}`, `RONI de ${sinal(ep.tipo === 'El Niño' ? ep.minimo : -ep.minimo, 1)} °C ou mais ${ep.tipo === 'El Niño' ? 'alto' : 'baixo'}, em ordem de força.`, episodios(ep)),
    secao('Como ler', null, notas([
      'Correlação não é previsão. Mesmo +0,60 explica só 36% da variação da ENA entre os anos, e índices parecidos entre si repetem o mesmo sinal.',
      'A conta já considera o atraso com que cada índice é publicado: dois meses para RONI, Atlântico tropical e anticiclone; um para os demais.',
      'Firme quer dizer que a relação dificilmente é sorte depois de olhar todos os índices, locais e meses ao mesmo tempo. Não quer dizer que ela seja forte.',
    ]), h('p', {}, h('a', { href: '#similares' }, 'Ver os anos parecidos com o atual'))),
  ];
}

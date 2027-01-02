// Chuva observada: os mapas do MERGE nas últimas 24 horas e nos últimos 3, 7 e 14 dias, e a diferença entre o que GEFS e ECMWF previam e o que caiu.
import { h, dados, num, sinal, data, dia, ms, segmentos, cabeca, tabela, trocar, secao, aviso, soNaImagem } from '../nucleo.js';
import { matriz } from '../graficos.js';
import { mapas, abrir, classeDe, AMERICA, CHUVA_CAIU, CHUVA_DIA, CHUVA_ERRO } from '../mapas.js';
import { CC_BY, comSubsistema, fatos, fora, notas, opcional } from '../clima/comum.js';

const NOMES = { gefs: 'GEFS', ecmwf: 'ECMWF' }, FONTE = 'INPE/CPTEC (MERGE)', CONTAS = 'contornos do IBGE; cálculo da central';
const PARADA = 2.5 * 864e5; // o dia fica pronto na manhã dele: depois de dois dias e meio do começo dele, já era para haver outro
const tamanho = (p) => (p.dias === 1 ? '24 horas' : `${p.dias} dias`), ultimos = (p) => (p.dias === 1 ? 'nas últimas 24 horas' : `nos últimos ${p.dias} dias`);
const das9as9 = (p) => `9h de ${dia(p.inicio)} a 9h de ${dia(p.fim)}`;
const fonteDe = (q) => (q.montados.length ? `${FONTE} e NOAA (GFS)` : FONTE);
const modelos = (p) => Object.keys(NOMES).filter((m) => p.modelos[m]);
const fontesDe = (q, p) => { const noaa = [q.montados.length && 'GFS', p.modelos.gefs && 'GEFS'].filter(Boolean); return `${[FONTE, noaa.length && `NOAA (${noaa.join(' e ')})`, p.modelos.ecmwf && 'ECMWF'].filter(Boolean).join(', ')}; ${CONTAS}`; };
const inteiro = (v) => (v == null ? null : Math.round(v) + 0); // o + 0 tira o sinal de −0
/** Previsto menos observado, os dois já em mm inteiros: a diferença fecha com os números mostrados. */
const menos = (previsto, caiu) => (previsto == null || caiu == null ? null : inteiro(previsto) - inteiro(caiu));
const emCada = (mm, f) => Object.fromEntries(Object.entries(mm).map(([b, v]) => [b, f(v, b)]));
const juntar = (v) => v.join(', ').replace(/, ([^,]*)$/, ' e $1');
/** O contorno do Paraná não inclui as bacias de cima, que têm o número delas; a média até Itaipu, das tabelas, inclui. A imagem leva a explicação junto. */
const doParana = (o, valores) => `No Paraná, o número é só o da área desenhada, sem Paranaíba, Grande, Tietê e Paranapanema. Com as quatro, ${o} até Itaipu foi de ${juntar(valores)}.`;
const ainda = (q) => `${q.montados.map(dia).join(' e ')} ${q.montados.length > 1 ? 'ainda são' : 'ainda é'} MERGE+GFS`;
/** O aviso do alto da página, para a imagem que sai dela. */
const ressalva = (q) => (q.montados.length ? soNaImagem(` ${ainda(q)}: 6 das 24 horas são previsão, e a soma costuma ser menor que a do MERGE do dia.`) : null);

/** Um campo por período, com a escala de cada um. O número chega como raiz quadrada, com o sinal. */
const campoDe = (t, c) => { const campo = abrir({ ...t, ...c }); return { campo, mm: (k, i) => { const r = campo.valor(campo.inicio + k, i); return r == null ? null : r * Math.abs(r) * c.escala[k] ** 2; } }; };
const celulas = (c, f) => Array.from({ length: c.campo.n }, (_, i) => f(i));

function quantoChoveu(q, t, contornos) {
  const c = campoDe(t.desenho, t.desenho), inteiros = q.periodos.map((p, k) => ({ p, k })).filter(({ p }) => p.observado);
  return mapas({
    titulo: 'Quanto choveu', colunas: 2, sub: ['Chuva somada em cada período, em mm. O número é a média da área de cada bacia. Linha forte: bacias; linha fina: estados.', ressalva(q)], cores: CHUVA_CAIU, area: AMERICA, contornos, bacias: true, unidade: 'mm', casas: 0, sinal: false, medida: 'Chuva', ref: q.ref, fonte: `${fonteDe(q)}; ${CONTAS}`,
    nota: doParana('a média', inteiros.map(({ p }) => `${num(p.observado.PARANA)}\u00a0mm em ${tamanho(p)}`)),
    itens: inteiros.map(({ p, k }) => ({ titulo: p.dias === 1 ? 'Últimas 24 horas' : `Últimos ${p.dias} dias`, sub: das9as9(p), campo: c.campo, valores: celulas(c, (i) => c.mm(k, i)), numeros: emCada(t.numeros.observado[k], inteiro) })),
  });
}

const porBacia = (q, op) => matriz({ ref: q.ref, fonte: `${fonteDe(q)}; ${CONTAS}`, linhas: q.bacias.map(comSubsistema), nomeLinhas: 'Bacia', alt: 24, casas: 1, ...op });
const quadradinho = (classes, v, dica) => (v == null ? null : { valor: v, texto: num(v), cor: classes.itens[classeDe(classes, v)].cor, tinta: classes.itens[classeDe(classes, v)].tinta, dica: [[`${num(v, 1)} mm`, ''], ...dica] });

/** As somas dos mapas, na média de cada bacia e com as cores deles. */
const somas = (q) => porBacia(q, {
  titulo: 'Soma por bacia', sub: ['Chuva média na área, em mm.', ressalva(q)], colunas: q.periodos.map(tamanho), curtas: q.periodos.map((p) => (p.dias === 1 ? '24h' : `${p.dias}d`)), classes: CHUVA_CAIU.itens,
  tituloCelula: (i, k) => `${q.bacias[i].nome}, ${ultimos(q.periodos[k]).slice(4)}`, celula: (i, k) => quadradinho(CHUVA_CAIU, q.periodos[k].observado?.[q.bacias[i].id], [[das9as9(q.periodos[k]), '']]),
});

const porDia = (q) => porBacia(q, {
  titulo: 'Chuva por bacia, dia a dia', sub: ['Chuva média na área, em mm. Cada dia vai das 9h da véspera às 9h dele, em Brasília.', ressalva(q)], colunas: q.diario.dias.map(dia), curtas: q.diario.dias.map((d) => dia(d).slice(0, 2)), classes: CHUVA_DIA.itens, folga: 2,
  tituloCelula: (i, k) => `${q.bacias[i].nome}, ${dia(q.diario.dias[k])}`, celula: (i, k) => quadradinho(CHUVA_DIA, q.diario.mm[q.bacias[i].id][k], q.montados.includes(q.diario.dias[k]) ? [['MERGE+GFS', '6 das 24 horas são previsão']] : []),
});

function erro(q, t, contornos, k) {
  const p = q.periodos[k], obs = campoDe(t.grade, t.observado), falta = Object.keys(NOMES).filter((m) => !p.modelos[m]);
  return mapas({
    titulo: `Anomalia ${ultimos(p)}: previsto menos observado`, colunas: 2, sub: [`De ${das9as9(p)}, em mm. Verde: o modelo previu mais chuva do que caiu. Marrom: previu menos. O número é a diferença na média da área de cada bacia.`, ressalva(q)], cores: CHUVA_ERRO[p.dias], area: AMERICA, contornos, bacias: true, unidade: 'mm', casas: 0, medida: 'Previsto menos observado',
    ref: [q.ref, ...modelos(p).map((m) => p.modelos[m].ref)], fonte: fontesDe(q, p),
    nota: doParana('a diferença', modelos(p).map((m) => `${sinal(menos(p.modelos[m].mm.PARANA, p.observado.PARANA))}\u00a0mm no ${NOMES[m]}`)) + falta.map((m) => ` Ainda sem a rodada de ${dia(p.inicio)} do ${NOMES[m]}.`).join(''),
    itens: modelos(p).map((m) => {
      const c = campoDe(t.grade, t.modelos[m]), dif = (i) => inteiro(c.mm(k, i)), caiu = (i) => inteiro(obs.mm(k, i)); // números inteiros: previsto menos observado fecha na tela
      return { titulo: `${NOMES[m]} menos MERGE`, sub: `Rodada de ${dia(p.modelos[m].rodada)}, 00Z`, campo: c.campo, valores: celulas(c, dif), numeros: emCada(t.numeros[m][k], (v, b) => menos(v, t.numeros.observado[k][b])), extra: (i) => [[`${num(Math.max(0, caiu(i) + dif(i)))} mm`, 'previstos'], [`${num(caiu(i))} mm`, 'observados']] };
    }),
  });
}

function erroPorBacia(q, p) {
  const caiu = (b) => Math.round(p.observado[b.id]), n = (id, nome, valor, grupo, extra) => ({ id, nome, tipo: 'numero', casas: 0, valor, grupo, ...extra });
  return tabela({
    nome: `Previsto e observado ${ultimos(p)}, por bacia`, semOrdem: true, linhas: q.bacias, ref: [q.ref, ...modelos(p).map((m) => p.modelos[m].ref)],
    nota: `Média na área de cada bacia, de ${das9as9(p)}. A % usa os valores sem arredondar e só aparece onde choveu 1 mm por dia ou mais. Fonte: ${fontesDe(q, p)}.`,
    colunas: [{ id: 'nome', nome: 'Bacia', tipo: 'texto', valor: comSubsistema }, n('obs', 'Observado, mm', caiu, 'MERGE', { ver: (b) => h('strong', {}, num(caiu(b))) }), ...modelos(p).flatMap((m) => {
      const previu = (b) => Math.round(p.modelos[m].mm[b.id]), g = `${NOMES[m]}, rodada de ${dia(p.modelos[m].rodada)}`;
      return [n(`${m}mm`, 'Previsto, mm', previu, g), n(`${m}dif`, 'Diferença, mm', (b) => previu(b) - caiu(b), g, { sinal: true }), n(`${m}pct`, 'Diferença, %', (b) => (p.observado[b.id] < p.dias ? null : (100 * (p.modelos[m].mm[b.id] - p.observado[b.id])) / p.observado[b.id]), g, { sinal: true })];
    })],
  });
}

const quanto = (m) => (m ? ` Nos últimos ${m.dias} dias que têm os dois, o montado somou ${num(m.pct)}% do MERGE do dia, na média das bacias.` : '');

const comoLer = (q) => [
  'As “últimas 24 horas” são o último dia completo, das 9h às 9h de Brasília, e não as 24 horas até agora. É o mesmo dia dos pluviômetros.',
  'O MERGE junta a chuva que os satélites veem com a que os pluviômetros medem, em células de 11 km. Nos mapas de quanto choveu, a central usa células de 28 km; nas contas por bacia e na anomalia, de 55 km.',
  `O INPE publica o dia por volta das 13h20 e o refaz antes da meia-noite. Até lá, o último dia é o MERGE+GFS, que fica pronto perto das 7h30: 18 horas do MERGE por hora, até as 3h, e as 6 seguintes, até as 9h, previstas pelo GFS das 00Z.${quanto(q.montagem)}`,
  'A anomalia compara cada período com a rodada das 00Z de antes dele: a de 7 dias atrás para os últimos 7 dias. Por isso ela costuma crescer com o período.',
  'GEFS e ECMWF chovem mais do que o MERGE mede: em 101 rodadas conferidas, cerca de 30% a mais nos dias 1 a 7 e 45% a mais nos dias 8 a 14. Um pouco de verde é o comum deles.',
  'O previsto é a média dos cenários, mais espalhada que a chuva de verdade. Em volta de um temporal, o mapa fica marrom no centro e verde nos lados mesmo quando a bacia recebeu o que se previa: para a bacia, use o número escrito nela ou a tabela.',
  ['Em ', h('a', { href: '#chuva' }, 'Chuva nos próximos 15 dias'), ', os dias que já passaram vêm de outra fonte, a análise de pluviômetros da NOAA, que costuma somar de 10% a 15% menos que o MERGE nas bacias.'],
  'O contorno das bacias é a área em que a média é medida, e cada número do mapa é o da área em que está escrito. Nas tabelas, Paraná até Itaipu inclui Paranaíba, Grande, Tietê e Paranapanema, como na ENA dele: por isso o número é outro.',
];

export default async function chuvaObservada() {
  const q = await opcional('chuva-observada');
  if (!q) return [cabeca('Chuva observada'), aviso('atencao', h('strong', {}, 'Ainda sem a chuva do MERGE. '), 'Atualize a central para baixar.')];
  const [t, contornos] = await Promise.all([dados('mapa/chuva-observada'), dados('mapa/contornos')]);
  const falta = [...new Set(q.periodos.flatMap((p) => p.falta))].sort(), prontos = q.periodos.map((p, k) => ({ p, k })).filter(({ p }) => p.observado && modelos(p).length);
  let k = (prontos.find(({ p }) => p.dias === 7) || prontos[0])?.k;
  const alvo = h('div'), desenhar = () => trocar(alvo, async () => h('div', { class: 'pilha' }, erro(q, t, contornos, k), erroPorBacia(q, q.periodos[k])));
  if (prontos.length) await desenhar();
  return [
    cabeca('Chuva observada', 'O que já choveu, pelo MERGE do INPE, e quanto o GEFS e o ECMWF erraram.', q.ref),
    Date.now() - ms(q.ate) > PARADA ? aviso('atencao', h('strong', {}, `A chuva observada parou em ${data(q.ate)}. `), 'Os períodos acabam nesse dia, e não hoje. Veja em ', h('a', { href: '#fontes' }, 'Fontes'), ' se o INPE está fora do ar.') : null,
    q.montados.length ? aviso('neutro', h('strong', {}, `${ainda(q)}. `), `São 18 horas medidas, até as 3h, e 6 previstas pelo GFS, até as 9h. O MERGE do dia entra no lugar quando o INPE publica, por volta das 13h20.${quanto(q.montagem)}`) : null,
    falta.length ? aviso('atencao', h('strong', {}, `O MERGE de ${falta.map(dia).join(', ')} não saiu. `), 'Os períodos que passam por esses dias ficam de fora até o INPE publicar.') : null,
    fatos(q.fatos), quantoChoveu(q, t, contornos), h('div', { class: 'grade um-dois alinhada', style: { 'margin-top': '32px' } }, somas(q), porDia(q)),
    secao('O que se previa e o que caiu', 'Cada período contra a rodada das 00Z de antes dele.', ...(prontos.length ? [h('div', { class: 'filtros', style: { margin: '8px 0 12px' } },
      segmentos({ rotulo: 'Período', valor: k, opcoes: prontos.map(({ p, k: i }) => [i, p.dias === 1 ? 'Últimas 24 horas' : tamanho(p)]), aoMudar: (v) => { k = v; desenhar(); } })), alvo] : [h('p', { class: 'vazio' }, 'Ainda sem a rodada do GEFS e do ECMWF de antes destes dias.')])),
    secao('Como ler', null, notas(comoLer(q)), h('p', { class: 'fino' }, 'Chuva observada: ', fora('https://ftp.cptec.inpe.br/modelos/tempo/MERGE/GPM', 'MERGE'), ', do INPE/CPTEC (', fora('https://doi.org/10.1175/2010WAF2222325.1', 'Rozante e outros, 2010'), '), licença ', fora(CC_BY, 'CC BY 4.0'), '. GFS e GEFS: NOAA, domínio público. ',
      q.periodos.some((p) => p.modelos.ecmwf) ? [`Previsão do ECMWF: Copyright © ${q.ate.slice(0, 4)} European Centre for Medium-Range Weather Forecasts, `, fora('https://www.ecmwf.int', 'www.ecmwf.int'), ', licença ', fora(CC_BY, 'CC BY 4.0'), '. O ECMWF não responde por erro ou omissão nos dados. '] : null,
      'A central modificou os dados: somas por período, médias por bacia e células maiores.')),
  ];
}

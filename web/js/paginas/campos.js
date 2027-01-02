// Campos meteorológicos: os sistemas do tempo que o GFS e o ECMWF põem na América do Sul nos próximos 14 dias, a chuva que cada um leva às bacias e o que a segura.
import { h, s, dados, num, dia, data, ms, iso, segmentos, cabeca, tabela, trocar, gravar, secao, aviso, pe } from '../nucleo.js';
import { area, matriz, legenda, moldura, cabecaDePainel, botaoImagem, mostrarDica, esconderDica, largura } from '../graficos.js';
import { calor } from '../calor.js';
import { posicao, CHUVA_DIA, CHUVA_SOMA } from '../mapas.js';
import { carta, quadroDe, classesDe, calculado, alisar, porFaixa, porDono, faixaDe, tom, misturar, escurecer, rgb, tintaSobre, simbolo, SIMBOLOS } from '../carta.js';
import { CC_BY, comSubsistema, fatos, fora, notas, opcional } from '../clima/comum.js';

const DIAS = 14, SEMANA = ['dom.', 'seg.', 'ter.', 'qua.', 'qui.', 'sex.', 'sáb.'], PARADA = 2.2 * 864e5; // a rodada das 00Z chega na manhã do dia dela: depois disso, já era para haver outra
const SISTEMAS = { frente: 'Frente', ciclone: 'Ciclone', corredor: 'Corredor de umidade', vcan: 'VCAN', bolivia: 'Alta da Bolívia', jato: 'Jato em altitude', outros: 'Convecção local e outros' };
// O que costuma estar por cima onde o ar desce: a letra no quadro das bacias e o nome.
const SEGURAM = { vcan: ['V', 'VCAN'], corredor: ['C', 'corredor de umidade ao norte'], frente: ['F', 'ar frio atrás da frente'], bloqueio: ['B', 'bloqueio'], dorsal: ['D', 'dorsal de passagem'], alta: ['A', 'alta pressão à superfície'] };
const FONTE = 'NOAA (GFS) e ECMWF; cálculo da central', FONTE_MAPA = 'NOAA (GFS) e ECMWF; contornos da Natural Earth e do IBGE; cálculo da central';
const comSemana = (d) => `${SEMANA[new Date(ms(d)).getUTCDay()]}, ${dia(d)}`, comAno = (d) => `${SEMANA[new Date(ms(d)).getUTCDay()]}, ${data(d)}`;
const maiuscula = (t) => t[0].toUpperCase() + t.slice(1), somar = (v) => v.reduce((a, b) => a + b, 0), kmh = (v) => 3.6 * v, hPa = (v) => String(Math.round(v)); // pressão se escreve sem o ponto de milhar

// ---------------------------------------------------------------- cores e classes

const classes = (limites, cores, nomes) => ({ limites, itens: nomes.map((nome, i) => ({ nome, cor: `var(--${cores[i]})`, tipo: 'coluna' })) });
const UMIDADE = classes([50, 70, 80, 90], ['ur1', 'ur2', 'ur3', 'ur4', 'ur5'], ['até 50%', '50 a 70%', '70 a 80%', '80 a 90%', '90% ou mais']);
const VENTO = classes([60, 100, 130, 180, 230], ['vento1', 'vento2', 'vento3', 'vento4', 'vento5'], ['60 a 100 km/h', '100 a 130', '130 a 180', '180 a 230', '230 km/h ou mais']); // até 60 km/h, sem cor
const ALTURA = classes([-150, -75, -25, 25, 75, 150], ['div-pos3', 'div-pos2', 'div-pos1', 'div-0', 'div-neg1', 'div-neg2', 'div-neg3'], ['−150 m ou menos', '−150 a −75', '−75 a −25', 'perto da média', '+25 a +75', '+75 a +150', '+150 m ou mais']);
const VERTICAL = classes([-5, -2, -0.5, 0.5, 1, 2], ['umido3', 'umido2', 'umido1', 'div-0', 'seco1', 'seco2', 'seco3'], ['sobe 5 hPa/h ou mais', '2 a 5', '0,5 a 2', 'quase parado', 'desce 0,5 a 1', '1 a 2', '2 hPa/h ou mais']);
const paleta = (c) => c.itens.map((i) => tom(i.cor.slice(4, -1)));
// De que sistema é a chuva diz a cor; quanto choveu, o tom dela. Abaixo do primeiro limite, sem cor. As sete cores se separam nos três tons também para quem não distingue bem o
// vermelho do verde: mais claro que isto, não. "Outros" tem os tons dele.
const TONS = [(c) => misturar(c, 0.65), (c) => c, (c) => escurecer(c, 0.35)];
const POR_DIA = { limites: [1, 10, 25], nomes: ['tom claro: 1 a 10 mm', 'médio: 10 a 25 mm', 'escuro: 25 mm ou mais'] }, POR_PERIODO = { limites: [5, 50, 100], nomes: ['tom claro: 5 a 50 mm', 'médio: 50 a 100 mm', 'escuro: 100 mm ou mais'] };
const corDe = (id) => tom(`--sis-${id}`), tomDe = (id, k) => (id === 'outros' ? corDe(['outros-claro', 'outros', 'outros-escuro'][k]) : TONS[k](corDe(id)));
const legendaDeSistemas = () => Object.entries(SISTEMAS).map(([id, nome]) => ({ nome, cor: rgb(corDe(id)), tipo: 'coluna' }));
const legendaDeTons = (c) => c.nomes.map((nome, k) => ({ nome, cor: rgb(misturar(tom('--tinta2'), [0.4, 0.7, 1][k])), tipo: 'coluna' }));

// ---------------------------------------------------------------- as rodadas e os dias

/** O quadro 0 é o começo da rodada, 1 a 14 são os dias e 15 a 17, as médias dos períodos. Se um modelo está atrasado, o mesmo dia fica em outro quadro dele. */
function agenda(q) {
  const modelos = Object.keys(q.modelos), base = modelos.map((m) => q.modelos[m].rodada).sort().at(-1);
  const atraso = (m) => Math.round((ms(base) - ms(q.modelos[m].rodada)) / 864e5), em = (d, n) => iso(ms(d) + n * 864e5);
  return {
    q, modelos, base, atraso, data: (m, i) => em(q.modelos[m].rodada, i), dia: (k) => em(base, k), rodada: (m) => `${q.modelos[m].nome}, rodada de ${dia(q.modelos[m].rodada)}, 00Z`,
    quadro: (m, k) => (k > DIAS ? k : k + atraso(m) > DIAS ? null : k + atraso(m)), periodo: (i) => q.periodos[i - DIAS - 1],
    persiste: (m, i) => i <= DIAS && q.modelos[m].zcas.some(([a, b]) => i >= a && i <= b),
  };
}
const nomeDoQuadro = (c, k) => (k > DIAS ? `dias ${c.periodo(k).join(' a ')}` : comAno(c.dia(k)));
/** `conta`: o que se faz com as horas do dia da chuva, somar ou tirar a média. Sem ela, o mapa é de um instante. */
function quando(c, m, i, conta) {
  const d = (n) => dia(c.data(m, n));
  if (i <= DIAS) return conta ? `${conta === 'Média' ? 'Média das' : 'Das'} 9h de ${d(i - 1)} às 9h de ${d(i)}, em Brasília` : `00Z de ${d(i)}: 21h de ${d(i - 1)} em Brasília`;
  const [de, ate] = c.periodo(i);
  return conta ? `${conta} das 9h de ${d(de - 1)} às 9h de ${d(ate)}, em Brasília` : `Média de ${d(de)} a ${d(ate)}`;
}

// ---------------------------------------------------------------- o que cada mapa mostra

const RUMOS = ['norte', 'nordeste', 'leste', 'sudeste', 'sul', 'sudoeste', 'oeste', 'noroeste'], rumo = (u, v) => RUMOS[Math.round(((Math.atan2(-u, -v) * 180) / Math.PI + 360) / 45) % 8];
const vento = (u, v, lat, lon) => { const [a, b] = [u.em(lat, lon), v.em(lat, lon)]; return [`${num(kmh(Math.hypot(a, b)))} km/h`, `vento de ${rumo(a, b)}`]; };
const ALTO = ['–', 'o chão passa de 850 hPa aqui'];
/** O vento, a umidade e a pressão do chão em 850 hPa, em um quadro. */
function baixosNiveis(t, m, i) {
  const g = t['850'].grade, x = t['850'].modelos[m], abre = (n) => quadroDe(x[n], g, i), chao = quadroDe(t['850'].chao, t['850'].chao.grade, 0);
  return { u: abre('u850'), v: abre('v850'), ur: abre('rh850'), chao };
}
const umidade = (ur) => ({ campos: [ur], paleta: paleta(UMIDADE), pintor: porFaixa(UMIDADE.limites) });

/** rotas: os campos que o mapa pede; montar: o que a carta pinta e traça; mostrar: os sistemas por cima; conta: o mapa é do dia inteiro da chuva, e não das 00Z; quadro: a tabela dele, se não é a dos sistemas. */
const MAPAS = {
  sistemas: {
    nome: 'Sistemas atuantes', rotas: ['850', 'superficie'], classes: UMIDADE, simbolos: ['corredor', 'frente', 'parada', 'jato', 'jbn', 'cavado', 'bolivia', 'vcan', 'bloqueio', ['isolinha', 'Pressão ao nível do mar, em hPa'], ['corrente', 'Vento em 850 hPa']], mostrar: ['corredor', 'jatos', 'jbn', 'cavados', 'frentes', 'bolivia', 'vcan', 'bloqueio', 'baixas', 'altas'],
    sub: 'Os sistemas que a central achou, sobre a umidade em 850 hPa no continente, a pressão ao nível do mar e o vento em 850 hPa. A: centro de alta pressão. B: de baixa.',
    montar(t, m, i) {
      const { u, v, ur, chao } = baixosNiveis(t, m, i), p = alisar(quadroDe(t.superficie.modelos[m].msl, t.superficie.grade, i));
      return { ...umidade(ur), soTerra: true, chao, correntes: { u, v, leve: true }, isolinhas: { campo: p, passo: 4, rotulo: hPa }, ler: (lat, lon) => [[`${hPa(p.em(lat, lon))} hPa`, 'ao nível do mar'], ...(chao.em(lat, lon) < 850 ? [ALTO] : [[`${num(ur.em(lat, lon))}%`, 'de umidade em 850 hPa'], vento(u, v, lat, lon)])] };
    },
  },
  altitude: {
    nome: 'Altos níveis (250 hPa)', rotas: ['250'], classes: VENTO, simbolos: ['jato', 'bolivia', 'vcan', ['corrente', 'Vento em 250 hPa']], mostrar: ['jatos', 'bolivia', 'vcan', 'divergencia'],
    sub: 'Vento perto de 11 km de altura, onde ficam o jato, a Alta da Bolívia e o VCAN. Sem cor, até 60 km/h.',
    montar(t, m, i) {
      const g = t['250'].grade, x = t['250'].modelos[m], u = quadroDe(x.u250, g, i), v = quadroDe(x.v250, g, i), forca = calculado(u.v, g, (p) => kmh(Math.hypot(u.v[p], v.v[p])));
      return { campos: [forca], paleta: paleta(VENTO), pintor: porFaixa(VENTO.limites, true), correntes: { u, v, minimo: 2 }, ler: (lat, lon) => [vento(u, v, lat, lon)] };
    },
  },
  medios: {
    nome: 'Níveis médios (500 hPa)', rotas: ['500'], classes: ALTURA, simbolos: ['cavado', 'bloqueio', ['isolinha', 'Altura do nível, em decâmetros']], mostrar: ['cavados', 'bloqueio', 'centros500'],
    sub: 'Altura do nível de 500 hPa, perto de 5,8 km: linhas a cada 4 decâmetros e, em cor, a diferença para a média da mesma latitude no mapa. Azul: cavado. Vermelho: dorsal.',
    montar(t, m, i) {
      const g = t['500'].grade, x = t['500'].modelos[m], z = alisar(quadroDe(x.z500, g, i)), d = alisar(quadroDe(x.desvio500, g, i));
      return { campos: [d], paleta: paleta(ALTURA), pintor: porFaixa(ALTURA.limites), isolinhas: { campo: z, passo: 40, rotulo: (v) => num(v / 10), fio: 1.1 }, ler: (lat, lon) => { const v = Math.round(d.em(lat, lon)); return [[`${num(z.em(lat, lon))} m`, 'de altura'], [`${v > 0 ? '+' : ''}${num(v)} m`, 'contra a média da latitude']]; } };
    },
  },
  baixos: {
    nome: 'Baixos níveis (850 hPa)', rotas: ['850'], classes: UMIDADE, simbolos: ['corredor', 'frente', 'parada', 'jbn', ['corrente', 'Vento em 850 hPa']], mostrar: ['corredor', 'jbn', 'frentes', 'baixas', 'altas'],
    sub: 'Umidade e vento perto de 1,5 km de altura, por onde a umidade da Amazônia chega ao Sul e ao Sudeste. Cinza: o chão passa desse nível. A e B: centros de alta e de baixa pressão ao nível do mar.',
    montar(t, m, i) { const { u, v, ur, chao } = baixosNiveis(t, m, i); return { ...umidade(ur), chao, correntes: { u, v }, ler: (lat, lon) => (chao.em(lat, lon) < 850 ? [ALTO] : [[`${num(ur.em(lat, lon))}%`, 'de umidade'], vento(u, v, lat, lon)]) }; },
  },
  vertical: {
    nome: 'Movimento vertical (500 hPa)', rotas: ['vertical', 'superficie'], conta: 'Média', classes: VERTICAL, simbolos: ['bloqueio', 'corredor', 'frente', 'parada', 'vcan', ['isolinha', 'Isóbara de 1016 hPa, a borda das altas pressões']], mostrar: ['bloqueio', 'corredor', 'frentes', 'vcan', 'altas'],
    sub: (media) => `Onde o ar desce, perto de 5,8 km de altura, o céu limpa e chove menos. Por cima, ${media ? 'na média do período' : 'às 00Z'}, o que costuma segurar a chuva. A: centro de alta pressão.`,
    montar(t, m, i, c) {
      const v = alisar(quadroDe(t.vertical.modelos[m].vertical, t.vertical.grade, i - 1, (x) => Math.sign(x) * x * x)), g = t.superficie.grade, p = alisar(quadroDe(t.superficie.modelos[m].msl, g, i)), chao = quadroDe(t.vertical.chao, t.vertical.chao.grade, 0), { desce, isobara } = c.q.limites;
      return { campos: [v], paleta: paleta(VERTICAL), pintor: porFaixa(VERTICAL.limites), semCheio: true, isolinhas: { campo: calculado(p.v, g, (k) => p.v[k] - isobara), passo: 1e6, rotulo: () => hPa(isobara), fio: 1.6, fora: (lat, lon) => lon < -62 && chao.em(lat, lon) < 900 },
        ler: (lat, lon) => { const x = v.em(lat, lon); return [[`${num(Math.abs(x), 1)} hPa/h`, x >= desce ? 'o ar desce' : x <= -desce ? 'o ar sobe' : 'quase parado']]; } };
    },
    quadro(c, m, i) {
      const q = c.q.modelos[m], media = i > DIAS, [de, ate] = media ? c.periodo(i) : [i, i], dias = Array.from({ length: ate - de + 1 }, (_, k) => de + k - 1);
      return [[['Bacia', 'texto'], ['hPa/h, positivo desce', 'numero', 1], ['Para onde o ar vai', 'texto'], [media ? 'Dias em que desce' : 'O que está por cima', 'texto'], ['Chuva, mm', 'numero', 1]],
        c.q.bacias.map((b, n) => { const v = q.vertical[i - 1][n]; return [b.nome, v, rumoDoAr(c, v), media ? `${dias.filter((d) => q.seco[d][n] != null).length} de ${dias.length}` : porCima(c, q.seco[i - 1][n]), somar(q.bacias[i - 1].map((y) => y[n]))]; })];
    },
  },
  origem: {
    nome: 'Chuva por sistema', rotas: ['chuva'], chuva: true, conta: 'Soma', simbolos: [], mostrar: ['corredor', 'frentes', 'ciclones', 'bolivia', 'vcan'],
    sub: (media) => `A cor é o sistema que mais trouxe chuva a cada ponto, e o tom, quanto choveu. Os símbolos são os ${media ? 'da média do período, só dos sistemas que trouxeram chuva' : 'das 00Z, no meio do dia'}. A barra soma a área das 13 bacias.`,
    montar(t, m, i, c) {
      const g = t.chuva.grade, x = t.chuva.modelos[m], mm = quadroDe(x.mm, g, i - 1), dono = classesDe(x.classe, g, i - 1), ids = Object.keys(SISTEMAS), { limites } = i > DIAS ? POR_PERIODO : POR_DIA;
      // na média de um período pode aparecer um corredor que nenhum dia teve: sem chuva dele no mapa, o contorno só confundiria
      const pintado = new Set(), minimo = Math.sqrt(limites[0]); if (i > DIAS) mm.v.forEach((v, p) => { if (v >= minimo) pintado.add(ids[dono.v[p]]); });
      return { ...(i > DIAS ? { mostrar: new Set(Object.entries({ corredor: 'corredor', ciclones: 'ciclone', bolivia: 'bolivia', vcan: 'vcan' }).filter(([, id]) => pintado.has(id)).map(([n]) => n)) } : {}), campos: [mm], paleta: ids.flatMap((id) => [0, 1, 2].map((k) => tomDe(id, k))), pintor: porDono(dono, limites.map(Math.sqrt)), semCheio: true, tituloPartes: 'De onde vem a chuva na área das 13 bacias', partes: ids.map((id, k) => ({ nome: SISTEMAS[id], cor: corDe(id), valor: c.q.modelos[m].partes[i - 1][k] })),
        ler: (lat, lon) => { const id = ids[dono.perto(lat, lon)]; return [[`${num(Math.max(0, mm.em(lat, lon)) ** 2)} mm`, ''], [null, SISTEMAS[id], rgb(corDe(id)), 'cheia']]; } };
    },
  },
  chuva: {
    nome: 'Chuva em mm', rotas: ['chuva'], chuva: true, conta: 'Soma', simbolos: [], mostrar: [], sub: 'Chuva somada, em mm. O número é a média na área de cada bacia.',
    montar(t, m, i, c) {
      const g = t.chuva.grade, mm = quadroDe(t.chuva.modelos[m].mm, g, i - 1), cores = i > DIAS ? CHUVA_SOMA : CHUVA_DIA, n = c.q.modelos[m].numeros[i - 1];
      return { campos: [mm], paleta: paleta(cores), pintor: porFaixa(cores.limites.map(Math.sqrt)), estados: true, numeros: Object.fromEntries(c.q.bacias.map((b, k) => [b.id, num(n[k])])), ler: (lat, lon) => [[`${num(Math.max(0, mm.em(lat, lon)) ** 2)} mm`, '']] };
    },
  },
};

const rumoDoAr = (c, v) => (v >= c.q.limites.desce ? 'desce' : v <= -c.q.limites.desce ? 'sobe' : 'quase parado');
/** O que está por cima de uma bacia, por extenso. `x`: as posições em q.seguram, '' se o ar desce sem nada claro por cima, null se não desce. */
const porCima = (c, x) => (x == null ? '' : x ? [...x].map((k) => SEGURAM[c.q.seguram[k]][1]).join(', ') : 'nenhum sistema claro');

/** Os sistemas de um quadro em linhas: o que é, onde está e quanto mede. */
function lista(x, mostrar, persiste) {
  const em = ([lon, lat]) => posicao(lat, lon), linha = (l) => `de ${em(l[0])} a ${em(l.at(-1))}`, ver = (n) => mostrar.includes(n), saida = [];
  if (ver('corredor') && x.corredor) saida.push([persiste ? 'Corredor de umidade, com o padrão da ZCAS' : 'Corredor de umidade', linha(x.corredor), '']);
  if (ver('bloqueio') && x.dorsal?.parada) saida.push(['Bloqueio', em([x.dorsal.lon, x.dorsal.lat]), `+${x.dorsal.m} m`]);
  if (ver('frentes')) for (const f of x.frentes) saida.push([f.tipo === 'fria' ? 'Frente fria' : 'Frente estacionária', linha(f.linha), '']);
  for (const b of x.baixas) if (ver('baixas') || (ver('ciclones') && b.nome === 'ciclone')) saida.push([{ ciclone: 'Ciclone', termica: 'Baixa térmica', sotavento: 'Baixa ao pé dos Andes' }[b.nome], em([b.lon, b.lat]), `${b.hpa} hPa`]);
  if (ver('altas')) for (const a of x.altas) saida.push(['Alta pressão', em(a), `${a[2]} hPa`]);
  if (ver('bolivia') && x.bolivia) saida.push(['Alta da Bolívia', em(x.bolivia), `${num(kmh(x.bolivia[2]))} km/h de giro`]);
  if (ver('vcan') && x.vcan) saida.push(['VCAN', em(x.vcan), `${num(kmh(x.vcan[2]))} km/h de giro`]);
  if (ver('jatos')) for (const j of x.jatos) saida.push([`Jato ${j.nome}`, linha(j.linha), `até ${num(kmh(j.max))} km/h`]);
  if (ver('divergencia') && x.divergencia) saida.push(['Divergência em altitude', em(x.divergencia), '']);
  if (ver('jbn') && x.jbn) saida.push(['Jato de baixos níveis', linha(x.jbn.linha), `até ${num(kmh(x.jbn.max))} km/h`]);
  if (ver('cavados')) for (const l of x.cavados) saida.push(['Cavado em 500 hPa', linha(l), '']);
  if (ver('centros500')) { for (const a of x.altas500) saida.push(['Dorsal em 500 hPa', em(a), `+${a[2]} m`]); for (const a of x.baixas500) saida.push(['Cavado em 500 hPa, centro', em(a), `−${Math.abs(a[2])} m`]); }
  return saida;
}

// ---------------------------------------------------------------- o painel dos mapas

/** Um mapa e a tabela dele. Mudar o dia só redesenha: a página não pula, e o Percorrer não pisca. */
function tela() {
  let atual = null, emTabela = false;
  const titulo = h('h3'), sub = h('p', { class: 'fino' }), desenho = area((l) => atual.desenhar(l)), alvo = Object.assign(h('div', { class: 'alvo' }, desenho), { desenho });
  const mostrar = () => {
    if (emTabela) {
      const [colunas, linhas] = atual.pegar();
      alvo.replaceChildren(tabela({ altura: '360px', semOrdem: true, vazio: 'Nenhum sistema neste mapa.', colunas: colunas.map(([nome, tipo, casas], i) => ({ id: String(i), nome, tipo, casas, valor: (l) => l[i] })), linhas }));
      return;
    }
    if (desenho.parentNode !== alvo) alvo.replaceChildren(desenho);
    const l = Math.round(desenho.clientWidth);
    if (l) desenho.replaceChildren(atual.desenhar(l)); // fora da página ainda não há largura: a área desenha quando entra
  };
  const troca = h('button', { type: 'button', class: 'liga', 'aria-pressed': 'false', onclick: () => { emTabela = !emTabela; troca.setAttribute('aria-pressed', String(emTabela)); troca.textContent = emTabela ? 'Mapa' : 'Tabela'; mostrar(); } }, 'Tabela');
  return {
    el: h('figure', { class: 'mini' }, h('figcaption', { class: 'cab' }, titulo, sub), alvo, h('div', { class: 'pe' }, h('span', { class: 'fonte' }), troca, botaoImagem('Imagem só deste'))),
    por(novo) { atual = novo; titulo.textContent = novo.titulo; sub.textContent = novo.sub; mostrar(); },
  };
}

const semDado = (texto) => ({ desenhar: (l) => s('svg', { viewBox: `0 0 ${l} 60`, height: 60, role: 'img', 'aria-label': texto }, s('text', { x: 0, y: 24 }, texto)), pegar: () => [[['Aviso', 'texto']], [[texto]]] });
function montar(c, base, id, t, m, k) {
  const p = MAPAS[id], i = c.quadro(m, k), titulo = c.rodada(m), q = c.q.modelos[m];
  if (i == null) return { titulo, sub: ' ', ...semDado(`Esta rodada vai até ${dia(c.data(m, DIAS))}.`) };
  const sub = quando(c, m, i, p.conta), x = q.sistemas[i], persiste = c.persiste(m, i);
  return {
    titulo, sub, desenhar: carta({ titulo: `${p.nome}. ${titulo}. ${sub}`, base, sistemas: x, mostrar: new Set(p.mostrar), zcas: persiste, alcance: c.q.alcance, ...p.montar(t, m, i, c) }),
    pegar: () => (p.quadro ? p.quadro(c, m, i) : p.chuva ? [[['Bacia', 'texto'], ['Total, mm', 'numero', 1], ...Object.values(SISTEMAS).map((n) => [`${n}, mm`, 'numero', 1])], c.q.bacias.map((b, n) => { const v = q.bacias[i - 1].map((y) => y[n]); return [b.nome, somar(v), ...v]; })]
      : [[['Sistema', 'texto'], ['Onde', 'texto'], ['Medida', 'texto']], lista(x, p.mostrar, persiste)]),
  };
}

const MEDIA = 'Nas médias entram os campos de 6 em 6 horas do período. As frentes ficam de fora, porque andam de um dia para o outro.', PARANA = 'No Paraná, o número é só o da área desenhada, sem Paranaíba, Grande, Tietê e Paranapanema.';
function painelDosMapas(c, base, id, t) {
  const p = MAPAS[id], sub = (media) => (typeof p.sub === 'function' ? p.sub(media) : p.sub), cab = cabecaDePainel(p.nome, sub(false)), chaves = h('div'), nota = h('p', { class: 'fino', style: { 'margin-top': '8px' } }), telas = c.modelos.map((m) => [m, tela()]);
  return {
    el: h('section', { class: 'quadro largo' }, cab, chaves, h('div', { class: 'minis mapas', 'data-coluna': 560, style: { '--colunas': telas.length } }, telas.map(([, x]) => x.el)), nota, pe(c.modelos.map((m) => c.q.modelos[m].ref), `Fonte: ${FONTE_MAPA}`)),
    ir(k) {
      const media = k > DIAS, simbolos = p.simbolos.map((x) => (Array.isArray(x) ? x : [x, SIMBOLOS[x][1]])).filter(([x]) => !media || !['frente', 'parada'].includes(x)), tons = media ? POR_PERIODO : POR_DIA;
      cab.querySelector('h2').textContent = `${p.nome}, ${nomeDoQuadro(c, k)}`; cab.querySelector('.fino').textContent = sub(media);
      chaves.replaceChildren(...[id === 'origem' ? legenda(legendaDeSistemas()) : null, legenda(id === 'origem' ? legendaDeTons(tons) : id === 'chuva' ? (media ? CHUVA_SOMA : CHUVA_DIA).itens.map((x) => ({ ...x, tipo: 'coluna' })) : p.classes.itens),
        simbolos.length ? h('ul', { class: 'legenda' }, simbolos.map(([x, nome]) => h('li', {}, simbolo(x), nome))) : null].filter(Boolean));
      nota.textContent = [media && !p.chuva ? MEDIA : '', id === 'chuva' ? PARANA : ''].filter(Boolean).join(' ');
      for (const [m, x] of telas) x.por(montar(c, base, id, t, m, k));
    },
  };
}

/** Os mapas, com a escolha do produto e do dia. */
async function mapas(c, params) {
  const [america, contornos] = await Promise.all([dados('mapa/america'), dados('mapa/contornos')]), base = { america, contornos }, alvo = h('div');
  let id = params.mapa in MAPAS ? params.mapa : 'sistemas', k = Math.max(0, Math.min(DIAS + c.q.periodos.length, +(params.dia ?? 1) || 0)), ultimo = k > DIAS ? 1 : k, painel = null, relogio = 0;
  const minimo = () => (MAPAS[id].conta ? 1 : 0); // o dia da chuva só começa às 12Z do começo da rodada
  const faixa = h('input', { type: 'range', max: DIAS, 'aria-label': 'Dia do mapa', oninput: () => { parar(); ir(+faixa.value); } }), texto = h('span', { class: 'fino', style: { 'min-width': '5.5em' } });
  const passo = (n, nome, desenho) => h('button', { type: 'button', class: 'botao', title: nome, 'aria-label': nome, onclick: () => { parar(); ir(Math.max(minimo(), Math.min(DIAS, k + n))); } }, desenho);
  const percorrer = h('button', { type: 'button', class: 'botao', onclick: () => { if (relogio) { parar(); return; } percorrer.textContent = 'Parar'; relogio = setInterval(() => { if (!faixa.isConnected) parar(); else ir(k >= DIAS ? minimo() : k + 1); }, 1300); } }, 'Percorrer');
  const parar = () => { clearInterval(relogio); relogio = 0; percorrer.textContent = 'Percorrer'; };
  const regua = h('div', { class: 'campo' }, 'Dia', h('span', { class: 'linha-do-tempo' }, passo(-1, 'Dia anterior', '‹'), faixa, passo(1, 'Dia seguinte', '›'), texto, percorrer));
  function ir(novo) {
    k = novo; if (k <= DIAS) ultimo = k;
    regua.hidden = k > DIAS; faixa.min = minimo(); faixa.value = ultimo; texto.textContent = comSemana(c.dia(ultimo)); faixa.setAttribute('aria-valuetext', texto.textContent);
    painel.ir(k); gravar({ mapa: id, dia: k });
  }
  const abrir = (novo) => {
    id = novo; parar(); alvo.style.minHeight = `${alvo.offsetHeight}px`; // a página não pula enquanto os mapas novos entram
    return trocar(alvo, async () => {
      const t = Object.fromEntries(await Promise.all(MAPAS[novo].rotas.map(async (r) => [r, await dados(`mapa/campos-${r}`)])));
      if (id !== novo) return [];
      painel = painelDosMapas(c, base, novo, t); ir(Math.max(k, minimo()));
      setTimeout(() => { alvo.style.minHeight = ''; }, 400);
      return painel.el;
    });
  };
  await abrir(id);
  return [h('div', { class: 'filtros', style: { margin: '8px 0 12px' } }, segmentos({ rotulo: 'Mapa', classe: 'segmentos em-fileiras', valor: id, opcoes: Object.entries(MAPAS).map(([v, p]) => [v, p.nome]), aoMudar: abrir }),
    segmentos({ rotulo: 'Período', valor: k > DIAS ? k : 'dia', opcoes: [['dia', 'Um dia'], ...c.q.periodos.map(([a, b], i) => [DIAS + 1 + i, `Dias ${a} a ${b}`])], aoMudar: (v) => { parar(); ir(v === 'dia' ? Math.max(ultimo, minimo()) : v); } }), regua), alvo];
}

// ---------------------------------------------------------------- quando cada sistema aparece

// [no calendário, cor, nome com a unidade, o que o número é, na dica, e quando o tom é cheio]
const TRAZEM = [
  ['corredor', 'corredor', 'Corredor de umidade (°S)', (v) => [[`${v[0]}°S`, 'onde ele cruza 45°O'], [v[1] ? 'Persiste' : 'Não persiste', v[1] ? 'é o padrão da ZCAS' : 'no mesmo lugar por dias seguidos']], (v) => v[1]],
  ['frente', 'frente', 'Frente (°S)', (v) => [[`${v[0]}°S`, 'o ponto mais ao norte, entre 62°O e 34°O'], [v[1] === 'fria' ? 'Fria' : 'Estacionária', v[1] === 'fria' ? 'o ar frio avança' : 'quase sem sair do lugar']], (v) => v[1] === 'fria'],
  ['ciclone', 'ciclone', 'Ciclone (hPa)', (v) => [[`${v} hPa`, 'no centro mais fundo']]],
  ['bolivia', 'bolivia', 'Alta da Bolívia (°O)', (v) => [[`${v}°O`, 'longitude do centro, em 250 hPa']]],
  ['vcan', 'vcan', 'VCAN (°O)', (v) => [[`${v}°O`, 'longitude do centro, em 250 hPa']]],
  ['jato', 'jato', 'Jato em altitude (km/h)', (v) => [[`${num(v)} km/h`, 'vento mais forte no eixo ao norte de 37°S, em 250 hPa']]],
  ['jbn', null, 'Jato de baixos níveis (km/h)', (v) => [[`${num(v)} km/h`, 'vento de norte mais forte, em 850 hPa']]],
];
const LINHAS = [...TRAZEM,
  ['bloqueio', 'bloqueio', 'Dorsal e bloqueio (°S)', (v) => [[`${v[0]}°S`, 'latitude do centro da dorsal, em 500 hPa'], [v[1] ? 'Parada' : 'De passagem', v[1] ? 'no mesmo lugar por dias seguidos: é um bloqueio' : 'não fica no mesmo lugar por dias seguidos']], (v) => v[1]],
  ['subtropical', 'subtropical', 'Alta subtropical (°O)', (v) => [[`${v}°O`, 'até onde a isóbara de 1016 hPa entra no continente, na média de 15 a 25°S']]],
];
function calendario(c) {
  const n = c.modelos.length, fim = (d) => [0, 6].includes(new Date(ms(d)).getUTCDay());
  return calor({
    titulo: 'Quando cada sistema aparece', nomeLinhas: 'Sistema', nomeDetalhe: 'Modelo', casas: 0, ref: c.modelos.map((m) => c.q.modelos[m].ref), fonte: FONTE,
    sub: 'Às 00Z de cada dia, 21h da véspera em Brasília. Corredor: a latitude em que cruza 45°O. Frente: até onde ela chega. Alta da Bolívia e VCAN: a longitude do centro. Dorsal e bloqueio: a latitude do centro. Alta subtropical: até onde ela entra no continente. Tom claro: frente estacionária, corredor que não persiste ou dorsal que só passa, sem bloqueio.',
    nota: 'O VCAN faz as duas coisas: traz chuva na borda e a segura debaixo do centro.',
    linhas: LINHAS.flatMap(([, , nome], i) => c.modelos.map((m, k) => ({ nome: k ? null : nome, altura: n, detalhe: c.q.modelos[m].nome, secao: i < TRAZEM.length ? 'O que traz a chuva' : 'O que segura a chuva' }))),
    colunas: Array.from({ length: DIAS + 1 }, (_, k) => ({ nome: c.dia(k).slice(8), completo: comAno(c.dia(k)), leve: fim(c.dia(k)) })), faixas: [{ nome: 'Início', n: 1 }, ...c.q.periodos.map(([a, b], i) => ({ nome: `${i ? '' : 'Dias '}${a} a ${b}`, n: b - a + 1 }))],
    celula: (i, k) => {
      const [chave, cor, nome, dica, cheio] = LINHAS[Math.floor(i / n)], m = c.modelos[i % n], j = c.quadro(m, k), v = j == null ? null : c.q.modelos[m].calendario[j][chave];
      if (v == null) return null;
      const fundo = cor ? (cheio && !cheio(v) ? misturar(corDe(cor), 0.4) : corDe(cor)) : tom('--tinta2'), numero = Array.isArray(v) ? v[0] : v;
      return { valor: numero, texto: String(numero), cor: rgb(fundo), tinta: tintaSobre(fundo), titulo: `${nome.replace(/ \(.*/, '')}, ${c.q.modelos[m].nome}, ${comAno(c.dia(k))}`, dica: dica(v) };
    },
  });
}

// ---------------------------------------------------------------- a chuva de cada bacia

const faixaDoDia = faixaDe(POR_DIA.limites);
function origemPorDia(c, m) {
  const q = c.q.modelos[m], ids = Object.keys(SISTEMAS), nulo = tom('--chuva0');
  return matriz({
    titulo: `${q.nome}: o que traz a chuva de cada dia`, sub: 'Chuva média na área de cada bacia, em mm. A cor é o sistema que mais trouxe chuva no dia.', ref: [q.ref], fonte: FONTE, nomeLinhas: 'Bacia', alt: 24, casas: 1, folga: 2, classes: [...legendaDeSistemas(), ...legendaDeTons(POR_DIA)],
    linhas: c.q.bacias.map(comSubsistema), colunas: Array.from({ length: DIAS }, (_, d) => dia(c.data(m, d + 1))), curtas: Array.from({ length: DIAS }, (_, d) => c.data(m, d + 1).slice(8)), grupos: c.q.periodos.map(([a, b], i) => ({ nome: `${i ? '' : 'Dias '}${a} a ${b}`, n: b - a + 1 })),
    tituloCelula: (i, d) => `${c.q.bacias[i].nome}, ${comAno(c.data(m, d + 1))}`,
    celula: (i, d) => {
      const v = q.bacias[d].map((x) => x[i]), total = somar(v), k = faixaDoDia(total), id = ids[v.indexOf(Math.max(...v))], cor = k ? tomDe(id, k - 1) : nulo;
      return { valor: total, texto: num(total), cor: rgb(cor), tinta: tintaSobre(cor), dica: [[`${num(total, 1)} mm`, 'no dia'], ...partes(v, total).map(([n, mm]) => [`${num(mm, 1)} mm`, SISTEMAS[n], rgb(corDe(n)), 'cheia'])] };
    },
  });
}
/** Em que dias o ar desce sobre cada bacia, quanto, e o que está por cima dela. A última coluna conta os dias. */
function secaPorDia(c, m) {
  const q = c.q.modelos[m], dias = Array.from({ length: DIAS }, (_, d) => d), faixa = faixaDe(VERTICAL.limites), cores = paleta(VERTICAL), nulo = tom('--chuva0'), chuvaDe = (i, d) => somar(q.bacias[d].map((x) => x[i])), desce = (i) => dias.filter((d) => q.seco[d][i] != null);
  return matriz({
    titulo: `${q.nome}: onde o ar desce e o que está por cima`, sub: 'A cor é quanto o ar desce sobre a bacia, na média do dia, e a letra, o que está por cima dela. Sem letra, nenhum sistema claro. A última coluna conta os dias em que ele desce.', ref: [q.ref], fonte: FONTE, nomeLinhas: 'Bacia', alt: 24, tipo: 'texto', folga: 2,
    classes: [...VERTICAL.itens.slice(4), { nome: 'não desce', cor: rgb(nulo) }], nota: `${Object.values(SEGURAM).map(([letra, nome]) => `${letra}: ${nome}`).join('. ')}. Com mais de um por cima, vale o primeiro desta ordem.`,
    linhas: c.q.bacias.map(comSubsistema), colunas: [...dias.map((d) => dia(c.data(m, d + 1))), 'nº'], curtas: [...dias.map((d) => c.data(m, d + 1).slice(8)), 'nº'], completas: [...dias.map((d) => dia(c.data(m, d + 1))), 'Dias em que desce'],
    grupos: [...c.q.periodos.map(([a, b], i) => ({ nome: `${i ? '' : 'Dias '}${a} a ${b}`, n: b - a + 1 })), { nome: 'dias', n: 1 }],
    tituloCelula: (i, d) => `${c.q.bacias[i].nome}, ${d < DIAS ? comAno(c.data(m, d + 1)) : `${DIAS} dias`}`,
    celula: (i, d) => {
      if (d === DIAS) { const quais = desce(i); return { valor: String(quais.length), texto: String(quais.length), cor: 'none', dica: [[`${quais.length} de ${DIAS} dias`, 'com o ar descendo'], ...(quais.length ? [[`${num(somar(quais.map((x) => chuvaDe(i, x))) / quais.length, 1)} mm por dia`, 'neles'], ...(quais.length < DIAS ? [[`${num(somar(dias.filter((x) => q.seco[x][i] == null).map((x) => chuvaDe(i, x))) / (DIAS - quais.length), 1)} mm por dia`, 'nos outros']] : [])] : [])] }; }
      const v = q.vertical[d][i], x = q.seco[d][i], cor = x == null ? nulo : cores[Math.max(4, faixa(v))], letra = x ? SEGURAM[c.q.seguram[x[0]]][0] : '';
      return { valor: `${num(v, 1)}${letra ? ` ${letra}` : ''}`, texto: letra, cor: rgb(cor), tinta: tintaSobre(cor), dica: [[`${num(Math.abs(v), 1)} hPa/h`, { desce: 'o ar desce', sobe: 'o ar sobe', 'quase parado': 'quase parado' }[rumoDoAr(c, v)]], ...(x == null ? [] : [[null, `Por cima: ${porCima(c, x)}`]]), [`${num(chuvaDe(i, d), 1)} mm`, 'de chuva no dia']] };
    },
  });
}
/** O que entra em uma soma, do maior para o menor; menos de 5% dela fica de fora. */
const partes = (v, total) => Object.keys(SISTEMAS).map((id, k) => [id, v[k]]).filter(([, mm]) => mm >= 0.05 * total && mm >= 0.1).sort((a, b) => b[1] - a[1]);

/** A chuva de 14 dias de cada bacia, com a parte de cada sistema: uma barra por modelo. */
function origemDaSoma(c) {
  const ids = Object.keys(SISTEMAS), n = c.modelos.length, barras = c.q.bacias.flatMap((b, i) => c.modelos.map((m, j) => { const v = ids.map((_, k) => somar(c.q.modelos[m].bacias.slice(0, DIAS).map((d) => d[k][i]))); return { b, m, i, j, v, total: somar(v) }; }));
  const maior = Math.max(...barras.map((x) => x.total)), passo = maior > 200 ? 100 : 50, A = 14, grupo = n * (A + 2) + 12;
  const desenhar = (larg) => {
    const esq = Math.ceil(Math.max(...c.q.bacias.map((b) => largura(b.nome, '12px system-ui, "Segoe UI", sans-serif')))) + 10, dir = 84, util = larg - esq - dir, px = (v) => (v / maior) * util, alto = c.q.bacias.length * grupo + 22;
    const svg = s('svg', { viewBox: `0 0 ${larg} ${alto}`, height: alto, tabindex: 0, role: 'img', 'aria-label': 'Chuva de 14 dias por bacia e por sistema. Use as setas para percorrer as barras.' });
    for (let v = 0; v <= maior; v += passo) svg.append(s('line', { x1: esq + px(v), x2: esq + px(v), y1: 18, y2: alto, stroke: v ? 'var(--grade)' : 'var(--eixo)' }), s('text', { x: esq + px(v), y: 11, 'text-anchor': v ? 'middle' : 'start', class: 'num' }, v ? num(v) : '0 mm'));
    const marca = s('rect', { fill: 'none', stroke: 'var(--tinta)', 'stroke-width': 1.5, height: A + 2, visibility: 'hidden' }), y = (x) => 24 + x.i * grupo + x.j * (A + 2);
    for (const x of barras) {
      if (!x.j) svg.append(s('text', { x: esq - 8, y: y(x) + (n * (A + 2)) / 2 + 3, 'text-anchor': 'end', class: 'rotulo' }, x.b.nome));
      let p = esq;
      x.v.forEach((v, k) => {
        const l = px(v), cor = corDe(ids[k]), escrito = num(v);
        if (l < 0.3) return;
        svg.append(s('rect', { x: p, y: y(x), width: Math.max(0.3, l - 1), height: A, fill: rgb(cor) }));
        if (l > largura(escrito) + 6) svg.append(s('text', { x: p + l / 2, y: y(x) + A / 2 + 4, 'text-anchor': 'middle', style: { fill: tintaSobre(cor) } }, escrito));
        p += l;
      });
      svg.append(s('text', { x: p + 5, y: y(x) + A / 2 + 4 }, c.q.modelos[x.m].nome, ' ', s('tspan', { style: { 'font-weight': 600, fill: 'var(--tinta)' } }, num(x.total))));
    }
    svg.append(marca);
    let foco = -1;
    const sair = () => { foco = -1; marca.setAttribute('visibility', 'hidden'); esconderDica(); };
    const ler = (k, cx, cy) => {
      const x = barras[(foco = k)], r = svg.getBoundingClientRect();
      for (const [a, v] of Object.entries({ x: esq - 1, y: y(x) - 1, width: px(x.total) + 1, visibility: 'visible' })) marca.setAttribute(a, v);
      mostrarDica(`${x.b.nome}, ${c.q.modelos[x.m].nome}: ${num(x.total)} mm em ${DIAS} dias`, partes(x.v, x.total).map(([id, mm]) => [`${num(mm)} mm`, `${SISTEMAS[id]}, ${num((100 * mm) / x.total)}%`, rgb(corDe(id)), 'cheia']), cx ?? r.left + esq, cy ?? r.top + y(x));
    };
    const mover = (e) => { const r = svg.getBoundingClientRect(), v = ((e.clientY - r.top) * larg) / r.width - 24, i = Math.floor(v / grupo), j = Math.floor((v - i * grupo) / (A + 2)); if (v >= 0 && i < c.q.bacias.length && j < n) ler(i * n + j, e.clientX, e.clientY); else sair(); };
    svg.addEventListener('pointermove', mover); svg.addEventListener('pointerdown', mover); svg.addEventListener('pointerleave', sair); svg.addEventListener('blur', sair);
    svg.addEventListener('keydown', (e) => { const p = { ArrowUp: -1, ArrowDown: 1 }[e.key]; if (e.key === 'Escape') sair(); if (!p) return; e.preventDefault(); ler(Math.max(0, Math.min(barras.length - 1, foco + p))); });
    return svg;
  };
  return moldura({
    titulo: 'Chuva de 14 dias por bacia e por sistema', sub: 'Média na área, em mm, das 9h do dia da rodada às 9h de 14 dias depois. O número no fim da barra é o total.', itens: legendaDeSistemas(), desenho: area(desenhar), ref: c.modelos.map((m) => c.q.modelos[m].ref), fonte: FONTE, recentePrimeiro: false,
    nota: 'Paraná até Itaipu inclui Paranaíba, Grande, Tietê e Paranapanema, como na ENA dele.',
    pegar: () => [[['Bacia', 'texto'], ['Modelo', 'texto'], ['Total, mm', 'numero', 1], ...Object.values(SISTEMAS).map((x) => [`${x}, mm`, 'numero', 1])], barras.map((x) => [x.b.nome, c.q.modelos[x.m].nome, x.total, ...x.v])],
  });
}

// ---------------------------------------------------------------- como ler

/** O que cada sistema faz com a chuva e como é achado, com os limites que a conta usou. */
function criterios({ limites: l }) {
  const itens = [
    ['corredor', 'Corredor de umidade e ZCAS', 'No verão, traz chuva por vários dias seguidos ao Sudeste e ao Centro-Oeste.', `Faixa contínua de chuva do interior ao Atlântico, com ${num(l.corredor)} mm por dia ou mais e ${num(l.umidade)}% ou mais de umidade em 850 hPa. Se fica no mesmo lugar por ${num(l.zcas_dias)} dias ou mais, é o padrão da ZCAS.`],
    ['frente', 'Frente fria e estacionária', 'Traz chuva ao Sul quando passa. Quando para no Sudeste, alimenta o corredor.', `Em 850 hPa, a temperatura potencial equivalente, que junta calor e umidade, muda ${num(l.contraste, 1)} °C ou mais em 100 km, por uns ${num(Math.round(l.frente_graus * 1.11) * 100)} km, e o vento gira no sentido do ciclone. A fria avança a ${num(kmh(l.frente))} km/h ou mais; a estacionária, menos.`],
    ['ciclone', 'Ciclone', 'Chuva e vento fortes em volta do centro, quase sempre com uma frente.', `Baixa de ${hPa(l.baixa)} hPa ou menos ao sul de 22°S. As baixas rasas do Chaco e do pé dos Andes só contam quando o vento fecha a volta em 850 hPa.`],
    ['bolivia', 'Alta da Bolívia', 'O ar se abre em cima e sobe por baixo: pancadas na Amazônia e no Centro-Oeste.', `Em 250 hPa, o vento fecha uma volta no sentido anti-horário sobre o continente, com ${num(kmh(l.giro))} km/h ou mais de giro.`],
    ['vcan', 'VCAN', 'Tempo seco debaixo do centro e chuva na borda, no Nordeste e perto dele.', 'O vórtice ciclônico de altos níveis: em 250 hPa, o vento fecha uma volta no sentido horário ao norte de 25°S, de 50°O para o mar, com o mesmo giro.'],
    ['jato', 'Jato em altitude', 'Guia as frentes e reforça a chuva onde o ar se abre ao lado dele.', `Vento de ${num(kmh(l.jato))} km/h ou mais em 250 hPa, em uma linha na direção dele com ${num(l.jato_graus)}° de longitude ou mais. Ao norte de ${num(-l.subtropical)}°S é o subtropical; ao sul, o polar.`],
    ['jbn', 'Jato de baixos níveis', 'Leva a umidade da Amazônia para o Sul, com temporais onde ele acaba.', `Vento de norte de ${num(kmh(l.jbn))} km/h ou mais em 850 hPa, a leste dos Andes.`],
    ['cavado', 'Cavado em 500 hPa', 'A leste do eixo o ar sobe, e a chuva se forma.', `A altura do nível fica ${num(l.altura)} m ou mais abaixo da média da mesma latitude. O tracejado segue o eixo para o norte.`],
    ['desce', 'Ar que desce', 'Descendo, o ar esquenta e seca: o céu limpa e chove menos.', `Em 500 hPa, na média do dia, ${num(l.desce, 1)} hPa por hora ou mais para baixo. Um hPa por hora são uns 15 metros por hora.`],
    ['bloqueio', 'Dorsal e bloqueio', 'Debaixo da dorsal o ar tende a descer. Quando ela para, as frentes ficam no Sul, e chove menos no Sudeste, no São Francisco e no Tocantins.', `Em 500 hPa, a altura do nível fica acima da média da mesma latitude: ${[15, 25, 35].map((g) => `${num(l.dorsal * l.dorsal_grau ** (g - 15))} m a ${g}°S`).join(', ').replace(/, (?=[^,]*$)/, ' e ')}, ou mais. Com ${num(l.bloqueio_area)} mil km² ou mais entre 15 e 35°S, e no mesmo lugar por ${num(l.bloqueio_dias)} dias ou mais, é um bloqueio.`],
    ['subtropical', 'Alta subtropical', 'Quando a alta do Atlântico avança sobre o continente, chove menos no Sudeste e no São Francisco.', `A isóbara de ${hPa(l.isobara)} hPa ao nível do mar, na média de 15 a 25°S, chega a 40°O ou mais para oeste.`],
  ];
  return h('ul', { class: 'fatos', style: { margin: '14px 0 0' } }, itens.map(([id, nome, faz, regra]) => h('li', {}, h('span', { class: 'tema com-simbolo' }, simbolo(id), nome), h('span', {}, faz), h('span', { class: 'fino' }, regra))));
}

const comoLer = ({ alcance: a, alcance_seco: b }) => [
  'São regras automáticas em cima dos campos dos modelos. Servem de apoio e não substituem a análise de um meteorologista.',
  ['Cada mapa é uma rodada só de cada modelo, e não a média dos cenários. Depois do dia 7, o dia e o lugar de cada sistema mudam bastante de uma rodada para a outra. Para decidir sobre chuva, a referência é a página ', h('a', { href: '#chuva' }, 'Chuva'), '.'],
  'Vento, pressão, umidade e movimento vertical vão suavizados para a escala desses sistemas, de uns 300 km: temporal isolado e detalhe de serra não aparecem. A chuva vai em células de 0,5°, sem isso.',
  `De quem é a chuva: a cada 6 horas, a de cada ponto vai para o primeiro destes que o alcança: frente (até ${a.frente}° de distância), ciclone (${a.ciclone}°), corredor (${a.corredor}°), VCAN (${a.vcan}°), Alta da Bolívia (${a.bolivia}°) e jato em altitude (${a.jato}°), os dois últimos só onde o ar se abre em cima. O que sobra é convecção local e outros, inclusive a ZCIT. Um grau são uns 111 km.`,
  'Por essa ordem, uma frente que alimenta o corredor fica com a chuva perto dela, e o corredor, com o resto da faixa.',
  `O que está por cima de uma bacia conta quando cobre metade dela ou mais: o VCAN, até ${b.vcan[1]}° do centro; o corredor, de ${b.corredor.join(' a ')}° ao sul do eixo; a frente, de ${b.frente.join(' a ')}° para o lado frio; bloqueio, dorsal e alta pressão, onde estão.`,
  'Os dias de bloqueio se contam dentro da rodada: o que já vinha de antes e acaba logo, ou começa nos últimos dias, aparece como dorsal de passagem.',
  'O dia da chuva vai das 9h da véspera às 9h dele, em Brasília, como no resto da central, e o mapa das 00Z é o do meio desse dia.',
];
/** As contas ficam aqui, e não na central: são de um período fechado, e refazer uma delas é refazer a medição. */
const CONFERIDO = [
  ['A regra do corredor foi comparada com os registros de ZCAS do ', fora('https://portal.inmet.gov.br/noticias/mar%C3%A7o-inicia-com-fortes-chuvas-nas-regi%C3%B5es-norte-e-nordeste', 'INMET'), ' e da ', fora('https://files.cercomp.ufg.br/weby/up/1320/o/Eventos_meteorologicos_Goias_Fevereiro_2026.pdf', 'UFG'), ' de 1º de janeiro a 25 de março de 2026, na previsão do GFS para o primeiro dia. Ela achou 24 dias de ZCAS, 23 deles entre os 33 registrados. Os limites foram escolhidos com esse mesmo período: em outros, o acerto pode ser menor.'],
  'As frentes, os ciclones e os vórtices não foram comparados com cartas feitas por meteorologistas.',
  'O ar que desce foi comparado com a chuva medida nas bacias, do CPC, em 417 dias de outubro a abril de 2025 e 2026, com o que o GFS previa na véspera. Com o ar descendo, choveu 38% da média do mês nesses dois anos; sem isso, 134%. Com um dos sistemas do quadro por cima, 23%; sem nenhum claro, 51%. Com a chuva do MERGE, dá quase o mesmo.',
  'Em metade dos casos em que o ar desce, não há um sistema claro por cima. Em Madeira, Teles Pires e Xingu, em mais de 80%.',
  ['A regra do bloqueio pede 4 dias seguidos, como em ', fora('https://doi.org/10.1175/JCLI-D-16-0493.1', 'Rodrigues e Woollings (2017)'), '. Ela acusou os 7 dias do bloqueio de 14 a 20 de julho de 2026, registrado pela ', fora('https://files.cercomp.ufg.br/weby/up/1320/o/Eventos_meteorologicos_Goias_Julho_2026.pdf', 'UFG'), ', e os 5 primeiros da onda de calor que o ', fora('https://portal.inmet.gov.br/noticias/primavera-tem-primeira-onda-de-calor-neste-fim-de-semana', 'INMET'), ' avisou para 26 de setembro, e nenhum dos 33 dias de ZCAS. Mas acusou 7 dias em novembro, e o boletim da UFG desse mês não fala em bloqueio. Os limites foram escolhidos com esses mesmos episódios: em outros, o acerto pode ser menor.'],
  'Nos mesmos meses de chuva, com bloqueio choveu 68% da média nas bacias do Sudeste, 37% no São Francisco e 116% no Sul. Com a alta subtropical a oeste de 40°O, 73%, 61% e 89%.',
  'De maio a setembro, na estação seca, não houve comparação com a chuva, e a regra acusa bloqueio em mais da metade dos dias.',
];

function avisos(c) {
  const velhas = c.modelos.filter((m) => Date.now() - ms(c.q.modelos[m].rodada) > PARADA), falta = { gfs: 'GFS', ecmwf: 'ECMWF' }, diferentes = c.modelos.some((m) => c.atraso(m)), nome = (m) => `${c.q.modelos[m].nome} de ${dia(c.q.modelos[m].rodada)}`;
  return [
    velhas.length ? aviso('atencao', h('strong', {}, `Rodada antiga: ${velhas.map(nome).join(' e ')}. `), 'Veja em ', h('a', { href: '#fontes' }, 'Fontes'), ' se a fonte está fora do ar.') : null,
    diferentes ? aviso('neutro', h('strong', {}, `As rodadas são de dias diferentes: ${c.modelos.map(nome).join(' e ')}. `), 'Os mapas de um dia e o calendário mostram a mesma data nos dois. As médias e as somas de 14 dias contam da rodada de cada um.') : null,
    ...Object.keys(falta).filter((m) => !c.q.modelos[m]).map((m) => aviso('atencao', h('strong', {}, `Ainda sem os campos do ${falta[m]}. `), 'A página mostra só o outro modelo.')),
  ];
}

export default async function campos(params) {
  const q = await opcional('campos');
  if (!q) return [cabeca('Campos meteorológicos'), aviso('atencao', h('strong', {}, 'Ainda sem os campos do GFS e do ECMWF. '), 'Atualize a central para baixar.')];
  const c = agenda(q), ano = c.base.slice(0, 4);
  return [
    cabeca('Campos meteorológicos', 'Os sistemas do tempo que o GFS e o ECMWF põem na América do Sul nos próximos 14 dias, a chuva que cada um leva às bacias e o que a segura.', c.modelos.map((m) => q.modelos[m].ref)),
    ...avisos(c), fatos(q.fatos), ...(await mapas(c, params)), h('div', { class: 'quebra-nomes' }, calendario(c)),
    secao('De onde vem a chuva de cada bacia', null, h('div', { class: 'grade', style: { 'margin-top': '12px' } }, c.modelos.map((m) => origemPorDia(c, m))), h('div', { style: { 'margin-top': '32px' } }, origemDaSoma(c))),
    secao('O que segura a chuva em cada bacia', 'Quando o ar desce a uns 5,8 km de altura, o céu limpa e chove menos. A letra diz o que costuma segurar a chuva ali. Estar por cima não prova que é a causa.', h('div', { class: 'grade', style: { 'margin-top': '12px' } }, c.modelos.map((m) => secaPorDia(c, m)))),
    secao('O que é cada sistema e como a central o acha', null, criterios(q)),
    secao('O que já foi conferido', null, notas(CONFERIDO)),
    secao('Como ler', null, notas(comoLer(q)), h('p', { class: 'fino' }, 'GFS: NOAA, domínio público. ', q.modelos.ecmwf ? [`ECMWF: Copyright © ${ano} European Centre for Medium-Range Weather Forecasts, `, fora('https://www.ecmwf.int', 'www.ecmwf.int'), ', licença ', fora(CC_BY, 'CC BY 4.0'), '. O ECMWF não responde por erro ou omissão nos dados. '] : null,
      'A central modificou os dados: células maiores, médias por período e por bacia, e os sistemas achados por regra.')),
  ];
}

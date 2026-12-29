// Mapa 3D das usinas: cada uma no lugar dela, sobre o relevo de verdade. A coluna mostra a água que sai, a que está guardada ou a geração. Com bacias escolhidas, só as usinas delas ficam.
import { h, s, dados, num, dia, segmentos, seletor, escolhas, cabeca, secao, tabela, aviso, gravar } from '../nucleo.js';
import { area, moldura, mostrarDica, esconderDica } from '../graficos.js';
import { veja } from '../partes.js';
import { fora, notas } from '../clima/comum.js';
import { parteVertida, vazao, VERTE } from '../operacao/cascata.js';
import { COLUNAS, DIA, FONTE, GERACAO, HORA, horaDe, linha, lugar, numeros } from '../operacao/ficha.js';
import { abrirBase, abrirMapa3D, mapaPlano } from '../operacao/relevo3d.js';

const AZUL = 'var(--agua)', LARANJA = 'var(--vertida)', DE_CIMA = 0.3, soma = (v) => (v.defluente ?? (v.turbinada == null && v.vertida == null ? null : (v.turbinada || 0) + (v.vertida || 0) + (v.outras || 0)));
/** O volume da coluna segue o valor: raio e altura crescem juntos, com a raiz cúbica. Assim a menor usina ainda aparece ao lado de Itaipu, e a parte laranja vale o que ocupa. */
const coluna = (total, parte, maior) => { const k = Math.cbrt(Math.max(0, total || 0) / maior); return { raio: Math.max(0.05, 0.62 * k), topo: Math.max(0.03, 4.2 * k), meio: Math.max(0.03, 4.2 * k) * (1 - (parte || 0)), peso: total || 0 }; };
const VISTAS = {
  agua: {
    nome: 'Água que sai', titulo: 'A água que sai de cada usina', sub: 'O volume da coluna segue a vazão, em m³/s. O azul é a água que passou pelas turbinas; o laranja, a que verteu.', chaves: [['Passou pelas turbinas', AZUL], ['Verteu', LARANJA]],
    maior: (us) => Math.max(...us.flatMap((u) => [soma(u), soma(u.agora || {})]).filter((x) => x != null)),
    forma: (u, v, maior) => { const q = soma(v), p = q ? Math.min(1, (v.vertida || 0) / q) : 0; return { ...coluna(q, p, maior), texto: q == null ? 'sem leitura' : `${vazao(q)} m³/s${p >= 0.01 ? `, ${num(100 * p)}% vertidos` : ''}` }; },
  },
  reservatorio: {
    nome: 'Reservatórios', titulo: 'Quanto há em cada reservatório', sub: 'Cada tanque tem a largura da energia que cabe no reservatório, e a água dentro dele vai até o volume útil de agora.', chaves: [['Água guardada', AZUL], ['Até onde enche', 'var(--trilho)']],
    maior: (us) => Math.max(...us.map((u) => u.guarda || 0)),
    forma: (u, v, maior) => (u.guarda && v.volume != null ? { raio: Math.max(0.07, 1.05 * Math.sqrt(u.guarda / maior)), vidro: 1.7, meio: 1.7 * Math.min(1, Math.max(0, v.volume / 100)), topo: 1.7 * Math.min(1, Math.max(0, v.volume / 100)), peso: u.guarda, texto: v.volume < 0 ? 'abaixo do mínimo' : `${num(v.volume, 0)}% cheio` } : { raio: 0.05, meio: 0.03, topo: 0.03, peso: 0, neutra: true, texto: u.tipo === 'fio' ? "fio d'água" : 'fora da conta da EAR' }),
  },
  geracao: {
    nome: 'Geração', titulo: 'Quanto cada usina gera', sub: 'O volume da coluna segue a geração, em MW médios. O laranja é o que a água vertida daria se passasse por turbinas.', chaves: [['Gerou', AZUL], ['A água vertida daria', LARANJA]],
    maior: (us) => Math.max(...us.flatMap((u) => [(u.geracao || 0) + (u.perdida || 0), u.agora?.geracao || 0])),
    forma: (u, v, maior) => { if (v.geracao == null) return { raio: 0.05, meio: 0.03, topo: 0.03, peso: 0, neutra: true, texto: u.tipo === 'represa' ? 'represa sem usina' : 'sem leitura' }; const q = v.geracao + (v.perdida || 0); return { ...coluna(q, q ? (v.perdida || 0) / q : 0, maior), texto: `${num(v.geracao)} MW` }; },
  },
};
const FUNDOS = [['satelite', 'Satélite'], ['relevo', 'Relevo']];
const desenhos = { mais: 'M8 3.500v9M3.500 8h9', menos: 'M3.500 8h9', esquerda: 'M4 8.500a4.500 4.500 0 1 0 1.600-3.700M5.900 1.800 5.400 5l3.200.500', direita: 'M12 8.500a4.500 4.500 0 1 1-1.600-3.700M10.100 1.800l.500 3.200-3.200.500', tudo: 'M2.500 6V2.500H6M10 2.500h3.500V6M13.500 10v3.500H10M6 13.500H2.500V10' };
const icone = (d) => s('svg', { viewBox: '0 0 16 16', 'aria-hidden': 'true' }, s('path', { d: desenhos[d] }));

export default async (params) => {
  const d = await dados('usinas'), us = d.usinas, por = Object.fromEntries(us.map((u) => [u.id, u])), bacia = Object.fromEntries(d.bacias.map((b) => [b.id, b.nome])), deCima = {};
  for (const u of us) for (const k of ['jusante', 'desvio']) if (u[k] && u[k] !== u.id) (deCima[u[k]] ||= []).push(u);
  // Nada em `bacias` quer dizer todas. O endereço antigo filtrava pelo diagrama do rio, e ainda vale.
  const pedidas = params.bacias ? params.bacias.split(',').filter((b) => bacia[b]) : us.filter((u) => u.diagrama === params.rio).map((u) => u.bacia);
  const est = { ver: VISTAS[params.ver] ? params.ver : 'agua', quando: d.agora && params.quando !== 'dia' ? 'agora' : 'dia', fundo: params.fundo === 'relevo' ? 'relevo' : 'satelite', bacias: new Set(pedidas), usina: por[params.usina] ? params.usina : null };
  let pedida = Boolean(est.usina);
  if (pedida && est.bacias.size) est.bacias.add(por[est.usina].bacia);
  const maiores = Object.fromEntries(Object.entries(VISTAS).map(([k, v]) => [k, v.maior(us)])), valor = (u) => (est.quando === 'agora' ? u.agora || {} : u), dentro = (u) => !est.bacias.size || est.bacias.has(u.bacia);
  const guardar = () => gravar({ ver: est.ver === 'agua' ? null : est.ver, quando: est.quando === 'dia' && d.agora ? 'dia' : null, bacias: [...est.bacias].join(',') || null, fundo: est.fundo === 'relevo' ? 'relevo' : null, usina: pedida ? est.usina : null });
  /** A usina que serve de exemplo quando ninguém escolheu uma: a que mais verte entre as que estão no mapa. */
  const exemplo = () => us.filter(dentro).sort((a, b) => (valor(b).vertida || 0) - (valor(a).vertida || 0) || (soma(valor(b)) || 0) - (soma(valor(a)) || 0))[0].id;
  est.usina ||= exemplo();
  const momento = () => (est.quando === 'agora' ? `24 horas até ${horaDe(d.agora)}` : `${dia(d.dia)}, média do dia`);

  // ---- o que o mapa desenha
  const formasDe = () => us.map((u) => { const f = VISTAS[est.ver].forma(u, valor(u), maiores[est.ver]); return { ...f, fora: !dentro(u), tom: f.neutra ? [0.55, 0.61, 0.69] : null }; });
  const ligacoes = () => us.filter(dentro).flatMap((u) => {
    const v = valor(u), q = soma(v), elo = (de, para, x, laranja) => (de && para && de !== para && dentro(de) && dentro(para) ? [{ de: [de.lon, de.lat], para: [para.lon, para.lat], larg: Math.min(6, 1.3 + 5 * Math.sqrt(Math.max(0, x || 0) / maiores.agua)), laranja }] : []);
    return [...elo(u, por[u.jusante], q, est.ver === 'agua' && u.tipo !== 'represa' && parteVertida(v) >= 50), ...(u.desvio && (v.transferida == null || Math.abs(v.transferida) >= VERTE) ? (v.transferida < 0 ? elo(por[u.desvio], u, -v.transferida) : elo(u, por[u.desvio], v.transferida)) : [])];
  });
  const linhasDaDica = (u) => { const v = valor(u), q = soma(v); return [q == null ? null : [`${vazao(q)} m³/s`, 'sai'], v.vertida >= VERTE ? [`${vazao(v.vertida)} m³/s`, 'verte', LARANJA] : null, v.volume != null && u.tipo !== 'fio' ? [`${num(v.volume, 1)}%`, 'do volume útil', AZUL] : null, v.geracao == null ? null : [`${num(v.geracao)} MW`, est.quando === 'agora' ? 'gera' : 'gerou']].filter(Boolean); };

  // ---- a ficha da usina escolhida
  const nome = h('h2'), sobre = h('p', { class: 'fino' }), epoca = h('p', { class: 'fino momento' }), corpoDaFicha = h('div'), vizinhas = h('div', { class: 'vizinhas' }), elo = h('span');
  const irAte = (u) => h('button', { type: 'button', class: 'liga', onclick: () => { parar(); escolher(u.id, true); } }, u.nome);
  let relogio = 0;
  const parar = () => { clearInterval(relogio); relogio = 0; descer.textContent = 'Descer o rio'; };
  const descer = h('button', { type: 'button', class: 'botao', title: 'Acompanha a água, de usina em usina, até a última do rio', onclick: () => {
    if (relogio) { parar(); return; }
    const passo = () => { const u = por[est.usina], prox = por[u?.jusante] || (u?.desvio !== u?.id && por[u?.desvio]); if (!prox || !descer.isConnected) { parar(); return; } escolher(prox.id, true); };
    descer.textContent = 'Parar'; relogio = setInterval(passo, 2600); passo();
  } }, 'Descer o rio');
  const ficha = h('section', { class: 'quadro ficha' }, h('div', { class: 'cab' }, nome, sobre, epoca), corpoDaFicha, vizinhas, h('p', { class: 'passos' }, descer, elo));
  function mostrarFicha() {
    const u = por[est.usina];
    const cima = deCima[u.id] || [], baixo = [por[u.jusante], por[u.desvio]].filter((x) => x && x !== u);
    nome.textContent = u.nome; sobre.textContent = lugar(u, valor(u), u.grupo); epoca.textContent = `${momento()[0].toUpperCase()}${momento().slice(1)}`; descer.hidden = !baixo.length;
    corpoDaFicha.replaceChildren(...numeros(u, valor(u), { agora: est.quando === 'agora', fechou: est.quando === 'dia' && d.dia <= d.energia_ate }));
    const lista = (titulo, quais) => (quais.length ? h('p', {}, h('span', {}, titulo), quais.flatMap((x, i) => [i ? ', ' : ' ', irAte(x)])) : null);
    vizinhas.replaceChildren(...[lista('Recebe água de', cima), lista('Manda água para', baixo)].filter(Boolean));
    elo.replaceChildren(h('a', { href: `#cascatas?rio=${u.diagrama}&usina=${u.id}` }, `Ver ${u.nome} no diagrama do rio`));
  }

  // ---- mapa
  const base = await abrirBase(), palco = h('div', { class: 'palco3d' }), semRelevo = aviso('atencao', 'Este navegador não abriu o desenho em 3D. O mapa aparece visto de cima, com os mesmos números.');
  let mapa = null, desenho, foto;
  /** Sem WebGL, ou se a placa de vídeo largar o desenho no meio, o mesmo mapa visto de cima. */
  async function plano() {
    mapa = null; foto = await base.foto(est.fundo);
    desenho = area((larg) => mapaPlano(base, larg, { usinas: us, formas: formasDe(), escolhida: est.usina, aoEscolher: (id) => escolher(id), aoTocarBacia: tocar, foto, satelite: est.fundo === 'satelite', acesas: est.bacias }));
    palco.replaceChildren(desenho, fundos); palco.desenhar = desenho.desenhar; semRelevo.hidden = false;
  }
  const fundos = segmentos({ rotulo: 'Fundo do mapa', opcoes: FUNDOS, valor: est.fundo, aoMudar: async (v) => { est.fundo = v; guardar(); if (mapa) await mapa.vestir(v); else { foto = await base.foto(v); repintar(); } } });
  fundos.classList.add('fundo3d', 'so-na-pagina');
  try {
    mapa = await abrirMapa3D({ usinas: us, formasDe, ligacoes, roupa: est.fundo, acesas: () => est.bacias, aoEscolher: (id) => { parar(); escolher(id); }, aoPerder: plano,
      aoPassar: (u, x, y, b) => (u ? mostrarDica(u.nome, linhasDaDica(u), x, y) : b ? mostrarDica(`Bacia do ${bacia[b]}`, [[`${us.filter((q) => q.bacia === b).length} usinas`, !est.bacias.size ? 'clique para ver só elas' : est.bacias.has(b) ? 'clique para tirar' : 'clique para somar']], x, y) : esconderDica()),
      aoTocarBacia: tocar });
  } catch (e) { console.error(e); }

  let deitado = false; // quase de cima: inclinado um pouco, para a parte azul das colunas ainda aparecer
  const comando = (i, texto, aoClicar) => h('button', { type: 'button', title: texto, 'aria-label': texto, onclick: (e) => { parar(); aoClicar(e.currentTarget); } }, desenhos[i] ? icone(i) : i);
  const enquadrar = () => { mapa?.enquadrar(est.bacias.size ? new Set(us.filter(dentro).map((u) => u.id)) : null, { inclina: deitado ? DE_CIMA : 0.72, cantos: base.bacias.filter((b) => est.bacias.has(b.id)).flatMap((b) => b.cantos) }); };
  const comandos = mapa ? h('div', { class: 'comandos3d so-na-pagina', role: 'group', 'aria-label': 'Mover o mapa' },
    comando('mais', 'Aproximar', () => mapa.aproximar(0.65)), comando('menos', 'Afastar', () => mapa.aproximar(1.55)), comando('esquerda', 'Girar para a esquerda', () => mapa.virar(-0.45)), comando('direita', 'Girar para a direita', () => mapa.virar(0.45)),
    comando('2D', 'Ver de cima', (b) => { deitado = !deitado; b.textContent = deitado ? '3D' : '2D'; b.title = deitado ? 'Ver inclinado' : 'Ver de cima'; b.setAttribute('aria-label', b.title); mapa.inclinar(deitado ? DE_CIMA : 0.75); }), comando('tudo', 'Ver tudo', enquadrar)) : null;
  if (mapa) { desenho = mapa.el; semRelevo.hidden = true; palco.append(desenho, comandos, fundos); palco.desenhar = mapa.desenhar; } else await plano();

  const titulo = h('span'), sub = h('span'), chaves = h('ul', { class: 'legenda' }), quando = h('p', { class: 'fino momento' }), lista = h('div');
  const quadro = moldura({ titulo, sub, nome: 'Mapa das usinas', antes: h('div', { class: 'acima3d' }, chaves, quando), desenho: palco, semTabela: true, recentePrimeiro: false, ref: [DIA, HORA], fonte: `${FONTE}. Imagem: © ESA WorldCover 2021, com dados modificados do Copernicus Sentinel (2021). Relevo: ETOPO 2022, NOAA. Rios: Natural Earth. Bacias: IBGE`,
    pegar: () => [[['Bacia', 'texto'], ...COLUNAS.map((c) => [c.nome, c.tipo, c.casas]), ['Latitude', 'numero', 4], ['Longitude', 'numero', 4]], us.filter(dentro).map((u) => { const l = linha(u, valor(u)); return [bacia[u.bacia], ...COLUNAS.map((c) => l[c.id] ?? null), u.lat, u.lon]; })] });
  const repintar = () => { if (desenho.clientWidth) desenho.replaceChildren(desenho.desenhar(Math.round(desenho.clientWidth))); };
  function refazer() {
    const v = VISTAS[est.ver]; titulo.textContent = v.titulo; sub.textContent = v.sub; quando.textContent = `${est.bacias.size ? `${est.bacias.size > 1 ? 'Bacias' : 'Bacia'}: ${d.bacias.filter((b) => est.bacias.has(b.id)).map((b) => b.nome).join(', ')}. ` : ''}${momento()[0].toUpperCase()}${momento().slice(1)}.`;
    chaves.replaceChildren(...v.chaves.map(([n, cor]) => h('li', {}, h('i', { class: 'chave cheia', style: { '--cor': cor } }), n)));
    if (mapa) mapa.atualizar(); else repintar();
    mostrarFicha();
    lista.replaceChildren(tabela({ linhas: us.filter(dentro).map((u) => ({ ...linha(u, valor(u)), bacia: bacia[u.bacia] })), colunas: [COLUNAS[0], { id: 'bacia', nome: 'Bacia', tipo: 'texto' }, ...COLUNAS.slice(1)], ordem: { id: 'sai', desc: true }, altura: '460px', nome: `usinas ${est.quando === 'agora' ? 'últimas 24 horas' : d.dia}`, aoClicar: (l) => { parar(); escolher(l.id, true); palco.scrollIntoView({ behavior: 'smooth', block: 'center' }); },
      ref: [DIA, HORA, GERACAO], nota: `${momento()}. Vazões em m³/s. Fonte: ${FONTE}.` }));
    guardar();
  }
  /** Uma usina de bacia que não está no mapa traz a bacia dela junto: é o que acontece ao descer o rio. */
  function escolher(id, voar) {
    est.usina = id; pedida = true;
    if (dentro(por[id])) { mostrarFicha(); if (!mapa) repintar(); guardar(); } else { est.bacias.add(por[id].bacia); listar(); refazer(); }
    mapa?.escolher(id); if (voar) mapa?.irPara(id);
  }
  function filtrar(v) { parar(); est.bacias = new Set(v); if (!dentro(por[est.usina])) { est.usina = exemplo(); pedida = false; mapa?.escolher(est.usina); } refazer(); enquadrar(); }
  /** Um clique no nome de uma bacia, no mapa: ela entra na escolha ou sai dela. */
  function tocar(id) { const v = new Set(est.bacias); if (!v.delete(id)) v.add(id); esconderDica(); filtrar(v); listar(); }
  const doMapa = h('div', { class: 'guarda' });
  const listar = () => doMapa.replaceChildren(escolhas({ rotulo: 'Bacias', todos: 'Todas', valor: est.bacias, opcoes: d.bacias.map((b, i) => [b.id, b.nome, !i ? 'Com contorno no mapa' : !b.contorno && d.bacias[i - 1].contorno ? 'Sem contorno no mapa' : null]), aoMudar: filtrar }));
  const busca = seletor({ rotulo: 'Ir para uma usina', valor: '', opcoes: [['', 'Escolha'], ...d.bacias.map((b) => ({ grupo: b.nome, itens: us.filter((u) => u.bacia === b.id).map((u) => [u.id, u.nome]).sort((a, c) => a[1].localeCompare(c[1])) }))], aoMudar: (id) => { if (id) { parar(); escolher(id, true); } } });
  listar();
  refazer();
  mapa?.escolher(est.usina);
  if (pedida) mapa?.irPara(est.usina, 11); else if (est.bacias.size) enquadrar();

  return [
    cabeca('Mapa 3D das usinas', 'As hidrelétricas do SIN no lugar de cada uma, sobre a imagem de satélite ou o relevo, com a água que passa por elas, a que verte e a que está guardada.', [DIA, HORA, GERACAO]),
    semRelevo,
    h('div', { class: 'filtros' }, segmentos({ rotulo: 'As colunas mostram', opcoes: Object.entries(VISTAS).map(([k, v]) => [k, v.nome]), valor: est.ver, aoMudar: (v) => { est.ver = v; refazer(); } }),
      d.agora ? segmentos({ rotulo: 'Período', opcoes: [['agora', 'Últimas 24 horas'], ['dia', `Dia ${dia(d.dia)}`]], valor: est.quando, aoMudar: (v) => { est.quando = v; refazer(); } }) : null, doMapa, busca),
    h('div', { class: 'cascata mapa3d' }, quadro, ficha),
    secao('Os números do mapa', 'Clique em uma linha para ir até a usina.', lista),
    secao('Como ler', null, notas([
      mapa ? 'Para mover: arraste. Para girar e inclinar: arraste com o botão direito ou com Shift; no celular, use dois dedos. A roda do mouse aproxima depois de um clique no mapa. No teclado, as setas movem, Shift e setas giram, mais e menos aproximam e afastam.' : null,
      'A linha entre duas usinas diz para onde a água vai, com a grossura da vazão; a linha laranja é a de uma usina que verteu mais da metade do que soltou. Ela vai em linha reta: o caminho do rio é o traço fino azul.',
      'O volume da coluna, e não só a altura, segue o valor. Uma coluna com o dobro da altura de outra vale oito vezes mais.',
      'No tanque, a largura é a energia que cabe no reservatório cheio, em MWmês, contando o que a água dele ainda gera nas usinas de baixo. É a mesma conta da EAR máxima do ONS. As usinas a fio d\'água aparecem como pontos cinza, porque quase não guardam.',
      'Em “Bacias”, marque uma ou mais: só as usinas delas ficam no mapa, na tabela e no arquivo baixado. Um clique no nome da bacia, no mapa, faz o mesmo. Ao descer o rio, a bacia seguinte entra junto.',
      `O contorno é o do IBGE, de 2021, em ${d.bacias.filter((b) => b.contorno).length} bacias. O IBGE não separa o Paranaíba do resto do Paraná, e essa divisa a central calculou pela altura do terreno. As outras ${d.bacias.filter((b) => !b.contorno).length} da lista não têm contorno.`,
      'A bacia de cada usina é a do cadastro do ONS. Os rios que ele conta à parte entram na bacia em que correm: Antas no Jacuí; Ijuí no Uruguai; Aripuanã, Comemoração, Guaporé e Jamari no Madeira. A usina Juruena, que ele conta no Teles Pires, fica em outro rio e aparece separada.',
      'A imagem de satélite é a mediana de 2021, sem nuvens, e de perto cada ponto dela vale 450 m. As represas levam azul por cima, em um contorno que não muda com o nível: o de hoje está na ficha da usina.',
      mapa ? 'As serras estão exageradas de 10 a 35 vezes, para aparecerem na escala do país. As posições são as do cadastro do ONS.' : 'As posições são as do cadastro do ONS.',
      d.sem_lugar.length ? `Sem coordenada no cadastro, ${d.sem_lugar.length} ficam fora do mapa e seguem nos diagramas: ${d.sem_lugar.join(', ')}.` : null,
      ['Imagem de satélite: © ', fora('https://esa-worldcover.org/en/data-access', 'ESA WorldCover 2021'), ', com dados modificados do Copernicus Sentinel (2021) processados pelo consórcio ESA WorldCover, licença CC BY 4.0. A central reduziu, clareou e sombreou a imagem, pintou as represas e completou a água da costa, onde a imagem acaba.'],
      ['Relevo: ', fora('https://www.ncei.noaa.gov/products/etopo-global-relief-model', 'ETOPO 2022'), ', da NOAA. Rios e represas: ', fora('https://www.naturalearthdata.com/', 'Natural Earth'), '. Os dois são de domínio público. Bacias e limites dos estados: IBGE, simplificados.'],
    ])),
    veja(['cascatas', 'Diagramas das usinas'], ['operacao', 'Operação do dia'], ['hidrologia', 'Reservatórios'], ['entenda', 'Entenda a operação']),
  ];
};

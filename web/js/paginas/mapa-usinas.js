// Mapa 3D das usinas: cada uma no lugar dela, sobre o relevo de verdade. A coluna mostra a água que sai, a que está guardada ou a geração.
import { h, s, dados, num, dia, segmentos, seletor, cabeca, secao, tabela, aviso, gravar } from '../nucleo.js';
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
const desenhos = { mais: 'M8 3.500v9M3.500 8h9', menos: 'M3.500 8h9', esquerda: 'M4 8.500a4.500 4.500 0 1 0 1.600-3.700M5.900 1.800 5.400 5l3.200.500', direita: 'M12 8.500a4.500 4.500 0 1 1-1.600-3.700M10.100 1.800l.500 3.200-3.200.500', tudo: 'M2.500 6V2.500H6M10 2.500h3.500V6M13.500 10v3.500H10M6 13.500H2.500V10' };
const icone = (d) => s('svg', { viewBox: '0 0 16 16', 'aria-hidden': 'true' }, s('path', { d: desenhos[d] }));

export default async (params) => {
  const d = await dados('usinas'), us = d.usinas, por = Object.fromEntries(us.map((u) => [u.id, u])), rios = [...new Map(us.map((u) => [u.diagrama, u.grupo]))].sort((a, b) => a[1].localeCompare(b[1])), deCima = {};
  for (const u of us) for (const k of ['jusante', 'desvio']) if (u[k] && u[k] !== u.id) (deCima[u[k]] ||= []).push(u);
  const est = { ver: VISTAS[params.ver] ? params.ver : 'agua', quando: d.agora && params.quando !== 'dia' ? 'agora' : 'dia', rio: rios.some(([r]) => r === params.rio) ? params.rio : '', usina: por[params.usina] ? params.usina : null };
  let pedida = Boolean(est.usina);
  const maiores = Object.fromEntries(Object.entries(VISTAS).map(([k, v]) => [k, v.maior(us)])), valor = (u) => (est.quando === 'agora' ? u.agora || {} : u), dentro = (u) => !est.rio || u.diagrama === est.rio;
  const guardar = () => gravar({ ver: est.ver === 'agua' ? null : est.ver, quando: est.quando === 'dia' && d.agora ? 'dia' : null, rio: est.rio || null, usina: pedida ? est.usina : null });
  /** A usina que serve de exemplo quando ninguém escolheu uma: a que mais verte do rio. */
  const exemplo = () => us.filter(dentro).sort((a, b) => (valor(b).vertida || 0) - (valor(a).vertida || 0) || (soma(valor(b)) || 0) - (soma(valor(a)) || 0))[0].id;
  est.usina ||= exemplo();
  const momento = () => (est.quando === 'agora' ? `24 horas até ${horaDe(d.agora)}` : `${dia(d.dia)}, média do dia`);

  // ---- o que o mapa desenha
  const formasDe = () => us.map((u) => { const f = VISTAS[est.ver].forma(u, valor(u), maiores[est.ver]); return { ...f, apagada: !dentro(u), tom: f.neutra ? [0.55, 0.61, 0.69] : null }; });
  const ligacoes = () => us.filter(dentro).flatMap((u) => {
    const v = valor(u), q = soma(v), elo = (de, para, x, laranja) => (de && para && de !== para ? [{ de: [de.lon, de.lat], para: [para.lon, para.lat], larg: Math.min(6, 1.3 + 5 * Math.sqrt(Math.max(0, x || 0) / maiores.agua)), laranja }] : []);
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
  let mapa = null, desenho;
  /** Sem WebGL, ou se a placa de vídeo largar o desenho no meio, o mesmo mapa visto de cima. */
  function plano() {
    mapa = null; desenho = area((larg) => mapaPlano(base, larg, us, formasDe(), est.usina, (id) => escolher(id)));
    palco.replaceChildren(desenho); palco.desenhar = desenho.desenhar; semRelevo.hidden = false;
  }
  try {
    mapa = await abrirMapa3D({ usinas: us, formasDe, ligacoes, aoEscolher: (id) => { parar(); escolher(id); }, aoPassar: (u, x, y) => (u ? mostrarDica(u.nome, linhasDaDica(u), x, y) : esconderDica()), aoPerder: plano });
  } catch (e) { console.error(e); }

  let deitado = false; // quase de cima: inclinado um pouco, para a parte azul das colunas ainda aparecer
  const comando = (i, texto, aoClicar) => h('button', { type: 'button', title: texto, 'aria-label': texto, onclick: (e) => { parar(); aoClicar(e.currentTarget); } }, desenhos[i] ? icone(i) : i);
  const enquadrar = () => { mapa.enquadrar(est.rio ? new Set(us.filter(dentro).map((u) => u.id)) : null, { inclina: deitado ? DE_CIMA : est.rio ? 0.85 : 0.72 }); };
  const comandos = mapa ? h('div', { class: 'comandos3d so-na-pagina', role: 'group', 'aria-label': 'Mover o mapa' },
    comando('mais', 'Aproximar', () => mapa.aproximar(0.65)), comando('menos', 'Afastar', () => mapa.aproximar(1.55)), comando('esquerda', 'Girar para a esquerda', () => mapa.virar(-0.45)), comando('direita', 'Girar para a direita', () => mapa.virar(0.45)),
    comando('2D', 'Ver de cima', (b) => { deitado = !deitado; b.textContent = deitado ? '3D' : '2D'; b.title = deitado ? 'Ver inclinado' : 'Ver de cima'; b.setAttribute('aria-label', b.title); mapa.inclinar(deitado ? DE_CIMA : 0.75); }), comando('tudo', 'Ver tudo', enquadrar)) : null;
  if (mapa) { desenho = mapa.el; semRelevo.hidden = true; palco.append(desenho, comandos); palco.desenhar = mapa.desenhar; } else plano();

  const titulo = h('span'), sub = h('span'), chaves = h('ul', { class: 'legenda' }), quando = h('p', { class: 'fino momento' }), lista = h('div');
  const quadro = moldura({ titulo, sub, nome: 'Mapa das usinas', antes: h('div', { class: 'acima3d' }, chaves, quando), desenho: palco, semTabela: true, recentePrimeiro: false, ref: [DIA, HORA], fonte: `${FONTE}. Relevo: ETOPO 2022, NOAA. Rios e represas: Natural Earth`,
    pegar: () => [[['Rio', 'texto'], ...COLUNAS.map((c) => [c.nome, c.tipo, c.casas]), ['Latitude', 'numero', 4], ['Longitude', 'numero', 4]], us.filter(dentro).map((u) => { const l = linha(u, valor(u)); return [u.grupo, ...COLUNAS.map((c) => l[c.id] ?? null), u.lat, u.lon]; })] });
  const repintar = () => { if (desenho.clientWidth) desenho.replaceChildren(desenho.desenhar(Math.round(desenho.clientWidth))); };
  function refazer() {
    const v = VISTAS[est.ver]; titulo.textContent = v.titulo; sub.textContent = v.sub; quando.textContent = `${momento()[0].toUpperCase()}${momento().slice(1)}.`;
    chaves.replaceChildren(...v.chaves.map(([n, cor]) => h('li', {}, h('i', { class: 'chave cheia', style: { '--cor': cor } }), n)));
    if (mapa) mapa.atualizar(); else repintar();
    mostrarFicha();
    lista.replaceChildren(tabela({ linhas: us.filter(dentro).map((u) => ({ ...linha(u, valor(u)), rio: u.grupo })), colunas: [COLUNAS[0], { id: 'rio', nome: 'Rio', tipo: 'texto' }, ...COLUNAS.slice(1)], ordem: { id: 'sai', desc: true }, altura: '460px', nome: `usinas ${est.quando === 'agora' ? 'últimas 24 horas' : d.dia}`, aoClicar: (l) => { parar(); escolher(l.id, true); palco.scrollIntoView({ behavior: 'smooth', block: 'center' }); },
      ref: [DIA, HORA, GERACAO], nota: `${momento()}. Vazões em m³/s. Fonte: ${FONTE}.` }));
    guardar();
  }
  function escolher(id, voar) {
    est.usina = id; pedida = true; mostrarFicha(); if (mapa) mapa.escolher(id); else repintar(); guardar();
    if (est.rio && !dentro(por[id])) { trocarRio(''); }
    if (voar) mapa?.irPara(id);
  }
  const doRio = seletor({ rotulo: 'Rio', valor: est.rio, opcoes: [['', 'Todos'], ...rios], aoMudar: (r) => { parar(); trocarRio(r); if (mapa) enquadrar(); } });
  function trocarRio(r) { est.rio = r; doRio.querySelector('select').value = r; if (!dentro(por[est.usina])) { est.usina = exemplo(); pedida = false; mapa?.escolher(est.usina); } refazer(); }
  const busca = seletor({ rotulo: 'Ir para uma usina', valor: '', opcoes: [['', 'Escolha'], ...rios.map(([r, n]) => ({ grupo: n, itens: us.filter((u) => u.diagrama === r).map((u) => [u.id, u.nome]).sort((a, b) => a[1].localeCompare(b[1])) }))], aoMudar: (id) => { if (id) { parar(); escolher(id, true); } } });
  refazer();
  mapa?.escolher(est.usina);
  if (pedida) mapa?.irPara(est.usina, 11); else if (est.rio && mapa) enquadrar();

  return [
    cabeca('Mapa 3D das usinas', 'As hidrelétricas do SIN no lugar de cada uma, sobre o relevo, com a água que passa por elas, a que verte e a que está guardada.', [DIA, HORA, GERACAO]),
    semRelevo,
    h('div', { class: 'filtros' }, segmentos({ rotulo: 'As colunas mostram', opcoes: Object.entries(VISTAS).map(([k, v]) => [k, v.nome]), valor: est.ver, aoMudar: (v) => { est.ver = v; refazer(); } }),
      d.agora ? segmentos({ rotulo: 'Período', opcoes: [['agora', 'Últimas 24 horas'], ['dia', `Dia ${dia(d.dia)}`]], valor: est.quando, aoMudar: (v) => { est.quando = v; refazer(); } }) : null, doRio, busca),
    h('div', { class: 'cascata mapa3d' }, quadro, ficha),
    secao('Os números do mapa', 'Clique em uma linha para ir até a usina.', lista),
    secao('Como ler', null, notas([
      mapa ? 'Para mover: arraste. Para girar e inclinar: arraste com o botão direito ou com Shift; no celular, use dois dedos. A roda do mouse aproxima depois de um clique no mapa. No teclado, as setas movem, Shift e setas giram, mais e menos aproximam e afastam.' : null,
      'A linha entre duas usinas diz para onde a água vai, com a grossura da vazão; a linha laranja é a de uma usina que verteu mais da metade do que soltou. Ela vai em linha reta: o caminho do rio é o traço fino azul.',
      'O volume da coluna, e não só a altura, segue o valor. Uma coluna com o dobro da altura de outra vale oito vezes mais.',
      'No tanque, a largura é a energia que cabe no reservatório cheio, em MWmês, contando o que a água dele ainda gera nas usinas de baixo. É a mesma conta da EAR máxima do ONS. As usinas a fio d\'água aparecem como pontos cinza, porque quase não guardam.',
      mapa ? 'As serras estão exageradas de 10 a 35 vezes, para aparecerem na escala do país. As posições são as do cadastro do ONS.' : 'As posições são as do cadastro do ONS.',
      d.sem_lugar.length ? `Sem coordenada no cadastro, ${d.sem_lugar.length} ficam fora do mapa e seguem nos diagramas: ${d.sem_lugar.join(', ')}.` : null,
      ['Relevo: ', fora('https://www.ncei.noaa.gov/products/etopo-global-relief-model', 'ETOPO 2022'), ', da NOAA. Rios e represas: ', fora('https://www.naturalearthdata.com/', 'Natural Earth'), '. Os dois são de domínio público. Limites dos estados: IBGE, simplificados.'],
    ])),
    veja(['cascatas', 'Diagramas das usinas'], ['operacao', 'Operação do dia'], ['hidrologia', 'Reservatórios'], ['entenda', 'Entenda a operação']),
  ];
};

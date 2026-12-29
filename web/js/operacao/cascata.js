// A cascata de um rio: as usinas na ordem em que a água passa por elas, com o que chega, o que sai e o que verte. No molde dos diagramas do IPDO.
import { h, s, num } from '../nucleo.js';
import { largura, mostrarDica, esconderDica } from '../graficos.js';

const NEGRITO = '650 12px system-ui, "Segoe UI", sans-serif', TETO = { 1: 620, 2: 460, 3: 330 }, REDONDAS = [10000, 5000, 2000, 1000, 500, 200, 100, 50, 20, 10];
const ESTREITO = { eixo: 25, meia: 17, alto: 25, texto: 48, bloco: 86 }, FOLGADO = { eixo: 36, meia: 22, alto: 30, texto: 68, bloco: 60 };
export const vazao = (v) => num(v, v && Math.abs(v) < 10 ? 1 : 0);
export const VERTE = 1; // m³/s: abaixo disso é arredondamento
export const parteVertida = (v) => (v.vertida >= VERTE && v.defluente ? (100 * v.vertida) / v.defluente : null);

/** Quebra o nome em até duas linhas. */
function quebrar(nome, cabe) {
  if (largura(nome, NEGRITO) <= cabe) return [nome];
  const p = nome.split(' ');
  let melhor = [nome];
  for (let i = 1; i < p.length; i++) { const q = [p.slice(0, i).join(' '), p.slice(i).join(' ')], pior = (x) => Math.max(...x.map((t) => largura(t, NEGRITO))); if (melhor.length < 2 || pior(q) < pior(melhor)) melhor = q; }
  return melhor;
}
/** Reservatório: um funil que enche com o volume útil. Fio d'água: um círculo. Represa que só guarda ou desvia: o funil sem cor. */
export function simbolo(tipo, cx, y, meia, alto, pct) {
  if (tipo === 'fio') return [s('circle', { cx, cy: y + alto / 2, r: alto / 2 - 1.5, fill: 'var(--trilho)', stroke: 'var(--agua)', 'stroke-width': 2 })];
  const fundo = meia * 0.36, em = (k) => fundo + (meia - fundo) * k, forma = (k) => `M${cx - em(k)} ${y + alto * (1 - k)}H${cx + em(k)}L${cx + fundo} ${y + alto}H${cx - fundo}Z`, cor = tipo === 'represa' ? 'var(--contexto)' : 'var(--agua)';
  return [s('path', { d: forma(1), fill: tipo === 'represa' ? 'var(--leve)' : 'var(--trilho)' }), pct > 0 ? s('path', { d: forma(Math.min(1, pct / 100)), fill: cor }) : null, s('path', { d: forma(1), fill: 'none', stroke: cor, 'stroke-width': 1.5, 'stroke-linejoin': 'round' })];
}
const icone = (tipo, pct) => s('svg', { viewBox: '0 0 22 14', width: 22, height: 14, 'aria-hidden': 'true' }, simbolo(tipo, 11, 1, 10, 12, pct));
const traco = (cor, tracejado) => s('svg', { viewBox: '0 0 22 14', width: 22, height: 14, 'aria-hidden': 'true' }, s('line', { x1: 0, x2: 22, y1: 7, y2: 7, stroke: cor, 'stroke-width': tracejado ? 3 : 6, 'stroke-dasharray': tracejado ? '5 3' : null }));
export const legendaDaCascata = (r) => h('ul', { class: 'legenda' }, [[icone('reservatorio', 60), 'reservatório, cheio até o volume útil'], [icone('fio'), "fio d'água"], ...(r.nos.some((n) => n.tipo === 'represa') ? [[icone('represa'), 'represa sem usina']] : []),
  [traco('var(--agua)'), 'água que gerou'], [traco('var(--vertida)'), 'água vertida'], ...(r.nos.some((n) => n.desvio) || r.chegam.some((c) => c.desvio) ? [[traco('var(--agua)', true), 'canal, túnel ou bombeamento']] : [])].map(([i, t]) => h('li', {}, i, t)));

/** Curvas pequenas da vazão que saiu: azul o que gerou, laranja o que verteu. */
function miudo(x, y, l, a, v, i) {
  const n = v.defluente?.length || 0, maior = Math.max(...(v.defluente || [0]).map((q) => q || 0));
  if (n < 2 || !maior) return [];
  const px = (k) => (x + (l * k) / (n - 1)).toFixed(1), py = (q) => (y + a - (a * Math.max(0, q || 0)) / maior).toFixed(1), curva = (de) => `M${px(0)} ${y + a}${de.map((q, k) => `L${px(k)} ${py(q)}`).join('')}L${px(n - 1)} ${y + a}Z`;
  return [s('path', { d: curva(v.defluente), fill: 'var(--agua)', opacity: 0.55 }), v.vertida?.some((q) => q >= VERTE) ? s('path', { d: curva(v.vertida), fill: 'var(--vertida)' }) : null, s('line', { x1: x, x2: x + l, y1: y + a, y2: y + a, stroke: 'var(--eixo)' }),
    i < n ? s('line', { x1: px(i), x2: px(i), y1: y - 2, y2: y + a, stroke: 'var(--tinta)', 'stroke-width': 1.5 }) : null];
}

/**
 * r: a resposta de cascata/<id>. valor(id): as medidas da usina no momento escolhido. chegam: [{ rio, diagrama, para, desvio, v }]. maior: a vazão que vale a grossura máxima.
 * quando: o texto do momento, e indice, a posição dele na série dos dias.
 */
export function desenharCascata(larg, { r, valor, chegam, maior, escolhida, escolher, quando, indice }) {
  const colunas = 1 + Math.max(...r.nos.map((n) => n.coluna)), linhas = 1 + Math.max(...r.nos.map((n) => n.linha)), margem = chegam.length ? (larg < 560 ? 138 : 172) : 0;
  const lc = Math.min(TETO[colunas] || 280, Math.max(124, (larg - margem) / colunas)), folgado = lc >= 238, g = folgado ? FOLGADO : ESTREITO, total = Math.ceil(margem + lc * colunas), inicio = Math.max(0, (larg - total) / 2) + margem;
  const por = Object.fromEntries(r.nos.map((n) => [n.id, n])), topo = 34;
  // Entre duas linhas de usinas, o vão é maior onde um rio atravessa para outra coluna ou passa ao lado de uma usina.
  const vaos = Array.from({ length: linhas }, (_, l) => (r.nos.some((n) => [n.jusante, n.desvio].some((k) => por[k] && ((n.linha === l && por[k].coluna !== n.coluna) || (n.linha <= l && por[k].linha > l && por[k].linha - n.linha > 1)))) ? 34 : 18));
  const x0 = (c) => inicio + lc * c, cx = (n) => x0(n.coluna) + g.eixo, alturas = vaos.reduce((v, a) => [...v, v.at(-1) + g.bloco + a], [topo]), y0 = (l) => alturas[l], altura = y0(linhas) + 10, W = Math.max(larg, total);
  const svg = s('svg', { viewBox: `0 0 ${W} ${altura}`, height: altura, role: 'group', 'aria-label': `${r.nome}: ${quando}`, style: W > larg ? { width: `${W}px` } : {} });
  const w = (q) => (q == null ? 0 : Math.min(26, Math.max(1.6, (15 * Math.abs(q)) / maior)));

  // As ligações: quem recebe de quem, e em que ponto do símbolo cada uma encosta.
  const elos = [];
  for (const n of r.nos) {
    const v = valor(n.id);
    if (por[n.jusante]) elos.push({ de: n, para: por[n.jusante], q: v.defluente, verte: v.vertida || 0 });
    // Canal sem vazão publicada: se a usina do outro lado só recebe por ele, a água que chega nela é a dele.
    const so = por[n.desvio] && !r.nos.some((o) => o.jusante === n.desvio || (o.desvio === n.desvio && o !== n)), la = so ? valor(n.desvio) : {};
    if (por[n.desvio]) elos.push({ de: n, para: por[n.desvio], q: v.transferida ?? la.afluente ?? la.defluente ?? null, desvio: true });
  }
  const pulo = (e) => e.para.linha - e.de.linha !== 1, lado = (e, outro) => (pulo(e) ? -0.5 : outro.coluna - (outro === e.para ? e.de : e.para).coluna);
  for (const n of r.nos) {
    for (const [lista, campo, outro] of [[elos.filter((e) => e.de === n), 'xs', 'para'], [elos.filter((e) => e.para === n && e.para.linha > e.de.linha), 'xt', 'de']]) {
      lista.sort((a, b) => lado(a, a[outro]) - lado(b, b[outro]));
      let x = cx(n) - lista.reduce((t, e) => t + w(e.q) + 2, -2) / 2;
      for (const e of lista) { e[campo] = x + w(e.q) / 2; x += w(e.q) + 2; }
    }
  }
  const pe = (n) => y0(n.linha) + g.alto + 1;
  const caminho = (e) => {
    const y1 = pe(e.de), y2 = y0(e.para.linha) - 2, corte = y0(e.de.linha) + g.bloco, dl = e.para.linha - e.de.linha, xl = x0(e.para.coluna) + (folgado ? 7 : 3);
    if (dl === 1) return Math.abs(e.xs - e.xt) < 0.5 ? `M${e.xs} ${y1}V${y2}` : `M${e.xs} ${y1}${e.de.coluna === e.para.coluna ? '' : `V${corte}`}C${e.xs} ${(corte + y2) / 2} ${e.xt} ${(corte + y2) / 2} ${e.xt} ${y2}`;
    if (dl > 1) { // passa ao lado da usina que está no meio
      const a = e.de.coluna === e.para.coluna ? y1 : corte, b = a + 32, c = y2 - 28;
      return `M${e.xs} ${y1}V${a}C${e.xs} ${(a + b) / 2} ${xl} ${(a + b) / 2} ${xl} ${b}V${c}C${xl} ${(c + y2) / 2} ${e.xt} ${(c + y2) / 2} ${e.xt} ${y2}`;
    }
    const yb = corte + 9, yt = y0(e.para.linha) + g.alto / 2; // bombeamento: a água sobe
    e.lado = true;
    return `M${e.xs} ${y1}V${yb - 6}Q${e.xs} ${yb} ${e.xs + 6} ${yb}H${xl - 6}Q${xl} ${yb} ${xl} ${yb - 6}V${yt + 6}Q${xl} ${yt} ${xl + 5} ${yt}H${cx(e.para) - g.meia - 6}`;
  };
  const agua = (d, q, verte, desvio) => {
    if (q == null) return [s('path', { d, fill: 'none', stroke: 'var(--eixo)', 'stroke-width': 1.5, 'stroke-dasharray': '2 4' })];
    if (desvio) return [s('path', { d, fill: 'none', stroke: 'var(--agua)', 'stroke-width': Math.max(2, w(q)), 'stroke-dasharray': '7 4', opacity: q ? 1 : 0.4 })];
    const parte = verte >= VERTE ? Math.min(1, verte / (q || 1)) : 0;
    if (w(q) < 3) return [s('path', { d, fill: 'none', stroke: parte > 0.5 ? 'var(--vertida)' : 'var(--agua)', 'stroke-width': w(q) })]; // fina demais para duas cores: fica a da maior parte
    return [s('path', { d, fill: 'none', stroke: 'var(--agua)', 'stroke-width': w(q) }), parte ? s('path', { d, fill: 'none', stroke: 'var(--vertida)', 'stroke-width': Math.max(1, w(q) * parte) }) : null,
      w(q) >= 3 ? s('path', { d, class: 'corrente', fill: 'none', stroke: 'var(--quadro)', 'stroke-width': 1.4, 'stroke-dasharray': '3 11', 'stroke-linecap': 'round' }) : null];
  };
  for (const e of elos) {
    const d = caminho(e), x = e.lado ? cx(e.para) - g.meia - 1 : e.xt, y = y0(e.para.linha);
    svg.append(...agua(d, e.q, e.verte, e.desvio).filter(Boolean));
    if (e.desvio && e.q) svg.append(s('path', { d: e.lado ? `M${x} ${y + g.alto / 2}l-8 -5v10z` : `M${x} ${y}l-5 -8h10z`, fill: 'var(--agua)' }));
  }
  // O que entra de outro rio, pela esquerda.
  const pilhas = {};
  for (const c of chegam) {
    const n = por[c.para], k = (pilhas[c.para] = (pilhas[c.para] ?? -1) + 1), y = y0(n.linha) + 3 + k * 23, x = margem - 30, sai = c.desvio && c.v < 0;
    const alvo = [cx(n) - g.meia + 3 * (k + 1), y0(n.linha) + 6 + 8 * k], d = `M${x + 4} ${y + 6}C${x + 24} ${y + 6} ${alvo[0] - 26} ${alvo[1]} ${alvo[0]} ${alvo[1]}`;
    svg.append(...agua(d, c.v, c.verte || 0, c.desvio).filter(Boolean), s('a', { href: `#cascatas?rio=${c.diagrama}` }, s('text', { x, y: y + 10, 'text-anchor': 'end', class: 'ligado' }, `${larg < 560 ? '' : c.desvio ? (sai ? 'ao ' : 'canal do ') : 'do '}${c.rio}`),
      s('title', {}, `${c.nomes.join(', ')}: abrir o diagrama`)), s('text', { x: x - largura(`${larg < 560 ? '' : c.desvio ? (sai ? 'ao ' : 'canal do ') : 'do '}${c.rio}`) - 6, y: y + 10, 'text-anchor': 'end', class: 'num rotulo' }, vazao(c.v == null ? null : Math.abs(c.v))));
  }

  for (const n of r.nos) {
    const v = valor(n.id), y = y0(n.linha), x = x0(n.coluna), tx = x + g.texto, cabe = lc - g.texto - 6, parte = parteVertida(v), abrir = () => escolher(n.id);
    // Depois da última usina do desenho, a água segue para outro diagrama, para um rio ou para o mar.
    const sai = r.seguem.filter((q) => q.de === n.id), reto = sai.find((q) => !q.desvio), canal = sai.find((q) => q.desvio);
    if (!por[n.jusante] && (reto || n.fim)) {
      const solto = !por[n.desvio] || por[n.desvio].linha !== n.linha + 1, xe = solto ? cx(n) : x + (folgado ? 7 : 3), yf = y + g.bloco + (n.linha === linhas - 1 ? 16 : 6);
      svg.append(...agua(solto ? `M${xe} ${pe(n)}V${yf}` : `M${cx(n) - 6} ${pe(n)}C${cx(n) - 6} ${pe(n) + 14} ${xe} ${pe(n) + 10} ${xe} ${pe(n) + 26}V${yf}`, v.defluente, v.vertida || 0).filter(Boolean));
      if (solto || n.linha === linhas - 1) {
        const t = reto ? `para ${reto.nome}` : `para o ${n.fim}`, texto = s('text', { x: xe + 14, y: yf, class: reto ? 'ligado' : null }, largura(t) > lc - g.eixo - 16 ? t.replace(/,.*| \(.*/, '') : t);
        svg.append(reto ? s('a', { href: `#cascatas?rio=${reto.diagrama}&usina=${reto.id}` }, texto, s('title', {}, `Abrir o diagrama ${reto.rio}`)) : texto);
      }
    }
    const linhasDoNome = folgado ? [n.nome] : quebrar(n.nome, cabe), itens = [];
    let yt = y + 11;
    for (const t of linhasDoNome) { itens.push(s('text', { x: tx, y: yt, class: 'rotulo forte' }, t)); yt += 13; }
    const escrever = (t, cor) => { yt += 1; if (cor) itens.push(s('rect', { x: tx, y: yt - 8, width: 8, height: 8, rx: 2, fill: cor })); itens.push(s('text', { x: tx + (cor ? 12 : 0), y: yt, class: 'num' }, t)); yt += 13; };
    const altitude = v.nivel == null ? null : `${num(v.nivel, 2)} m`, cheio = v.volume == null || n.tipo === 'fio' ? null : `${num(v.volume, 1)}%`;
    const desvia = n.desvio && v.transferida ? `${v.transferida > 0 ? 'desvia' : 'recebe pelo canal'} ${vazao(Math.abs(v.transferida))}` : null;
    if (v.defluente == null && v.nivel == null) escrever('sem leitura');
    else if (folgado) {
      yt += 1;
      escrever([cheio, n.tipo === 'fio' ? "fio d'água" : null, altitude].filter(Boolean).join(' · '));
      escrever([v.afluente == null ? null : `chega ${vazao(v.afluente)}`, `sai ${vazao(v.defluente)}`].filter(Boolean).join(' · ') + ' m³/s');
      if (parte != null) escrever(`verte ${vazao(v.vertida)}, ${num(parte)}%`, 'var(--vertida)');
      if (desvia) escrever(desvia, 'var(--agua)');
    } else {
      if (cheio || (altitude && linhasDoNome.length < 2)) escrever(cheio || altitude);
      if (v.afluente != null) escrever(`chega ${vazao(v.afluente)}`);
      escrever(`sai ${vazao(v.defluente)}`);
      if (parte != null) escrever(`verte ${vazao(v.vertida)}`, 'var(--vertida)');
      if (desvia) escrever(desvia.replace('recebe pelo canal', 'recebe'), 'var(--agua)');
    }
    const lspark = lc - g.texto - 196, dica = (e) => mostrarDica(`${n.nome}, ${quando}`, [...(altitude ? [[altitude, 'nível']] : []), ...(v.volume != null && n.tipo !== 'fio' ? [[`${num(v.volume, 1)}%`, 'do volume útil']] : []), ...(v.afluente == null ? [] : [[vazao(v.afluente), 'm³/s chegaram']]),
      [vazao(v.turbinada), 'm³/s passaram pelas turbinas', 'var(--agua)', 'cheia'], ...(v.vertida >= VERTE ? [[vazao(v.vertida), 'm³/s verteram', 'var(--vertida)', 'cheia']] : []), ...(v.geracao == null ? [] : [[num(v.geracao), 'MW médios gerados']])], e.clientX, e.clientY);
    svg.append(s('g', { class: 'usina', 'data-id': n.id, tabindex: 0, role: 'button', 'aria-pressed': String(n.id === escolhida), 'aria-label': `${n.nome}: chega ${vazao(v.afluente)}, sai ${vazao(v.defluente)}, verte ${vazao(v.vertida)} metros cúbicos por segundo`,
      onclick: () => { esconderDica(); abrir(); }, onkeydown: (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); abrir(); } }, onpointermove: dica, onpointerleave: esconderDica },
      s('rect', { class: 'fundo', x: x + (folgado ? 11 : 6), y: y - 5, width: lc - (folgado ? 15 : 8), height: g.bloco + 1, rx: 8, fill: n.id === escolhida ? 'var(--marca)' : 'transparent' }),
      simbolo(n.tipo, cx(n), y, g.meia, g.alto, v.volume), itens, lspark >= 70 ? miudo(x + lc - Math.min(lspark, 220) - 12, y + 4, Math.min(lspark, 220), 40, r.valores[n.id], indice) : null));
    if (canal && v.transferida) svg.append(s('text', { x: tx, y: y + g.bloco + 8 }, `canal: ${v.transferida > 0 ? 'para' : 'de'} ${canal.nome}`));
  }
  const escala = REDONDAS.find((q) => q <= maior * 0.75) || 10;
  svg.append(s('text', { x: 0, y: 12, class: 'rotulo forte' }, quando), s('line', { x1: larg - 26, x2: larg, y1: 8, y2: 8, stroke: 'var(--agua)', 'stroke-width': w(escala) }), s('text', { x: larg - 32, y: 12, 'text-anchor': 'end' }, `${num(escala)} m³/s`));
  return svg;
}

// Gráficos em SVG. Regras: um eixo por gráfico, linha de 2 px, coluna de até 24 px com 2 px de respiro,
// dica única com todas as séries (mouse, toque ou setas do teclado) e tabela equivalente em cada gráfico.
import { h, s, num, data, dia, hora, mes, ms, MESES, botoesExportar, carimboTexto, pe, tabela, estatico, solta } from './nucleo.js';

const DIA = 864e5;
const fonteTexto = '11px system-ui, "Segoe UI", sans-serif';
const _tela = document.createElement('canvas').getContext('2d');
export const largura = (t, f = fonteTexto) => { _tela.font = f; return _tela.measureText(t).width; };

// ---------------------------------------------------------------- escalas

function passos(min, max, n) {
  if (min === max) { min -= 1; max += 1; }
  const bruto = (max - min) / n, p = 10 ** Math.floor(Math.log10(bruto)), r = bruto / p;
  const passo = p * (r <= 1 ? 1 : r <= 2 ? 2 : r <= 2.5 ? 2.5 : r <= 5 ? 5 : 10);
  const v = [];
  for (let x = Math.floor(min / passo + 1e-9) * passo; x < max + passo * (1 - 1e-9); x += passo) v.push(+x.toPrecision(12));
  return { v, passo };
}
function formatoEixo(v, passo) {
  const maior = Math.max(...v.map(Math.abs));
  if (maior >= 10000) { const c = (passo / 1000) % 1 ? 1 : 0; return (x) => (x === 0 ? '0' : `${num(x / 1000, c)} mil`); }
  const c = passo % 1 === 0 ? 0 : (passo * 10) % 1 === 0 ? 1 : 2;
  return (x) => num(x, c);
}

function marcasTempo(t0, t1, larg) {
  const dias = (t1 - t0) / DIA, cabem = Math.max(2, Math.floor(larg / 56));
  if (dias <= 3) {
    const passo = [3, 6, 12, 24].find((p) => (dias * 24) / p <= cabem) || 24, v = [];
    for (let t = Math.ceil(t0 / (passo * 36e5)) * passo * 36e5; t <= t1; t += passo * 36e5) v.push([t, t % DIA ? `${new Date(t).getUTCHours()}h` : dia(t)]);
    return v;
  }
  if (dias <= 100) {
    const passo = [1, 2, 3, 5, 7, 14, 21, 28].find((p) => dias / p <= cabem) || 28, v = [];
    for (let t = Math.floor(t1 / DIA) * DIA; t >= t0; t -= passo * DIA) v.unshift([t, dia(t)]);
    return v;
  }
  const a = new Date(t0), f = new Date(t1);
  const meses = (f.getUTCFullYear() - a.getUTCFullYear()) * 12 + f.getUTCMonth() - a.getUTCMonth();
  const passo = [1, 2, 3, 6].find((p) => meses / p <= cabem * 1.3);
  const v = [];
  if (passo) {
    for (let i = 0; i <= meses + 1; i++) {
      const t = Date.UTC(a.getUTCFullYear(), a.getUTCMonth() + i, 1), m = new Date(t).getUTCMonth();
      if (t >= t0 && t <= t1 && m % passo === 0) v.push([t, m ? MESES[m] : String(new Date(t).getUTCFullYear())]);
    }
    return v;
  }
  const anos = f.getUTCFullYear() - a.getUTCFullYear(), pa = [1, 2, 5, 10].find((p) => anos / p <= cabem) || 10;
  for (let y = Math.ceil(a.getUTCFullYear() / pa) * pa; y <= f.getUTCFullYear(); y += pa) if (Date.UTC(y, 0, 1) >= t0) v.push([Date.UTC(y, 0, 1), String(y)]);
  return v;
}

// Dia do ano em calendário bissexto: 0 a 365. Alinha 1º de março em todos os anos.
const INICIO_MES = [0, 31, 60, 91, 121, 152, 182, 213, 244, 274, 305, 335, 366];
export const diaDoAno = (d) => INICIO_MES[+d.slice(5, 7) - 1] + +d.slice(8, 10) - 1;
export const nomeDiaDoAno = (i) => { const m = INICIO_MES.findIndex((x) => x > i) - 1; return `${String(i - INICIO_MES[m] + 1).padStart(2, '0')}/${String(m + 1).padStart(2, '0')}`; };

function marcasX(tipo, x0, x1, larg, rotulos) {
  if (tipo === 'tempo') return marcasTempo(x0, x1, larg);
  if (tipo === 'ano') {
    const k = larg > 460 ? 1 : larg > 230 ? 2 : 3;
    return MESES.map((m, i) => [(INICIO_MES[i] + INICIO_MES[i + 1]) / 2, m, i]).filter(([, , i]) => i % k === 0);
  }
  if (tipo === 'hora') return (larg > 300 ? [0, 3, 6, 9, 12, 15, 18, 21] : [0, 6, 12, 18]).map((v) => [v, `${v}h`]);
  const cada = Math.ceil((rotulos.length * (Math.max(...rotulos.map((r) => largura(r))) + 10)) / larg);
  return rotulos.map((r, i) => [i, r]).filter(([i]) => (rotulos.length - 1 - i) % cada === 0);
}

// ---------------------------------------------------------------- dica

const caixa = () => document.getElementById('dica');
export function mostrarDica(titulo, linhas, x, y) {
  const d = caixa();
  d.replaceChildren(h('div', { class: 'quando' }, titulo), ...linhas.map(([valor, nome, cor, tipo]) => h('div', { class: 'linha' },
    cor ? h('i', { class: `chave ${tipo || ''}`, style: { '--cor': cor } }) : h('i'), h('b', {}, valor), h('span', {}, nome))));
  d.hidden = false;
  const r = d.getBoundingClientRect();
  let px = x + 14, py = y - r.height - 12;
  if (px + r.width > innerWidth - 8) px = x - r.width - 14;
  if (py < 8) py = y + 18;
  d.style.left = `${Math.max(8, px)}px`; d.style.top = `${Math.min(py, innerHeight - r.height - 8)}px`;
}
export const esconderDica = () => { caixa().hidden = true; };
addEventListener('scroll', esconderDica, { passive: true });

// ---------------------------------------------------------------- moldura comum

export const legenda = (itens) => (itens.length > 1 ? h('ul', { class: 'legenda' }, itens.map((i) =>
  h('li', {}, h('i', { class: `chave ${i.tipo === 'coluna' ? 'cheia' : i.traco ? 'traco' : ''}`, style: { '--cor': i.cor } }), i.nome))) : null);

/** Área redesenhada quando a largura muda. O `desenhar` fica à mão para a imagem, que tem largura própria. */
export function area(desenhar) {
  const el = Object.assign(h('div', { class: 'desenho' }), { desenhar });
  let antes = 0, quadro = 0;
  // O desenho fica para o quadro seguinte: mudar a altura dentro do observador faz o navegador acusar laço.
  new ResizeObserver(([e]) => {
    const l = Math.round(e.contentRect.width);
    if (l <= 0 || l === antes) return;
    antes = l;
    cancelAnimationFrame(quadro);
    quadro = requestAnimationFrame(() => el.replaceChildren(desenhar(l)));
  }).observe(el);
  return el;
}

/** Botão que transforma em imagem o quadro onde está ou, dentro de um painel, só o gráfico dele. O código vem no primeiro clique. */
export const botaoImagem = (dica) => (solta ? h('button', { type: 'button', class: 'liga', title: dica, onclick: (e) => {
  const b = e.currentTarget;
  import('./imagem.js').then((m) => m.abrir(b.closest('.quadro'), b.closest('.mini'))).catch((x) => { console.error(x); alert('A imagem não abriu. Recarregue a página e tente de novo.'); });
} }, s('svg', { viewBox: '0 0 16 16', 'aria-hidden': 'true' }, s('path', { d: 'M2 3h12v10H2zM2 11l3.500-3.500 3 3 2-2L14 12M10.500 6h.01' })), 'Imagem') : null);
/** Título de um painel com vários gráficos ou mapas, com a imagem de todos juntos. */
export const cabecaDePainel = (titulo, sub) => h('div', { class: 'cab dividido' }, h('div', {}, h('h2', {}, titulo), sub ? h('p', { class: 'fino' }, sub) : null), h('div', { class: 'ferramentas' }, botaoImagem('Imagem com todos juntos')));

/** Com o cartão do valor mais novo no alto, a legenda vai para o lado dele. */
const noAlto = (antes, leg) => { if (!leg || !antes?.classList?.contains('topo-do-grafico')) return [antes, leg]; antes.append(leg); return antes; };

/** Figura com título, legenda, desenho, a troca para tabela, a imagem e, no pé, a referência de data e hora e a fonte. `antes` e `embaixo`: o que vai entre o título e o desenho e logo depois dele. */
export function moldura({ titulo, sub, itens = [], antes, embaixo, desenho, fonte, nome, pegar, mini, nota, ref, tag = 'h2', recentePrimeiro = true, semTabela }) {
  const alvo = Object.assign(h('div', { class: 'alvo' }, desenho), { desenho });
  let tab = null;
  const troca = h('button', { type: 'button', class: 'liga', 'aria-pressed': 'false', onclick: () => {
    const ver = troca.getAttribute('aria-pressed') !== 'true';
    if (ver && !tab) {
      const [cols, linhas] = pegar();
      tab = tabela({ altura: '320px', semOrdem: true, max: mini ? 5000 : 500, colunas: cols.map(([n, tipo, casas], i) => ({ id: String(i), nome: n, tipo, casas, valor: (l) => l[i] })), linhas: recentePrimeiro ? linhas.slice().reverse() : linhas });
    }
    alvo.replaceChildren(ver ? tab : desenho);
    troca.setAttribute('aria-pressed', String(ver));
    troca.textContent = ver ? 'Gráfico' : 'Tabela';
  } }, 'Tabela');
  const texto = [titulo, sub, nota, fonte && `Fonte: ${fonte}`, carimboTexto(ref || [])].map((t) => [t].flat().filter((x) => typeof x === 'string').join('').trim()).filter(Boolean).join('\n');
  const cab = [h(mini ? 'h3' : tag, {}, titulo), sub ? h('p', { class: 'fino' }, sub) : null], depois = nota ? h('p', { class: 'fino', style: { 'margin-top': '6px' } }, nota) : null;
  if (mini) return h('figure', { class: 'mini' }, h('figcaption', { class: 'cab' }, cab), legenda(itens), alvo, depois, h('div', { class: 'pe' }, h('span', { class: 'fonte' }), troca, botaoImagem('Imagem só deste')));
  return h('figure', { class: 'quadro' },
    h('div', { class: 'cab dividido' }, h('figcaption', {}, cab), h('div', { class: 'ferramentas' }, semTabela ? null : troca, botoesExportar(nome || titulo, pegar, texto), botaoImagem('Copiar, baixar ou enviar como imagem'))),
    noAlto(antes, legenda(itens)), alvo, depois, embaixo, pe(ref, fonte && `Fonte: ${fonte}`));
}

// ---------------------------------------------------------------- linhas e colunas

/** Caminho SVG reduzido a mínimo e máximo por pixel, para séries longas. */
function caminho(xs, ys, px, py, { degrau, emenda, quebras } = {}) {
  let d = '', pena = false, col = null, ini, min, max, fim;
  const denso = xs.length > 2400;
  const ponto = (x, y) => { d += `${pena ? 'L' : 'M'}${x.toFixed(1)} ${y.toFixed(1)}`; pena = true; };
  const despejar = () => { if (col == null) return; ponto(col, py(ini)); if (max !== min) { ponto(col, py(min)); ponto(col, py(max)); ponto(col, py(fim)); } col = null; };
  for (let i = 0; i < xs.length; i++) {
    const v = ys[i];
    if (quebras?.has(i)) { despejar(); pena = false; }
    if (v == null) { if (!(emenda && ys[i + 1] != null)) { despejar(); pena = false; } continue; }
    const x = px(xs[i]);
    if (denso) {
      const c = Math.round(x);
      if (c !== col) { despejar(); col = c; ini = min = max = fim = v; } else { min = Math.min(min, v); max = Math.max(max, v); fim = v; }
    } else {
      if (degrau && pena) d += `H${x.toFixed(1)}`;
      ponto(x, py(v));
    }
  }
  despejar();
  return d;
}

/** Os trechos contínuos de uma série, em posições: onde falta valor ou o eixo pula, começa outro. */
function trechos(v, { emenda, quebras } = {}) {
  const saida = [];
  let atual = null;
  v.forEach((q, i) => {
    if (quebras?.has(i)) atual = null;
    if (q == null) { if (!(emenda && v[i + 1] != null)) atual = null; return; }
    if (!atual) saida.push(atual = []);
    atual.push(i);
  });
  return saida;
}

/** Afasta rótulos que se cobririam. Recebe o meio desejado e a altura de cada um e devolve os meios finais, na mesma ordem. */
function afastar(alvos, min, max, altos) {
  const ordem = alvos.map((_, i) => i).sort((a, b) => alvos[a] - alvos[b]), y = alvos.slice(), sobra = (k) => (altos[k] - 14) / 2; // o de uma linha pode encostar na beira; o de duas, não
  ordem.forEach((k, j) => { y[k] = Math.max(y[k], j ? y[ordem[j - 1]] + (altos[ordem[j - 1]] + altos[k]) / 2 : min + sobra(k)); });
  for (let j = ordem.length - 1, teto = max + 7; j >= 0; j--) { const k = ordem[j]; y[k] = Math.min(y[k], teto - altos[k] / 2); teto = y[k] - altos[k] / 2; }
  return y;
}

/** Coluna com ponta arredondada e base reta. */
function coluna(x, y0, y1, w, ponta) {
  const alt = Math.abs(y1 - y0), r = ponta ? Math.min(4, w / 2, alt) : 0, k = y1 < y0 ? 1 : -1;
  if (!r) return `M${x} ${y0}V${y1}H${x + w}V${y0}Z`;
  return `M${x} ${y0}V${y1 + k * r}Q${x} ${y1} ${x + r} ${y1}H${x + w - r}Q${x + w} ${y1} ${x + w} ${y1 + k * r}V${y0}Z`;
}

export const FORMATO_X = {
  tempo: data, hora: (v) => (v % 1 ? `${Math.floor(v)}h${Math.round((v % 1) * 60)}` : `${v}h`), ano: nomeDiaDoAno,
};

/**
 * op: { titulo, sub, unidade, casas, altura, x, tipoX: tempo|ano|hora|cat, rotulos, formatoX, fonte, nota,
 *   series: [{ nome, v, cor, tipo: linha|coluna, traco, largura, rotulo, frente, area }], empilhar,   frente: passa por cima das outras linhas; area: cheia até o zero
 *   fundo: [{ nome, v }], faixa: { nome, min, max, cor } ou uma lista, da mais larga para a mais estreita, refs: [{ valor, nome }], marcas: [{ x, nome }],
 *   zero, limites: [min, max], extra(i): [[valor, nome]], mini,   rotulo: true escreve o nome na ponta da linha; [valor, data], o último dado, em destaque
 *   marcasX(largura): [[x, nome]] para um eixo próprio, quebras: posições em que o eixo pula e a linha recomeça, emenda: um dia sem valor não corta a linha }
 */
export function grafico(op) {
  const { x, series, casas = 0, unidade = '', tipoX = 'tempo', rotulos, fundo = [], refs = [], marcas = [], empilhar } = op;
  const faixas = [op.faixa].flat().filter(Boolean);
  const formatoX = op.formatoX || (tipoX === 'cat' ? (i) => rotulos[i] : FORMATO_X[tipoX]);
  const colunas = series.filter((c) => c.tipo === 'coluna'), linhas = series.filter((c) => c.tipo !== 'coluna');
  const naTela = op.altura || (op.mini ? 130 : 250);
  const emenda = op.emenda ?? tipoX === 'ano', quebras = op.quebras?.length ? new Set(op.quebras) : null; // 29/02 não existe em ano comum: o traço passa direto
  const naFrente = [...linhas].sort((a, b) => !!a.frente - !!b.frente);

  // Limites do eixo
  let min = Infinity, max = -Infinity;
  const ver = (v) => { if (v != null) { if (v < min) min = v; if (v > max) max = v; } };
  for (const c of [...linhas, ...fundo]) c.v.forEach(ver);
  for (const f of faixas) { f.min.forEach(ver); f.max.forEach(ver); }
  refs.forEach((r) => ver(r.valor));
  if (colunas.length) {
    ver(0);
    if (empilhar) x.forEach((_, i) => { let p = 0, n = 0; for (const c of colunas) { const v = c.v[i] || 0; if (v > 0) p += v; else n += v; } ver(p); ver(n); });
    else for (const c of colunas) c.v.forEach(ver);
  }
  if (op.zero) ver(0);
  if (min > max) { min = 0; max = 1; }
  if (op.limites) { min = Math.min(min, op.limites[0]); max = Math.max(max, op.limites[1]); }
  const eixo = passos(min, max, op.mini ? 3 : 5);
  const y0 = eixo.v[0], y1 = eixo.v.at(-1), rotY = formatoEixo(eixo.v, eixo.passo);

  const posicoes = tipoX === 'cat' ? x.map((_, i) => i) : x;
  let banda = 0;
  if (colunas.length) { banda = Infinity; for (let i = 1; i < posicoes.length; i++) banda = Math.min(banda, posicoes[i] - posicoes[i - 1]); if (!Number.isFinite(banda)) banda = 1; }
  const x0 = posicoes[0] - banda / 2, x1 = posicoes.at(-1) + banda / 2;

  function desenhar(larg, minimo = 0) {
    const altura = Math.max(naTela, minimo, op.mini ? 0 : Math.min(330, Math.round(larg * 0.24))), esq = Math.ceil(Math.max(...eixo.v.map((v) => largura(rotY(v))))) + 8;
    const rotuladas = linhas.filter((c) => c.rotulo).map((c) => { let i = c.v.length - 1; while (i >= 0 && c.v[i] == null) i--; const [forte, fraco] = Array.isArray(c.rotulo) ? c.rotulo : [null, c.rotulo === true ? c.nome : c.rotulo]; return { c, i, forte, texto: fraco, larg: Math.max(largura(fraco, '12px system-ui, "Segoe UI", sans-serif'), forte ? largura(forte, '700 16px system-ui, "Segoe UI", sans-serif') : 0) }; }).filter((r) => r.i >= 0);
    const cabe = (r) => r.forte && ((posicoes[r.i] - x0) / (x1 - x0 || 1)) * (larg - esq - 8) + 12 + r.larg < larg - esq; // termina longe da beira: não precisa de margem
    const nomeRef = (r) => `${r.nome} ${num(r.valor, r.casas ?? casas)}`;
    const naMargem = [...rotuladas.filter((r) => !cabe(r)).map((r) => r.larg + 18), ...refs.map((r) => largura(nomeRef(r)) + 18)];
    const dir = naMargem.length ? Math.min(larg * 0.3, Math.ceil(Math.max(...naMargem))) : 8;
    const lp = Math.max(40, larg - esq - dir), px = (v) => esq + ((v - x0) / (x1 - x0 || 1)) * lp;
    // As marcas verticais têm o nome no alto. O que cobriria o de outra desce uma linha.
    const nomes = marcas.map((m) => { const xm = px(m.x), fim = m.lado ? m.lado === 'esq' : xm > esq + lp * 0.6, l = largura(m.nome) + 5; return { nome: m.nome, xm, fim, de: fim ? xm - l : xm, ate: fim ? xm : xm + l, linha: 0 }; }).sort((a, b) => a.xm - b.xm);
    nomes.forEach((m, i) => { while (nomes.slice(0, i).some((n) => n.linha === m.linha && n.ate + 6 > m.de && n.de < m.ate + 6)) m.linha++; });
    const topo = marcas.length ? 20 + 13 * Math.max(...nomes.map((m) => m.linha)) : 8, base = 22, ap = altura - topo - base;
    const py = (v) => topo + (1 - (v - y0) / (y1 - y0)) * ap;
    const svg = s('svg', { viewBox: `0 0 ${larg} ${altura}`, height: altura, tabindex: 0, role: 'img', 'aria-label': `${op.titulo}. ${typeof op.sub === 'string' ? op.sub : ''} Use as setas para ler os valores.` });
    const realce = colunas.length ? s('rect', { y: topo, height: ap, fill: 'var(--marca)', visibility: 'hidden' }) : null;
    if (realce) svg.append(realce);

    for (const v of eixo.v) {
      svg.append(s('line', { x1: esq, x2: esq + lp, y1: py(v), y2: py(v), stroke: v === 0 && (colunas.length || y0 < 0) ? 'var(--eixo)' : 'var(--grade)' }),
        s('text', { x: esq - 8, y: py(v) + 4, 'text-anchor': 'end', class: 'num' }, rotY(v)));
    }
    let ultimo = -Infinity;
    for (const [v, t] of op.marcasX ? op.marcasX(lp) : marcasX(tipoX, x0, x1, lp, rotulos)) {
      const m = largura(t) / 2, c = Math.max(esq + m - 6, Math.min(esq + lp + Math.min(dir, 8) - m, px(v)));
      if (c - m < ultimo + 6) continue;
      ultimo = c + m;
      svg.append(s('text', { x: c, y: altura - 6, 'text-anchor': 'middle', class: 'num' }, t));
    }

    const entre = (onde, alto, baixo) => { // o desenho entre duas curvas, nas posições dadas
      const ponto = (i, v) => `${px(posicoes[i]).toFixed(1)} ${py(v).toFixed(1)}`;
      return `M${[...onde.map((i) => ponto(i, alto(i))), ...[...onde].reverse().map((i) => ponto(i, baixo(i)))].join('L')}Z`;
    };
    for (const faixa of faixas) {
      const cheias = quebras ? trechos(faixa.min, { emenda, quebras }) : [x.map((_, i) => i).filter((i) => faixa.min[i] != null)];
      for (const t of cheias) if (t.length) svg.append(s('path', { d: entre(t, (i) => faixa.max[i], (i) => faixa.min[i]), fill: faixa.cor || 'var(--fundo-linha)', opacity: faixa.cor ? 0.2 : 0.45 }));
    }
    for (const c of linhas) if (c.area) for (const t of trechos(c.v, { emenda, quebras })) svg.append(s('path', { d: entre(t, (i) => c.v[i], () => 0), fill: c.cor, opacity: 0.13 }));
    for (const f of fundo) svg.append(s('path', { d: caminho(posicoes, f.v, px, py, { emenda, quebras }), fill: 'none', stroke: 'var(--fundo-linha)', 'stroke-width': 1 }));

    if (colunas.length) {
      const wBanda = (banda / (x1 - x0)) * lp, n = empilhar ? 1 : colunas.length;
      const vao = wBanda > 5 ? 2 : wBanda > 2.5 ? 1 : 0, w = Math.max(1, Math.min(24, (wBanda - vao) / n - (n > 1 ? 1 : 0)));
      const partes = colunas.map(() => '');
      x.forEach((_, i) => {
        const centro = px(posicoes[i]);
        if (empilhar) {
          for (const lado of [1, -1]) {
            const vis = colunas.map((c, k) => [k, c.v[i]]).filter(([, v]) => v != null && v * lado > 0);
            let soma = 0;
            vis.forEach(([k, v], j) => {
              const a = py(soma), b = py(soma + v), fim = j === vis.length - 1;
              soma += v;
              const folga = fim || Math.abs(a - b) < 4 || vao < 2 ? 0 : 2; // respiro entre segmentos
              partes[k] += coluna(+(centro - w / 2).toFixed(1), +a.toFixed(1), +(b + lado * folga).toFixed(1), +w.toFixed(1), fim && w >= 4);
            });
          }
        } else {
          colunas.forEach((c, k) => {
            const v = c.v[i];
            if (v == null || v === 0) return;
            partes[k] += coluna(+(centro - (n * (w + 1)) / 2 + k * (w + 1)).toFixed(1), +py(0).toFixed(1), +py(v).toFixed(1), +w.toFixed(1), w >= 4);
          });
        }
      });
      colunas.forEach((c, k) => svg.append(s('path', { d: partes[k], fill: c.cor, opacity: c.opacidade })));
    }

    for (const r of refs) {
      svg.append(s('line', { x1: esq, x2: esq + lp, y1: py(r.valor), y2: py(r.valor), stroke: 'var(--tinta2)', 'stroke-width': 1.5, 'stroke-dasharray': '6 4' }));
    }
    for (const { xm, linha } of nomes) svg.append(s('line', { x1: xm, x2: xm, y1: 16 + 13 * linha, y2: topo + ap, stroke: 'var(--eixo)' }));
    for (const { nome, xm, fim, linha } of nomes) svg.append(s('text', { x: xm + (fim ? -5 : 5), y: 11 + 13 * linha, 'text-anchor': fim ? 'end' : 'start', stroke: 'var(--quadro)', 'stroke-width': 3, 'paint-order': 'stroke' }, nome));
    for (const c of naFrente) {
      svg.append(s('path', { d: caminho(posicoes, c.v, px, py, { degrau: c.degrau, emenda, quebras }), fill: 'none', stroke: c.cor, 'stroke-width': c.largura || 2, 'stroke-linejoin': 'round', 'stroke-linecap': c.traco ? 'butt' : 'round', 'stroke-dasharray': c.traco ? '6 4' : null }));
    }
    // Rótulos no fim das linhas e das referências. Os da margem direita se afastam se forem se cobrir.
    const pontas = [...rotuladas.map((r) => ({ x: px(posicoes[r.i]), y: py(r.c.v[r.i]), texto: r.texto, forte: r.forte, cor: r.c.cor, ponto: !r.c.traco, classe: 'rotulo', acima: r.c.rotuloAcima })),
      ...refs.map((r) => ({ x: esq + lp, y: py(r.valor), texto: nomeRef(r), cor: 'var(--tinta2)' }))];
    const borda = pontas.filter((p) => p.x > esq + lp - 24), finais = afastar(borda.map((p) => p.y), topo, topo + ap, borda.map((p) => (p.forte ? 34 : 14)));
    for (const p of pontas) {
      const k = borda.indexOf(p), yr = k < 0 ? (p.forte ? Math.max(topo + 10, Math.min(topo + ap - 10, p.y)) : p.y) : finais[k], x0r = k < 0 ? p.x : Math.max(p.x, esq + lp);
      if (k >= 0 && Math.abs(yr - p.y) > 3) svg.append(s('path', { d: `M${p.x + (p.ponto ? 5 : 1)} ${p.y}L${x0r + 11} ${yr}`, stroke: p.cor, 'stroke-width': 1, fill: 'none' }));
      if (p.ponto) svg.append(s('circle', { cx: p.x, cy: p.y, r: 4, fill: p.cor, stroke: 'var(--quadro)', 'stroke-width': 2 }));
      const solto = p.acima && k < 0; // termina no meio do gráfico: o rótulo sobe para não cobrir as outras linhas
      const escrever = (texto, classe, sobe) => svg.append(s('text', { x: solto ? p.x : x0r + (k >= 0 && Math.abs(yr - p.y) > 3 ? 14 : 8), y: (solto ? p.y - 14 : yr + 4) + sobe, 'text-anchor': solto ? 'middle' : null, class: classe, stroke: 'var(--quadro)', 'stroke-width': 3, 'paint-order': 'stroke' }, texto));
      if (p.forte) { escrever(p.forte, 'rotulo-forte', -4); escrever(p.texto, null, 10); } else escrever(p.texto, p.classe, 0);
    }

    // Leitura: cursor vertical nas linhas, faixa atrás das colunas
    const cursor = s('line', { y1: topo, y2: topo + ap, stroke: 'var(--tinta3)', visibility: 'hidden' });
    const pontos = linhas.map((c) => s('circle', { r: 4, fill: c.cor, stroke: 'var(--quadro)', 'stroke-width': 2, visibility: 'hidden' }));
    svg.append(cursor, ...pontos);
    let foco = -1;
    const ler = (i, cx, cy) => {
      foco = i;
      const xi = px(posicoes[i]);
      if (realce) {
        const w = Math.max(3, (banda / (x1 - x0)) * lp);
        realce.setAttribute('x', xi - w / 2); realce.setAttribute('width', w); realce.setAttribute('visibility', 'visible');
      } else { cursor.setAttribute('x1', xi); cursor.setAttribute('x2', xi); cursor.setAttribute('visibility', 'visible'); }
      linhas.forEach((c, k) => {
        const v = c.v[i];
        pontos[k].setAttribute('visibility', v == null ? 'hidden' : 'visible');
        if (v != null) { pontos[k].setAttribute('cx', xi); pontos[k].setAttribute('cy', py(v)); }
      });
      const itens = [...linhas, ...(empilhar ? [...colunas].reverse() : colunas)].filter((c) => c.v[i] != null)
        .map((c) => [`${num(c.v[i], casas)}${op.unidadeNaDica === false ? '' : unidade === '%' || unidade.startsWith('% ') ? '%' : ''}`, c.nome, c.cor, c.tipo === 'coluna' ? 'cheia' : c.traco ? 'traco' : '']);
      const caixaSvg = svg.getBoundingClientRect();
      mostrarDica(formatoX(x[i], i) + (unidade && !unidade.startsWith('%') ? ` · ${unidade}` : ''), [...itens, ...refs.map((r) => [num(r.valor, r.casas ?? casas), r.nome]), ...(op.extra?.(i) || [])], cx ?? caixaSvg.left + xi, cy ?? caixaSvg.top + topo + 20);
    };
    const sair = () => { foco = -1; esconderDica(); cursor.setAttribute('visibility', 'hidden'); realce?.setAttribute('visibility', 'hidden'); pontos.forEach((p) => p.setAttribute('visibility', 'hidden')); };
    const achar = (e) => {
      const r = svg.getBoundingClientRect(), v = x0 + (((e.clientX - r.left) * (larg / r.width) - esq) / lp) * (x1 - x0);
      let a = 0, b = posicoes.length - 1;
      while (b - a > 1) { const m = (a + b) >> 1; if (posicoes[m] < v) a = m; else b = m; }
      return Math.abs(posicoes[a] - v) <= Math.abs(posicoes[b] - v) ? a : b;
    };
    svg.addEventListener('pointermove', (e) => ler(achar(e), e.clientX, e.clientY));
    svg.addEventListener('pointerdown', (e) => ler(achar(e), e.clientX, e.clientY));
    svg.addEventListener('pointerleave', sair);
    svg.addEventListener('blur', sair);
    svg.addEventListener('focus', () => { if (svg.matches(':focus-visible')) ler(posicoes.length - 1); });
    svg.addEventListener('keydown', (e) => {
      const n = posicoes.length, k = { ArrowLeft: -1, ArrowRight: 1, PageUp: -Math.ceil(n / 12), PageDown: Math.ceil(n / 12), Home: -n, End: n }[e.key];
      if (e.key === 'Escape') sair();
      if (!k) return;
      e.preventDefault();
      ler(Math.max(0, Math.min(n - 1, (foco < 0 ? n - 1 : foco) + k)));
    });
    return svg;
  }

  const tipoColX = tipoX === 'tempo' ? 'data' : 'texto';
  const pegar = () => [
    [[op.nomeX || (tipoX === 'tempo' ? 'Data' : tipoX === 'ano' ? 'Dia' : tipoX === 'hora' ? 'Hora' : 'Período'), tipoColX], ...[...series, ...fundo].map((c) => [unidade ? `${c.nome} (${unidade})` : c.nome, 'numero', casas]),
      ...faixas.flatMap((f) => [[`${f.nome}: mínimo`, 'numero', casas], [`${f.nome}: máximo`, 'numero', casas]]), ...refs.map((r) => [r.nome, 'numero', r.casas ?? casas])],
    x.map((v, i) => [tipoX === 'tempo' ? new Date(v).toISOString().slice(0, v % DIA ? 16 : 10).replace('T', ' ') : formatoX(v, i), ...[...series, ...fundo].map((c) => c.v[i] ?? null),
      ...faixas.flatMap((f) => [f.min[i] ?? null, f.max[i] ?? null]), ...refs.map((r) => r.valor)]),
  ];
  const itens = [...series.map((c) => ({ nome: c.nome, cor: c.cor, tipo: c.tipo, traco: c.traco }))];
  if (fundo.length) itens.push({ nome: op.nomeFundo || 'Outros anos', cor: 'var(--fundo-linha)' });
  // A faixa de dentro fica por cima da de fora: na legenda, a cor soma as duas.
  faixas.forEach((f, k) => itens.push({ nome: f.nome, cor: f.cor ? `color-mix(in srgb, ${f.cor} ${Math.round(100 * (1 - 0.8 ** (k + 1)))}%, transparent)` : 'var(--fundo-linha)', tipo: 'coluna' }));
  return moldura({ ...op, itens: op.semLegenda ? [] : itens, desenho: area(desenhar), pegar });
}

/** Vários gráficos pequenos na mesma escala. */
export function pequenos({ titulo, sub, fonte, itens, series, mesmaEscala = true, nota, ref }) {
  let limites;
  if (mesmaEscala) {
    const v = itens.flatMap((i) => i.series.flatMap((c) => c.v)).filter((n) => n != null);
    let a = Infinity, b = -Infinity;
    for (const n of v) { if (n < a) a = n; if (n > b) b = n; }
    limites = [a, b];
  }
  return h('section', { class: 'quadro largo' }, cabecaDePainel(titulo, sub), series ? legenda(series) : null,
    h('div', { class: 'minis' }, itens.map((i) => grafico({ ...i, mini: true, semLegenda: true, limites: i.limites || limites }))), nota ? h('p', { class: 'fino', style: { 'margin-top': '8px' } }, nota) : null, pe(ref, fonte && `Fonte: ${fonte}`));
}

// ---------------------------------------------------------------- dispersão

/** Um ponto por dia ou hora. grupos: [{ nome, cor, pontos: [{ x, y, titulo }] }], o último por cima; reta: { x0, y0, x1, y1, nome }; curvas: [{ nome, x, y, traco }]. */
export function dispersao({ titulo, sub, fonte, nota, ref, grupos, reta, curvas = [], nomePonto = 'Dia', nomeX, nomeY, unidadeX = '', unidadeY = '', casasX = 1, casasY = 0, altura = 300 }) {
  const todos = grupos.flatMap((g) => g.pontos), lim = (k) => [Math.min(...todos.map((p) => p[k])), Math.max(...todos.map((p) => p[k]))];
  const ex = passos(...lim('x'), 6), ey = passos(...lim('y'), 5), x0 = ex.v[0], x1 = ex.v.at(-1), y0 = ey.v[0], y1 = ey.v.at(-1), rotY = formatoEixo(ey.v, ey.passo);
  function desenhar(larg) {
    const esq = Math.ceil(Math.max(...ey.v.map((v) => largura(rotY(v))))) + 10, topo = 8, base = 40, lp = larg - esq - 10, ap = altura - topo - base;
    const px = (v) => esq + ((v - x0) / (x1 - x0)) * lp, py = (v) => topo + (1 - (v - y0) / (y1 - y0)) * ap;
    const svg = s('svg', { viewBox: `0 0 ${larg} ${altura}`, height: altura, role: 'img', tabindex: 0, 'aria-label': `${titulo}. Use as setas para percorrer os dias.` });
    for (const v of ey.v) svg.append(s('line', { x1: esq, x2: esq + lp, y1: py(v), y2: py(v), stroke: 'var(--grade)' }), s('text', { x: esq - 8, y: py(v) + 4, 'text-anchor': 'end', class: 'num' }, rotY(v)));
    for (const v of ex.v) svg.append(s('text', { x: px(v), y: altura - 22, 'text-anchor': 'middle', class: 'num' }, num(v, ex.passo % 1 ? 1 : 0)));
    svg.append(s('text', { x: esq + lp / 2, y: altura - 5, 'text-anchor': 'middle' }, `${nomeX}${unidadeX ? ` (${unidadeX})` : ''}`));
    const lista = [];
    for (const g of grupos) for (const p of g.pontos) { const c = s('circle', { cx: px(p.x), cy: py(p.y), r: 4, fill: g.cor, stroke: 'var(--quadro)', 'stroke-width': 1.5 }); svg.append(c); lista.push({ ...p, g, c }); }
    if (reta) svg.append(s('line', { x1: px(reta.x0), y1: py(reta.y0), x2: px(reta.x1), y2: py(reta.y1), stroke: 'var(--tinta2)', 'stroke-width': 1.5, 'stroke-dasharray': '6 4' }));
    for (const c of curvas) svg.append(s('path', { d: caminho(c.x, c.y, px, py), fill: 'none', stroke: 'var(--tinta)', 'stroke-width': c.traco ? 2 : 2.5, 'stroke-linejoin': 'round', 'stroke-dasharray': c.traco ? '6 4' : null }));
    let foco = -1;
    const ordem = lista.map((_, i) => i).sort((a, b) => lista[a].x - lista[b].x);
    const sair = () => { if (foco >= 0) lista[foco].c.setAttribute('r', 4); foco = -1; esconderDica(); };
    const ler = (i, cx, cy) => {
      if (foco >= 0) lista[foco].c.setAttribute('r', 4);
      foco = i; const p = lista[i], r = svg.getBoundingClientRect(); p.c.setAttribute('r', 6);
      mostrarDica(p.titulo, [[`${num(p.x, casasX)} ${unidadeX}`, nomeX.toLowerCase(), p.g.cor, 'cheia'], [`${num(p.y, casasY)} ${unidadeY}`, nomeY.toLowerCase()]], cx ?? r.left + px(p.x), cy ?? r.top + py(p.y));
    };
    const mover = (e) => {
      const r = svg.getBoundingClientRect(), k = larg / r.width, mx = (e.clientX - r.left) * k, my = (e.clientY - r.top) * k;
      let melhor = -1, d = 24;
      lista.forEach((p, i) => { const q = Math.hypot(px(p.x) - mx, py(p.y) - my); if (q <= d) { d = q; melhor = i; } });
      if (melhor < 0) sair(); else ler(melhor, e.clientX, e.clientY);
    };
    svg.addEventListener('pointermove', mover); svg.addEventListener('pointerdown', mover); svg.addEventListener('pointerleave', sair); svg.addEventListener('blur', sair);
    svg.addEventListener('keydown', (e) => {
      const q = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
      if (e.key === 'Escape') sair();
      if (q) { e.preventDefault(); ler(ordem[Math.max(0, Math.min(ordem.length - 1, ordem.indexOf(foco) + q))]); }
    });
    return svg;
  }
  return moldura({ titulo, sub, fonte, nota, ref, desenho: area(desenhar), itens: [...grupos.map((g) => ({ nome: g.nome, cor: g.cor, tipo: 'coluna' })), ...(reta ? [{ nome: reta.nome, cor: 'var(--tinta2)', traco: true }] : []), ...curvas.map((c) => ({ nome: c.nome, cor: 'var(--tinta)', traco: c.traco }))],
    pegar: () => [[[nomePonto, 'texto'], ['Grupo', 'texto'], [`${nomeX} (${unidadeX})`, 'numero', casasX], [`${nomeY} (${unidadeY})`, 'numero', casasY]], grupos.flatMap((g) => g.pontos.map((p) => [p.titulo, g.nome, p.x, p.y]))] });
}

// ---------------------------------------------------------------- pilha térmica

/** Ordem de mérito: largura é a disponibilidade, altura é o CVU. */
export function pilha({ titulo, sub, itens, fonte, ref, refs = [] }) {
  const usinas = itens.filter((i) => i.disponivel > 0);
  let soma = 0;
  for (const u of usinas) { u.de = soma; soma += u.disponivel; u.ate = soma; }
  const eixo = passos(0, Math.max(...usinas.map((u) => u.cvu), ...refs.map((r) => r.valor)), 5), topoY = eixo.v.at(-1), rotY = formatoEixo(eixo.v, eixo.passo);
  const altura = 300;
  const cor = (u) => (u.geracao > 0.5 ? 'var(--termica)' : 'var(--neutro)');
  function desenhar(larg) {
    const esq = 44, topo = 10, base = 34, lp = larg - esq - 8, ap = altura - topo - base;
    const px = (v) => esq + (v / soma) * lp, py = (v) => topo + (1 - v / topoY) * ap;
    const svg = s('svg', { viewBox: `0 0 ${larg} ${altura}`, height: altura, tabindex: 0, role: 'img', 'aria-label': `${titulo}. Use as setas para percorrer as usinas.` });
    for (const v of eixo.v) svg.append(s('line', { x1: esq, x2: esq + lp, y1: py(v), y2: py(v), stroke: v ? 'var(--grade)' : 'var(--eixo)' }), s('text', { x: esq - 8, y: py(v) + 4, 'text-anchor': 'end', class: 'num' }, rotY(v)));
    const ex = passos(0, soma, larg > 500 ? 6 : 3);
    for (const v of ex.v) if (v <= soma) svg.append(s('text', { x: px(v), y: altura - 18, 'text-anchor': 'middle', class: 'num' }, num(v / 1000, ex.passo % 1000 ? 1 : 0)));
    svg.append(s('text', { x: esq + lp / 2, y: altura - 3, 'text-anchor': 'middle' }, 'Disponibilidade acumulada (GW)'));
    const barras = usinas.map((u) => {
      const w = px(u.ate) - px(u.de), y = Math.min(py(u.cvu), py(0) - 2); // CVU zero continua visível
      const b = s('rect', { x: px(u.de), y, width: Math.max(0.8, w - (w > 5 ? 2 : w > 2 ? 1 : 0)), height: py(0) - y, fill: cor(u) });
      svg.append(b);
      return b;
    });
    for (const r of refs) svg.append(s('line', { x1: esq, x2: esq + lp, y1: py(r.valor), y2: py(r.valor), stroke: 'var(--tinta2)', 'stroke-width': 1.5, 'stroke-dasharray': '6 4' }),
      s('text', { x: esq + 6, y: py(r.valor) + 14, stroke: 'var(--quadro)', 'stroke-width': 3, 'paint-order': 'stroke' }, `${r.nome} ${num(r.valor, 2)}`));
    let foco = -1;
    const sair = () => { barras.forEach((b) => b.removeAttribute('opacity')); foco = -1; esconderDica(); };
    const ler = (i, cx, cy) => {
      foco = i;
      barras.forEach((b, k) => b.setAttribute('opacity', k === i ? 1 : 0.45));
      const u = usinas[i], r = svg.getBoundingClientRect();
      mostrarDica(`${u.nome} · ${u.sub}`, [[num(u.cvu, 2), 'CVU, R$/MWh', cor(u), 'cheia'], [num(u.disponivel), 'MW disponíveis'], [num(u.geracao), 'MWmed gerados'], [num(u.ate / 1000, 1), 'GW acumulados até ela']], cx ?? r.left + px(u.de), cy ?? r.top + 60);
    };
    const achar = (e) => { const r = svg.getBoundingClientRect(), v = (((e.clientX - r.left) * (larg / r.width) - esq) / lp) * soma; const i = usinas.findIndex((u) => v < u.ate); return v < 0 ? 0 : i < 0 ? usinas.length - 1 : i; };
    for (const ev of ['pointermove', 'pointerdown']) svg.addEventListener(ev, (e) => ler(achar(e), e.clientX, e.clientY));
    svg.addEventListener('pointerleave', sair); svg.addEventListener('blur', sair);
    svg.addEventListener('keydown', (e) => {
      const k = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
      if (e.key === 'Escape') sair();
      if (k) { e.preventDefault(); ler(Math.max(0, Math.min(usinas.length - 1, foco + k))); }
    });
    return svg;
  }
  return moldura({ titulo, sub, fonte, ref, desenho: area(desenhar), itens: [{ nome: 'Gerou no dia', cor: 'var(--termica)', tipo: 'coluna' }, { nome: 'Disponível, sem gerar', cor: 'var(--neutro)', tipo: 'coluna' }],
    pegar: () => [[['Usina', 'texto'], ['Subsistema', 'texto'], ['CVU (R$/MWh)', 'numero', 2], ['Disponível (MW)', 'numero'], ['Geração (MWmed)', 'numero']], usinas.map((u) => [u.nome, u.sub, u.cvu, u.disponivel, u.geracao])] });
}

// ---------------------------------------------------------------- matriz (mapa de calor)

/**
 * celula(i, j) devolve { cor, valor, dica: [[valor, nome]], texto } ou null. `divisa`: coluna a partir da qual é previsão. `curtas`: títulos para tela estreita.
 * `grupos`: [{ nome, sub, n }], título e linha para cada n colunas seguidas; `completas`: nome de cada coluna na tabela, quando o título se repete.
 * `recolhe`: quantas colunas do começo, todas do primeiro grupo, podem sumir na tela em que os números não caberiam. `pegar`: o que vai para a tabela, quando é mais do que está desenhado.
 */
export function matriz({ titulo, sub, fonte, ref, linhas, colunas, curtas = colunas.map((c) => c[0]), celula, classes, tipo = 'numero', casas = 0, nota, nomeLinhas = 'Ano', tituloCelula = (i, j) => `${colunas[j]}/${linhas[i]}`, destaque, divisa, grupos, completas = colunas, alt = linhas.length > 16 ? 15 : 20, folga = 6, antes, recolhe = 0, pegar }) {
  const topo = grupos ? (grupos.some((g) => g.sub) ? 52 : 38) : divisa ? 36 : 20;
  function desenhar(larg) {
    const esq = Math.ceil(Math.max(...linhas.map((l) => largura(String(l))))) + 10, pula = Math.max(0, Math.min(recolhe, colunas.length - Math.floor((larg - esq) / 42))), vistas = colunas.slice(pula), lc = (larg - esq) / vistas.length, altura = topo + linhas.length * alt;
    const svg = s('svg', { viewBox: `0 0 ${larg} ${altura}`, height: altura, tabindex: 0, role: 'img', 'aria-label': `${titulo}. Use as setas para percorrer as células.` });
    const nomes = lc < 34 ? curtas.slice(pula) : vistas, cada = Math.ceil((Math.max(...nomes.map((c) => largura(c))) + 3) / lc); // nome que não cabe aparece de tantas em tantas colunas
    nomes.forEach((c, j) => { if (j % cada === 0) svg.append(s('text', { x: esq + lc * (j + 0.5), y: topo - 8, 'text-anchor': 'middle' }, c)); });
    linhas.forEach((l, i) => svg.append(s('text', { x: esq - 8, y: topo + alt * (i + 0.5) + 4, 'text-anchor': 'end', class: 'num' }, l)));
    const marca = s('rect', { fill: 'none', stroke: 'var(--tinta)', 'stroke-width': 2, rx: 2, visibility: 'hidden' });
    linhas.forEach((_, i) => vistas.forEach((__, j) => {
      const c = celula(i, j + pula);
      if (!c) return;
      svg.append(s('rect', { x: esq + lc * j + 1, y: topo + alt * i + 1, width: Math.max(1, lc - 2), height: alt - 2, rx: 2, fill: c.cor }));
      if (c.texto && lc > largura(c.texto) + folga) svg.append(s('text', { x: esq + lc * (j + 0.5), y: topo + alt * (i + 0.5) + 4, 'text-anchor': 'middle', style: { fill: c.tinta || 'var(--tinta)' } }, c.texto));
    }));
    let ini = 0;
    for (const g of grupos || []) {
      const n = ini ? g.n : g.n - pula, x = esq + lc * ini, vao = lc * n, titulos = largura(g.nome) <= vao - 4 ? [g.nome, g.sub] : g.nome.split(/ (?=\d+\/\d+$)/); // “28/12 a 01/01” que não cabe quebra antes da segunda data
      if (ini) svg.append(s('line', { x1: x, x2: x, y1: 4, y2: altura, stroke: 'var(--tinta2)', 'stroke-width': 1.5 }));
      titulos.forEach((t, k) => { if (t && largura(t) <= vao) svg.append(s('text', { x: x + vao / 2, y: 13 + 14 * k, 'text-anchor': 'middle' }, t)); });
      ini += n;
    }
    if (divisa) {
      const xd = esq + lc * divisa, xp = Math.min(xd + 6, larg - largura('previsto') - 2); // com poucas colunas previstas, o título recua e a linha começa abaixo dele
      svg.append(s('line', { x1: xd, x2: xd, y1: xp > xd ? 2 : 16, y2: altura, stroke: 'var(--tinta2)', 'stroke-width': 1.5 }), s('text', { x: Math.min(xd, xp) - 6, y: 12, 'text-anchor': 'end' }, 'observado'), s('text', { x: xp, y: 12 }, 'previsto'));
    }
    if (destaque != null) svg.append(s('rect', { x: esq + lc * destaque, y: topo, width: lc, height: linhas.length * alt - 1, rx: 3, fill: 'none', stroke: 'var(--tinta2)', 'stroke-width': 1.5 }));
    svg.append(marca);
    let foco = null;
    const sair = () => { foco = null; marca.setAttribute('visibility', 'hidden'); esconderDica(); };
    const ler = (i, j, cx, cy) => {
      foco = [i, j];
      const c = celula(i, j + pula), r = svg.getBoundingClientRect();
      if (!c) { marca.setAttribute('visibility', 'hidden'); esconderDica(); return; }
      for (const [k, v] of Object.entries({ x: esq + lc * j, y: topo + alt * i, width: lc, height: alt, visibility: 'visible' })) marca.setAttribute(k, v);
      mostrarDica(tituloCelula(i, j + pula), c.dica, cx ?? r.left + esq + lc * j, cy ?? r.top + topo + alt * i);
    };
    const mover = (e) => {
      const r = svg.getBoundingClientRect(), k = larg / r.width;
      const j = Math.floor(((e.clientX - r.left) * k - esq) / lc), i = Math.floor(((e.clientY - r.top) * k - topo) / alt);
      if (i >= 0 && i < linhas.length && j >= 0 && j < vistas.length) ler(i, j, e.clientX, e.clientY); else sair();
    };
    svg.addEventListener('pointermove', mover); svg.addEventListener('pointerdown', mover);
    svg.addEventListener('pointerleave', sair); svg.addEventListener('blur', sair);
    svg.addEventListener('keydown', (e) => {
      const p = { ArrowLeft: [0, -1], ArrowRight: [0, 1], ArrowUp: [-1, 0], ArrowDown: [1, 0] }[e.key];
      if (e.key === 'Escape') sair();
      if (!p) return;
      e.preventDefault();
      const [i, j] = foco || [linhas.length - 1, -1];
      ler(Math.max(0, Math.min(linhas.length - 1, i + p[0])), Math.max(0, Math.min(vistas.length - 1, j + p[1])));
    });
    return svg;
  }
  return moldura({ titulo, sub, fonte, nota, ref, antes, itens: classes.map((c) => ({ ...c, tipo: 'coluna' })), desenho: area(desenhar), recentePrimeiro: nomeLinhas === 'Ano',
    pegar: pegar || (() => [[[nomeLinhas, 'texto'], ...completas.map((c) => [c, tipo, casas])], linhas.map((l, i) => [String(l), ...colunas.map((_, j) => celula(i, j)?.valor ?? null)])]) });
}

// ---------------------------------------------------------------- preparo de séries

/** Separa uma série diária por ano, alinhada pelo dia do ano. */
export function porAno(datas, valores) {
  const anos = new Map();
  datas.forEach((d, i) => {
    const a = +d.slice(0, 4);
    if (!anos.has(a)) anos.set(a, new Array(366).fill(null));
    anos.get(a)[diaDoAno(d)] = valores[i];
  });
  return anos;
}
/** Agrupa por mês (AAAA-MM). `como`: media, soma, ultimo ou função(indices). */
export function porMes(datas, valores, como = 'media') {
  const grupos = new Map();
  datas.forEach((d, i) => { const k = d.slice(0, 7); if (!grupos.has(k)) grupos.set(k, []); grupos.get(k).push(i); });
  return new Map([...grupos].map(([k, idx]) => {
    if (typeof como === 'function') return [k, como(idx)];
    const v = idx.map((i) => valores[i]).filter((n) => n != null);
    if (!v.length) return [k, null];
    return [k, como === 'ultimo' ? v.at(-1) : v.reduce((a, b) => a + b, 0) / (como === 'soma' ? 1 : v.length)];
  }));
}
export const razaoMLT = (campos) => (idx) => {
  let e = 0, m = 0;
  for (const i of idx) if (campos.mwmed[i] != null && campos.mlt[i] != null) { e += campos.mwmed[i]; m += campos.mlt[i]; }
  return m ? (100 * e) / m : null;
};
export { ms, hora, mes, estatico };

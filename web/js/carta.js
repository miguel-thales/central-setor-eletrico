// Cartas do tempo: um campo pintado por classes, as linhas de corrente, as isolinhas e, por cima, os sistemas que a central achou.
// O campo vai como imagem dentro do SVG; o resto é traço e texto, e por isso a carta sai inteira na imagem exportada.
import { s, num } from './nucleo.js';
import { largura, mostrarDica, esconderDica } from './graficos.js';
import { dentro, posicao } from './mapas.js';

export const JANELA = { sul: -56, norte: 12, oeste: -98, leste: -20 };
const RAD = Math.PI / 180, LETRA = '600 11px system-ui, "Segoe UI", sans-serif', NUMERO = '10px system-ui, "Segoe UI", sans-serif';
const LARG = JANELA.leste - JANELA.oeste, ALT = JANELA.norte - JANELA.sul;

// ---------------------------------------------------------------- os campos

const LETRAS = Array.from({ length: 95 }, (_, i) => String.fromCharCode(32 + i)).filter((x) => x !== '"' && x !== '\\'), MEIO = LETRAS.length >> 1;
const POSICAO = new Int16Array(128);
LETRAS.forEach((x, i) => { POSICAO[x.charCodeAt(0)] = i; });

/** Um campo na grade da janela, com leitura entre as células. */
function campo(v, grade) {
  const [lat0, passo, nl, lon0, , nc] = grade;
  const em = (lat, lon) => {
    const y = Math.max(0, Math.min(nl - 1.001, (lat - lat0) / passo)), x = Math.max(0, Math.min(nc - 1.001, (lon - lon0) / passo)), i = Math.floor(y), j = Math.floor(x), a = y - i, b = x - j, p = i * nc + j;
    return (1 - a) * ((1 - b) * v[p] + b * v[p + 1]) + a * ((1 - b) * v[p + nc] + b * v[p + nc + 1]);
  };
  return { v, nl, nc, grade, em, perto: (lat, lon) => v[Math.max(0, Math.min(nl - 1, Math.round((lat - lat0) / passo))) * nc + Math.max(0, Math.min(nc - 1, Math.round((lon - lon0) / passo)))] };
}
/** Abre o quadro `k` de um campo que veio com uma letra por célula: a diferença para a da esquerda e, na primeira coluna, para a de baixo. `f` muda cada valor. */
export function quadroDe(t, grade, k, f = (x) => x) {
  const n = grade[2] * grade[5], nc = grade[5], v = new Float32Array(n);
  let beira = t.base[k], x = 0;
  for (let p = 0, q = k * n; p < n; p++, q++) {
    const d = POSICAO[t.letras.charCodeAt(q)] - MEIO;
    x = p % nc ? x + d : (beira += d);
    v[p] = f(x * t.q);
  }
  return campo(v, grade);
}
/** Tira de um campo liso os degraus do arredondamento, que aparecem nas isolinhas onde ele quase não muda: média 1-2-1 nas duas direções, duas vezes. */
export function alisar(c) {
  const { nl, nc } = c;
  let v = c.v;
  for (const [passo, n, m, outro] of [[1, nc, nl, nc], [nc, nl, nc, 1], [1, nc, nl, nc], [nc, nl, nc, 1]]) {
    const w = new Float32Array(v.length);
    for (let j = 0; j < m; j++) for (let i = 0, p = j * outro; i < n; i++, p += passo) w[p] = (v[i ? p - passo : p] + 2 * v[p] + v[i < n - 1 ? p + passo : p]) / 4;
    v = w;
  }
  return campo(v, c.grade);
}
/** O mesmo para classes, em que cada letra é a própria classe. */
export function classesDe(letras, grade, k) {
  const n = grade[2] * grade[5], v = new Uint8Array(n);
  for (let p = 0; p < n; p++) v[p] = POSICAO[letras.charCodeAt(k * n + p)];
  return campo(v, grade);
}
export const calculado = (base, grade, f) => campo(Float32Array.from(base, (_, i) => f(i)), grade);

/** Pesos da convolução cúbica: a beira das classes sai lisa, e o campo passa pelos valores das células. */
function pesos(n, m, inverso) {
  const w = new Float32Array(4 * m), onde = new Int32Array(4 * m);
  for (let p = 0; p < m; p++) {
    const x = ((inverso ? m - p - 0.5 : p + 0.5) / m) * (n - 1), i = Math.floor(x), t = x - i;
    [-0.5 * t ** 3 + t * t - 0.5 * t, 1.5 * t ** 3 - 2.5 * t * t + 1, -1.5 * t ** 3 + 2 * t * t + 0.5 * t, 0.5 * t ** 3 - 0.5 * t * t].forEach((q, k) => { w[4 * p + k] = q; onde[4 * p + k] = Math.max(0, Math.min(n - 1, i + k - 1)); });
  }
  return { w, onde };
}
function ampliar({ v, nl, nc }, L, A) {
  const x = pesos(nc, L), y = pesos(nl, A, true), meio = new Float32Array(nl * L), saida = new Float32Array(L * A);
  for (let i = 0; i < nl; i++) for (let p = 0; p < L; p++) { const q = 4 * p, o = i * nc; meio[i * L + p] = x.w[q] * v[o + x.onde[q]] + x.w[q + 1] * v[o + x.onde[q + 1]] + x.w[q + 2] * v[o + x.onde[q + 2]] + x.w[q + 3] * v[o + x.onde[q + 3]]; }
  for (let p = 0; p < A; p++) {
    const q = 4 * p, [a, b, c, d] = [0, 1, 2, 3].map((k) => y.onde[q + k] * L), [wa, wb, wc, wd] = [0, 1, 2, 3].map((k) => y.w[q + k]);
    for (let j = 0; j < L; j++) saida[p * L + j] = wa * meio[a + j] + wb * meio[b + j] + wc * meio[c + j] + wd * meio[d + j];
  }
  return saida;
}

// ---------------------------------------------------------------- cores

const hex = (c) => [1, 3, 5].map((i) => parseInt(c.slice(i, i + 2), 16));
/** Uma cor da folha de estilo, em [r, g, b]. Aceita também o código direto. */
export const tom = (c) => hex(c.startsWith('#') ? c : getComputedStyle(document.documentElement).getPropertyValue(c).trim());
export const misturar = (cor, parte) => cor.map((x) => Math.round(255 + (x - 255) * parte));
export const escurecer = (cor, parte) => { const t = tom('--tinta'); return cor.map((x, i) => Math.round(x + (t[i] - x) * parte)); };
export const rgb = (c) => `rgb(${c.join(',')})`;
const luz = (c) => { const [r, g, b] = c.map((x) => { const v = x / 255; return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; }); return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
/** A tinta que se lê melhor em cima da cor. */
export const tintaSobre = (c) => (1.05 / (luz(c) + 0.05) > (luz(c) + 0.05) / 0.064 ? 'var(--tinta-inv)' : 'var(--tinta)');

const tela = document.createElement('canvas');
/** A imagem de um campo. `cor(p)` devolve a posição na paleta do ponto p, ou -1 para deixar vazio. */
function pintar(L, A, paleta, cor) {
  tela.width = L; tela.height = A;
  const c = tela.getContext('2d'), im = c.createImageData(L, A), d = new Uint32Array(im.data.buffer), tons = paleta.map(([r, g, b]) => ((255 << 24) | (b << 16) | (g << 8) | r) >>> 0);
  for (let p = 0; p < d.length; p++) { const k = cor(p); if (k >= 0) d[p] = tons[k]; }
  c.putImageData(im, 0, 0);
  return tela.toDataURL('image/png');
}

/** A classe de um valor, pelos limites em ordem. */
export const faixaDe = (limites) => (v) => { let k = 0; while (k < limites.length && v >= limites[k]) k++; return k; };
/** Cada ponto com a cor da classe do campo. Com `vazia`, a primeira classe fica sem cor. */
export const porFaixa = (limites, vazia) => { const f = faixaDe(limites); return ([v]) => (vazia ? (p) => f(v[p]) - 1 : (p) => f(v[p])); };
/** Cada ponto com a cor de quem pesa mais nas quatro células em volta dele e o tom da classe do campo, com um fio vazio entre um dono e outro. A primeira classe fica sem cor. */
export const porDono = (donos, limites) => ([campo], L, A) => {
  const { v, nl, nc } = donos, f = faixaDe(limites), n = limites.length, dono = new Uint8Array(L * A);
  for (let p = 0; p < A; p++) {
    const y = (1 - (p + 0.5) / A) * (nl - 1), i = Math.min(nl - 2, Math.floor(y)), a = y - i;
    for (let q = 0; q < L; q++) {
      const x = ((q + 0.5) / L) * (nc - 1), j = Math.min(nc - 2, Math.floor(x)), b = x - j, o = i * nc + j, c0 = v[o], c1 = v[o + 1], c2 = v[o + nc], c3 = v[o + nc + 1];
      let quem = c0;
      if (c0 !== c1 || c0 !== c2 || c0 !== c3) {
        const w0 = (1 - a) * (1 - b), w1 = (1 - a) * b, w2 = a * (1 - b), w3 = a * b;
        let maior = w0 + (c1 === c0 ? w1 : 0) + (c2 === c0 ? w2 : 0) + (c3 === c0 ? w3 : 0);
        const s1 = w1 + (c2 === c1 ? w2 : 0) + (c3 === c1 ? w3 : 0), s2 = w2 + (c3 === c2 ? w3 : 0);
        if (c1 !== c0 && s1 > maior) { maior = s1; quem = c1; }
        if (c2 !== c0 && c2 !== c1 && s2 > maior) { maior = s2; quem = c2; }
        if (w3 > maior) quem = c3;
      }
      dono[p * L + q] = quem;
    }
  }
  return (p) => { const k = f(campo[p]); return !k || (p % L < L - 2 && dono[p] !== dono[p + 2]) || (p < L * (A - 2) && dono[p] !== dono[p + 2 * L]) ? -1 : dono[p] * n + k - 1; };
};

// ---------------------------------------------------------------- linhas de corrente

/** Linhas de corrente com espaço parecido entre elas, pelo método de Jobard e Lefer (1997): cada linha nova nasce ao lado de outra e para quando chega perto demais. */
function correntes(u, v, larg, alto, k, vao, minimo, chao) {
  const passo = 3, nx = Math.ceil(larg / vao), ny = Math.ceil(alto / vao), cheios = Array.from({ length: nx * ny }, () => []), linhas = [], fila = [];
  const rumo = (x, y) => {
    const lat = JANELA.norte - y / k, lon = JANELA.oeste + x / k, a = u.em(lat, lon), b = v.em(lat, lon);
    if (Math.hypot(a, b) < minimo || (chao && chao.em(lat, lon) < 850)) return null;
    const dx = a / Math.cos(lat * RAD), n = Math.hypot(dx, b);
    return [dx / n, -b / n];
  };
  const fora = (x, y) => x < 0 || y < 0 || x >= larg || y >= alto;
  const livre = (x, y, d) => {
    const ci = Math.floor(x / vao), cj = Math.floor(y / vao);
    for (let j = Math.max(0, cj - 1); j <= Math.min(ny - 1, cj + 1); j++) for (let i = Math.max(0, ci - 1); i <= Math.min(nx - 1, ci + 1); i++) for (const [a, b] of cheios[j * nx + i]) if ((a - x) ** 2 + (b - y) ** 2 < d * d) return false;
    return true;
  };
  const metade = (x0, y0, sentido) => {
    const p = [];
    let x = x0, y = y0;
    for (let n = 0; n < 320; n++) {
      const r = rumo(x, y), m = r && rumo(x + (sentido * r[0] * passo) / 2, y + (sentido * r[1] * passo) / 2);
      if (!m) break;
      x += sentido * m[0] * passo; y += sentido * m[1] * passo;
      if (fora(x, y) || !livre(x, y, vao * 0.55)) break;
      let volta = false; // em volta de um vórtice ela encontraria a si mesma
      for (let q = 0; q < p.length - 10 && !volta; q += 2) volta = (p[q][0] - x) ** 2 + (p[q][1] - y) ** 2 < (vao * 0.5) ** 2;
      if (volta) break;
      p.push([x, y]);
    }
    return p;
  };
  const nascer = (x, y) => {
    if (fora(x, y) || !livre(x, y, vao)) return;
    const l = [...metade(x, y, -1).reverse(), [x, y], ...metade(x, y, 1)];
    if (l.length < 9) return;
    linhas.push(l);
    for (const [a, b] of l) cheios[Math.min(ny - 1, Math.floor(b / vao)) * nx + Math.min(nx - 1, Math.floor(a / vao))].push([a, b]);
    for (let q = 2; q < l.length - 2; q += 3) { const dx = l[q + 1][0] - l[q - 1][0], dy = l[q + 1][1] - l[q - 1][1], n = Math.hypot(dx, dy) || 1; for (const lado of [1.02, -1.02]) fila.push([l[q][0] - (lado * vao * dy) / n, l[q][1] + (lado * vao * dx) / n]); }
  };
  for (let y = vao / 2; y < alto; y += vao) for (let x = vao / 2; x < larg; x += vao) { nascer(x, y); while (fila.length) nascer(...fila.shift()); }
  return linhas;
}

// ---------------------------------------------------------------- isolinhas

/** As linhas de mesmo valor, a cada `passo`, como [valor, pontos na tela]. */
function isolinhas(c, passo, larg, alto) {
  const nc = c.nc * 2 - 1, nl = c.nl * 2 - 1, v = ampliar(c, nc, nl), px = (j) => ((j + 0.5) / nc) * larg, py = (i) => ((i + 0.5) / nl) * alto, saida = [], niveis = new Map();
  const corte = (a, b, nivel) => (nivel - a) / (b - a);
  for (let i = 0; i < nl - 1; i++) for (let j = 0; j < nc - 1; j++) {
    const p = i * nc + j, [a, b, e, d] = [v[p], v[p + 1], v[p + nc + 1], v[p + nc]], menor = Math.min(a, b, e, d), maior = Math.max(a, b, e, d);
    for (let n = Math.ceil(menor / passo); n * passo < maior; n++) {
      const nivel = n * passo + 1e-7, lados = []; // cima, direita, baixo, esquerda
      if (a < nivel !== b < nivel) lados.push([2 * p, px(j + corte(a, b, nivel)), py(i)]);
      if (b < nivel !== e < nivel) lados.push([2 * (p + 1) + 1, px(j + 1), py(i + corte(b, e, nivel))]);
      if (d < nivel !== e < nivel) lados.push([2 * (p + nc), px(j + corte(d, e, nivel)), py(i + 1)]);
      if (a < nivel !== d < nivel) lados.push([2 * p + 1, px(j), py(i + corte(a, d, nivel))]);
      if (!niveis.has(n)) niveis.set(n, new Map());
      const nos = niveis.get(n), ligar = (x, y) => { for (const [q, o] of [[x, y], [y, x]]) { if (!nos.has(q[0])) nos.set(q[0], { x: q[1], y: q[2], com: [] }); nos.get(q[0]).com.push(o[0]); } };
      if (lados.length === 2) ligar(...lados);
      else if (lados.length === 4) { const junto = ((a + b + e + d) / 4 < nivel) === (a < nivel); ligar(lados[0], lados[junto ? 1 : 3]); ligar(lados[2], lados[junto ? 3 : 1]); }
    }
  }
  for (const [n, nos] of niveis) {
    const seguir = (id) => {
      const linha = [];
      for (let no = nos.get(id), de = null; no; ) {
        linha.push([no.x, no.y]);
        const prox = no.com.find((q) => q !== de && nos.get(q)?.com.includes(id)) ?? null;
        for (const q of no.com) { const o = nos.get(q); if (o) o.com = o.com.filter((z) => z !== id); }
        no.com = []; de = id; id = prox; no = id == null ? null : nos.get(id);
      }
      return linha;
    };
    for (const so of [1, 0]) for (const [id, no] of nos) if (no.com.length && (!so || no.com.length === 1)) { const l = seguir(id), fechada = !so && l.length > 3; if (fechada) l.push(l[0]); if (l.length > 3) saida.push([n * passo, l]); }
  }
  return saida;
}

// ---------------------------------------------------------------- traços

const f1 = (v) => (Math.round(v * 10) / 10).toString();
const reta = (p) => p.map(([x, y], i) => `${i ? 'L' : 'M'}${f1(x)} ${f1(y)}`).join('');
/** Os pedaços de uma linha em que todo ponto serve. */
const trechosDe = (l, serve) => l.reduce((t, p) => { if (!serve(p)) t.push([]); else t.at(-1).push(p); return t; }, [[]]).filter((t) => t.length > 1);
/** Curva que passa por todos os pontos. */
const curva = (p) => p.map(([x, y], i) => {
  if (!i) return `M${f1(x)} ${f1(y)}`;
  const a = p[i - 2] || p[i - 1], b = p[i - 1], d = p[i + 1] || p[i];
  return `C${f1(b[0] + (x - a[0]) / 6)} ${f1(b[1] + (y - a[1]) / 6)} ${f1(x - (d[0] - b[0]) / 6)} ${f1(y - (d[1] - b[1]) / 6)} ${f1(x)} ${f1(y)}`;
}).join('');
/** Os pontos de uma linha a cada `passo`, com a direção em cada um. */
function aCada(p, passo, inicio = passo / 2) {
  const saida = [];
  let andou = 0, alvo = inicio;
  for (let i = 1; i < p.length; i++) {
    const [x0, y0] = p[i - 1], dx = p[i][0] - x0, dy = p[i][1] - y0, l = Math.hypot(dx, dy);
    while (l && alvo <= andou + l) { const t = (alvo - andou) / l; saida.push([x0 + t * dx, y0 + t * dy, dx / l, dy / l]); alvo += passo; }
    andou += l;
  }
  return saida;
}
const comprimento = (p) => p.reduce((t, [x, y], i) => t + (i ? Math.hypot(x - p[i - 1][0], y - p[i - 1][1]) : 0), 0);
/** O contorno da faixa de `w` pontos para cada lado de uma linha. */
function faixa(p, w) {
  const lado = (k) => p.map(([x, y], i) => { const a = p[Math.max(0, i - 1)], b = p[Math.min(p.length - 1, i + 1)], dx = b[0] - a[0], dy = b[1] - a[1], n = Math.hypot(dx, dy) || 1; return [x - (k * w * dy) / n, y + (k * w * dx) / n]; });
  const a = lado(-1), b = lado(1).reverse(), arco = `A${f1(w)} ${f1(w)} 0 0 1 `;
  return `${reta(a)}${arco}${f1(b[0][0])} ${f1(b[0][1])}${reta(b).replace('M', 'L')}${arco}${f1(a[0][0])} ${f1(a[0][1])}Z`;
}
const seta = (x, y, dx, dy, c, l = 0.5) => `M${f1(x + dx * c * 0.6)} ${f1(y + dy * c * 0.6)}L${f1(x - dx * c * 0.4 - dy * c * l)} ${f1(y - dy * c * 0.4 + dx * c * l)}L${f1(x - dx * c * 0.4 + dy * c * l)} ${f1(y - dy * c * 0.4 - dx * c * l)}Z`;

/** Frente: triângulos para o lado quente, o da esquerda de quem anda com a linha; na estacionária, um semicírculo para o lado frio a cada dois. */
function frente(p, tipo, tam = 1) {
  const cor = 'var(--sis-frente)', g = s('g', {}, s('path', { d: curva(p), fill: 'none', stroke: '#fff', 'stroke-width': 5 * tam, 'stroke-linecap': 'round', opacity: 0.8 }), s('path', { d: curva(p), fill: 'none', stroke: cor, 'stroke-width': 2.4 * tam, 'stroke-linecap': 'round' }));
  const c = 4.6 * tam, t = 8 * tam;
  let azul = '', quente = '';
  aCada(p, 17 * tam).forEach(([x, y, dx, dy], i) => {
    if (tipo === 'parada' && i % 2) quente += `M${f1(x - dx * c)} ${f1(y - dy * c)}A${f1(c)} ${f1(c)} 0 0 0 ${f1(x + dx * c)} ${f1(y + dy * c)}Z`;
    else azul += `M${f1(x - dx * c)} ${f1(y - dy * c)}L${f1(x + dy * t)} ${f1(y - dx * t)}L${f1(x + dx * c)} ${f1(y + dy * c)}Z`;
  });
  g.append(s('path', { d: azul, fill: cor, stroke: '#fff', 'stroke-width': 0.7 }));
  if (quente) g.append(s('path', { d: quente, fill: 'var(--critico)', stroke: '#fff', 'stroke-width': 0.7 }));
  return g;
}
/** Vórtice em altitude: a letra do centro e a volta no sentido em que o ar gira. Aqui no Sul, a alta gira no sentido anti-horário, e a baixa, no horário. */
function vortice(x, y, letra, cor, r = 10) {
  const anti = letra === 'A', [a, b] = [40, 320].map((g) => (anti ? g : 180 - g) * RAD), em = (q) => [x + r * Math.cos(q), y - r * Math.sin(q)], [x1, y1] = em(a), [x2, y2] = em(b), t = anti ? 1 : -1;
  const arco = `M${f1(x1)} ${f1(y1)}A${r} ${r} 0 1 ${anti ? 0 : 1} ${f1(x2)} ${f1(y2)}`, ponta = seta(x2, y2, -t * Math.sin(b), -t * Math.cos(b), r * 0.85, 0.55);
  return s('g', { class: 'vortice-da-carta' }, s('circle', { cx: x, cy: y, r: r + 2, fill: '#fff', opacity: 0.82 }), s('path', { d: arco, fill: 'none', stroke: cor, 'stroke-width': 2.2 }), s('path', { d: ponta, fill: cor }),
    s('text', { x, y: y + 4.2, 'text-anchor': 'middle', style: { fill: cor, 'font-size': '12px', 'font-weight': 700 } }, letra));
}
const jato = (p, tam = 1) => { const [x, y, dx, dy] = aCada(p, 1e9, Math.max(1, comprimento(p) - 1))[0] || [...p.at(-1), 1, 0]; return s('g', {}, s('path', { d: curva(p), fill: 'none', stroke: '#fff', 'stroke-width': 9 * tam, 'stroke-linecap': 'round', opacity: 0.75 }), s('path', { d: curva(p), fill: 'none', stroke: 'var(--sis-jato)', 'stroke-width': 5.5 * tam, 'stroke-linecap': 'round' }), s('path', { d: seta(x, y, dx, dy, 17 * tam, 0.5), fill: 'var(--sis-jato)', stroke: '#fff', 'stroke-width': 1 })); };
const corrente = (p, tam = 1) => { const [x, y, dx, dy] = aCada(p, 1e9, Math.max(1, comprimento(p) - 1))[0] || [...p.at(-1), 0, 1]; return s('g', {}, s('path', { d: `${curva(p)}`, fill: 'none', stroke: '#fff', 'stroke-width': 7.5 * tam, opacity: 0.8 }), s('path', { d: curva(p), fill: 'none', stroke: 'var(--sis-jbn)', 'stroke-width': 4.5 * tam }), s('path', { d: seta(x, y, dx, dy, 15 * tam, 0.55), fill: 'var(--sis-jbn)', stroke: '#fff', 'stroke-width': 1 })); };
const cavado = (p) => s('g', {}, s('path', { d: curva(p), fill: 'none', stroke: '#fff', 'stroke-width': 4.6, opacity: 0.8 }), s('path', { d: curva(p), fill: 'none', stroke: 'var(--sis-cavado)', 'stroke-width': 2.4, 'stroke-dasharray': '8 5' }));
/** A dorsal parada: o contorno dela, em linha cheia e grossa, para não se confundir com as isolinhas. */
const bloqueio = (d) => s('g', {}, s('path', { d, fill: 'none', stroke: '#fff', 'stroke-width': 5.5, 'stroke-linejoin': 'round', opacity: 0.8 }), s('path', { d, fill: 'none', stroke: 'var(--sis-bloqueio)', 'stroke-width': 2.8, 'stroke-linejoin': 'round' }));
const corredor = (d, cheio = 0.2) => s('path', { d, fill: 'var(--sis-corredor)', 'fill-opacity': cheio, stroke: 'var(--sis-corredor-fio)', 'stroke-width': 1.8, 'stroke-dasharray': '6 4' });

/** Os símbolos das cartas em tamanho de legenda. */
export const SIMBOLOS = {
  frente: [() => frente([[2, 11], [32, 11]], 'fria', 0.85), 'Frente fria'], parada: [() => frente([[2, 8], [32, 8]], 'parada', 0.85), 'Frente estacionária'],
  jato: [() => jato([[3, 8], [26, 8]], 0.8), 'Jato em altitude'], jbn: [() => corrente([[3, 8], [24, 8]], 0.8), 'Jato de baixos níveis'], cavado: [() => cavado([[1, 8], [33, 8]]), 'Cavado em 500 hPa'],
  corredor: [() => corredor('M8 2H26A6 6 0 0 1 26 14H8A6 6 0 0 1 8 2Z', 0.3), 'Corredor de umidade'], bolivia: [() => vortice(17, 8, 'A', 'var(--sis-bolivia-fio)', 7), 'Alta da Bolívia'], vcan: [() => vortice(17, 8, 'B', 'var(--sis-vcan)', 7), 'Vórtice ciclônico de altos níveis (VCAN)'],
  ciclone: [() => s('text', { x: 17, y: 13.5, 'text-anchor': 'middle', style: { 'font-size': '15px', 'font-weight': 700, fill: 'var(--sis-ciclone-texto)' } }, 'B'), 'Ciclone'],
  bloqueio: [() => bloqueio('M9 2H25A6 6 0 0 1 25 14H9A6 6 0 0 1 9 2Z'), 'Bloqueio: dorsal parada em 500 hPa'],
  desce: [() => s('path', { d: `M17 1V9${seta(17, 11, 0, 1, 10, 0.55)}`, fill: 'var(--seco3)', stroke: 'var(--seco3)', 'stroke-width': 2.4 }), 'Ar que desce'],
  subtropical: [() => s('g', {}, s('path', { d: 'M33 1C22 2 22 14 33 15', fill: 'none', stroke: 'var(--sis-subtropical)', 'stroke-width': 2 }), s('text', { x: 12, y: 13.5, 'text-anchor': 'middle', style: { 'font-size': '15px', 'font-weight': 700, fill: 'var(--sis-subtropical)' } }, 'A')), 'Alta subtropical'],
  isolinha: [() => s('path', { d: 'M1 11C10 2 22 14 33 5', fill: 'none', stroke: 'var(--tinta2)', 'stroke-width': 1.2 }), 'Isolinhas'], corrente: [() => s('path', { d: `M1 11C10 2 22 14 33 5${seta(18, 8, 1, 0.1, 7)}`, fill: 'var(--tinta2)', 'fill-opacity': 0, stroke: 'var(--tinta2)', 'stroke-width': 1.1 }), 'Linhas de corrente'],
};
export const simbolo = (id, nome) => s('svg', { viewBox: '0 0 34 16', width: 34, height: 16, 'aria-hidden': 'true', style: { overflow: 'visible', flex: 'none' } }, SIMBOLOS[id][0]());

// ---------------------------------------------------------------- a carta

let vezes = 0;
/**
 * op: { titulo, base: { america, contornos }, campos: o que se pinta, paleta: [[r, g, b]], pintor: porFaixa ou porDono, soTerra: pinta só o continente, chao: a pressão no chão, para deixar em cinza onde ele passa do nível,
 *   isolinhas: { campo, passo, rotulo(v), fio, fora(lat, lon): onde não traçar }, correntes: { u, v, vao, minimo, leve: mais apagadas, quando não são o assunto }, estados, bacias: false para não traçar, numeros: { bacia: texto }, sistemas, mostrar: quais deles, alcance,
 *   partes: [{ nome, cor, valor }] em % e tituloPartes: a barra embaixo da carta, ler(lat, lon): linhas da dica }
 */
export function carta(op) {
  const { base, sistemas: q, mostrar = new Set() } = op, id = `carta${++vezes}`;
  return (larg) => {
    const k = larg / LARG, alto = ALT * k, px = (lon) => (lon - JANELA.oeste) * k, py = (lat) => (JANELA.norte - lat) * k, naTela = (l) => l.map(([x, y]) => [px(x), py(y)]), barra = op.partes ? 42 : 0;
    const svg = s('svg', { viewBox: `0 0 ${larg} ${Math.round(alto + barra)}`, height: Math.round(alto + barra), tabindex: 0, role: 'img', 'aria-label': `${op.titulo}. Use as setas para percorrer o mapa.` });
    const traco = (aneis, fecha) => aneis.map((a) => { let d = ''; for (let i = 0; i < a.length; i += 2) d += `${i ? 'L' : 'M'}${f1(px(a[i]))} ${f1(py(a[i + 1]))}`; return d + (fecha ? 'Z' : ''); }).join('');
    const terra = traco(base.america.costa, true), g = s('g', { 'clip-path': `url(#${id})` });
    svg.append(s('defs', {}, s('clipPath', { id }, s('rect', { width: larg, height: f1(alto) })), s('clipPath', { id: `${id}t` }, s('path', { d: terra }))), g);
    g.append(s('rect', { width: larg, height: f1(alto), fill: 'var(--terra)' }));

    // o campo, com o dobro dos pontos da tela: reduzido, a beira das classes fica sem serrilhado
    const esc = larg > 700 ? 1.5 : 2, L = Math.round(larg * esc), A = Math.round(alto * esc), abertos = op.campos.map((c) => ampliar(c, L, A)), chao = op.chao && ampliar(op.chao, L, A), paleta = [...op.paleta, tom('--chao')];
    const cor = op.pintor(abertos, L, A), href = pintar(L, A, paleta, chao ? (p) => (chao[p] < 850 ? paleta.length - 1 : cor(p)) : cor);
    g.append(s('image', { href, x: 0, y: 0, width: larg, height: f1(alto), preserveAspectRatio: 'none', 'clip-path': op.soTerra ? `url(#${id}t)` : null }));

    // costa, países, estados e bacias
    g.append(s('path', { d: terra, fill: 'none', stroke: 'var(--costa)', 'stroke-width': 0.9 }), s('path', { d: traco(base.america.fronteiras), fill: 'none', stroke: 'var(--costa)', 'stroke-width': 0.8 }));
    if (op.estados) g.append(s('path', { d: traco(base.contornos.ufs), fill: 'none', stroke: 'var(--costa)', 'stroke-width': 0.5, opacity: 0.8 }));
    if (op.bacias !== false) g.append(s('path', { d: traco(base.contornos.bacias.flatMap((b) => b.aneis)), fill: 'none', stroke: 'var(--tinta)', 'stroke-width': op.numeros ? 1 : 0.7, opacity: op.numeros ? 0.85 : 0.5 }));

    if (op.correntes) {
      const { u, v, vao = 15, minimo = 1, leve } = op.correntes, linhas = correntes(u, v, larg, alto, k, larg < 420 ? vao * 0.85 : vao, minimo, op.chao);
      let pontas = '';
      for (const l of linhas) for (let i = Math.max(1, (l.length >> 1) % 46); i < l.length - 1; i += 46) { const dx = l[i + 1][0] - l[i - 1][0], dy = l[i + 1][1] - l[i - 1][1], n = Math.hypot(dx, dy) || 1; pontas += seta(l[i][0], l[i][1], dx / n, dy / n, 6.5, 0.42); }
      g.append(s('path', { d: linhas.map((l) => reta(l.filter((_, i) => i % 2 === 0 || i === l.length - 1))).join(''), fill: 'none', stroke: 'var(--tinta)', 'stroke-width': leve ? 0.6 : 0.8, opacity: leve ? 0.26 : 0.42 }), s('path', { d: pontas, fill: 'var(--tinta)', opacity: leve ? 0.36 : 0.5 }));
    }
    const inteiras = op.isolinhas ? isolinhas(op.isolinhas.campo, op.isolinhas.passo, larg, alto) : [], { fora } = op.isolinhas || {};
    const niveis = (fora ? inteiras.flatMap(([v, l]) => trechosDe(l, ([x, y]) => !fora(JANELA.norte - y / k, JANELA.oeste + x / k)).map((t) => [v, t])) : inteiras).filter(([, l]) => comprimento(l) > 40);
    if (niveis.length) g.append(s('path', { d: niveis.map(([, l]) => reta(l)).join(''), fill: 'none', stroke: 'var(--tinta)', 'stroke-width': op.isolinhas.fio || 1.2, opacity: 0.72 }));

    // Os nomes se afastam uns dos outros e dos símbolos: cada um tenta alguns lugares em volta dos seus pontos e fica no primeiro vago. Sem vaga, fica onde cobre menos:
    // em cima de uma linha ainda se lê, e por isso a letra de um centro e outro nome pesam mais.
    const grau = larg < 420 ? 20 : 10, paralelos = [], meridianos = [];
    for (let lat = -50; lat <= 0; lat += grau) paralelos.push(lat);
    for (let lon = -90; lon <= -30; lon += grau) meridianos.push(lon);
    const caixas = [...paralelos.map((lat) => ({ x: 0, y: py(lat) - 7, w: 32, a: 14 })), ...meridianos.map((lon) => ({ x: px(lon) - 15, y: alto - 17, w: 30, a: 17 }))], sobra = ({ x, y, w, a }) => Math.max(0, 3 - x) + Math.max(0, x + w - larg + 3) + Math.max(0, 3 - y) + Math.max(0, y + a - alto + 3);
    const cobre = (b, igual) => caixas.reduce((t, c) => t + (igual ? 1 : c.peso || 1) * Math.max(0, Math.min(b.x + b.w, c.x + c.w) - Math.max(b.x, c.x)) * Math.max(0, Math.min(b.y + b.a, c.y + c.a) - Math.max(b.y, c.y)), 0) + 40 * sobra(b);
    const nomes = s('g', {}), escrever = (pontos, linhas, { perto = 12, cor, lugares } = {}) => {
      const w = Math.max(...linhas.map((l) => largura(l, LETRA))) + 4, a = 12.5 * linhas.length, dx = perto + w / 2, dy = perto + a / 2 - 1;
      const onde = pontos.flatMap(([x, y]) => (lugares || [[0, dy], [0, -dy], [dx, 0], [-dx, 0], [dx * 0.75, dy], [-dx * 0.75, dy], [dx * 0.75, -dy], [-dx * 0.75, -dy], [0, dy + 13], [0, -dy - 13]]).map(([p, r]) => ({ x: x + p - w / 2, y: y + r - a / 2, w, a })));
      let melhor = onde[0], menos = Infinity;
      for (const b of onde) { const c = cobre(b); if (c < menos) { melhor = b; menos = c; } if (!c) break; }
      const bx = Math.max(3, Math.min(larg - w - 3, melhor.x)), by = Math.max(3, Math.min(alto - a - 3, melhor.y));
      caixas.push({ ...melhor, x: bx, y: by, peso: 3 });
      linhas.forEach((l, i) => nomes.append(s('text', { x: f1(bx + w / 2), y: f1(by + 10 + 12.5 * i), 'text-anchor': 'middle', class: 'nome-da-carta', style: cor ? { fill: cor } : null }, l)));
    };
    const ocupar = (x, y, r, peso) => caixas.push({ x: x - r, y: y - r, w: 2 * r, a: 2 * r, peso }), ver = (n) => mostrar.has(n), kmh = (v) => num(3.6 * v), trechos = (p) => [0.5, 0.25, 0.75, 0.12, 0.88].map((f) => aCada(p, 1e9, comprimento(p) * f)[0] || [...p[p.length >> 1], 1, 0]), meio = (p) => trechos(p)[0];
    const adiar = [];
    if (q && ver('corredor') && q.corredor) { const p = naTela(q.corredor); g.append(corredor(faixa(p, op.alcance.corredor * k), op.semCheio ? 0 : 0.2)); adiar.push([1, () => escrever(trechos(p), op.zcas ? ['Corredor de umidade', 'padrão de ZCAS'] : ['Corredor de umidade'], { perto: 2, lugares: [[0, 0], [0, 16], [0, -16]], cor: 'var(--sis-corredor-texto)' })]); }
    if (q && ver('bloqueio') && q.dorsal?.parada) { const p = naTela(q.dorsal.linha); g.append(bloqueio(`${reta(p)}Z`)); aCada([...p, p[0]], 16).forEach(([a, b]) => ocupar(a, b, 4)); adiar.push([1, () => escrever([[px(q.dorsal.lon), py(q.dorsal.lat)]], ['Bloqueio'], { perto: 2, lugares: [[0, 0], [0, 16], [0, -16], [0, 32], [0, -32], [40, 0], [-40, 0]], cor: 'var(--sis-bloqueio)' })]); }
    if (q && ver('cavados')) for (const l of q.cavados) g.append(cavado(naTela(l)));
    if (q && ver('jatos')) for (const j of q.jatos) { const p = naTela(j.linha); if (p.at(-1)[0] > larg - 6) p.pop(); /* a ponta da seta fica dentro do mapa */ g.append(jato(p)); aCada(p, 12).forEach(([a, b]) => ocupar(a, b, 4)); adiar.push([3, () => escrever(trechos(p), [`Jato ${j.nome} ${kmh(j.max)} km/h`], { perto: 7, cor: 'var(--sis-jato-texto)' })]); }
    if (q && ver('jbn') && q.jbn) { const p = naTela(q.jbn.linha), [x, y] = meio(p); g.append(corrente(p)); p.forEach(([a, b], i) => { if (i % 3 === 0) ocupar(a, b, 4); }); adiar.push([4, () => escrever([[x, y]], ['Jato de baixos níveis', `${kmh(q.jbn.max)} km/h`], { perto: 7, lugares: [[-64, 0], [64, 0], [-64, 18], [64, 18], [-64, -18], [64, -18]], cor: 'var(--sis-jbn)' })]); }
    if (q && ver('frentes')) for (const f of q.frentes) { const p = naTela(f.linha); g.append(frente(p, f.tipo)); aCada(p, 16).forEach(([a, b]) => ocupar(a, b, 5)); adiar.push([2, () => escrever(trechos(p), [f.tipo === 'fria' ? 'Frente fria' : 'Frente estacionária'], { perto: 9, cor: 'var(--sis-frente)' })]); }
    const centro = (lon, lat, letra, cor, n, linhas) => { const [x, y] = [px(lon), py(lat)]; g.append(vortice(x, y, letra, cor)); ocupar(x, y, 11, 4); adiar.push([n, () => escrever([[x, y]], linhas, { perto: 13, cor })]); };
    if (q && ver('bolivia') && q.bolivia) centro(q.bolivia[0], q.bolivia[1], 'A', 'var(--sis-bolivia-fio)', 0, ['Alta da Bolívia']);
    if (q && ver('vcan') && q.vcan) centro(q.vcan[0], q.vcan[1], 'B', 'var(--sis-vcan)', 0, ['VCAN']);
    if (q && ver('divergencia') && q.divergencia) {
      const [x, y] = [px(q.divergencia[0]), py(q.divergencia[1])];
      g.append(s('path', { d: [[1, 0], [-1, 0], [0, 1], [0, -1]].map(([a, b]) => `M${f1(x + 3 * a)} ${f1(y + 3 * b)}L${f1(x + 9 * a)} ${f1(y + 9 * b)}${seta(x + 10 * a, y + 10 * b, a, b, 5)}`).join(''), fill: 'var(--tinta)', stroke: 'var(--tinta)', 'stroke-width': 1.3 }));
      ocupar(x, y, 12, 4); adiar.push([5, () => escrever([[x, y]], ['Divergência: favorece chuva'], { perto: 13 })]);
    }
    const letra = (lon, lat, l, cor, n, linhas) => { const [x, y] = [px(lon), py(lat)]; g.append(s('text', { x: f1(x), y: f1(y + 5.5), 'text-anchor': 'middle', class: 'centro-da-carta', style: cor ? { fill: cor } : null }, l)); ocupar(x, y, 7, 4); adiar.push([n, () => escrever([[x, y]], linhas, { perto: 8, cor })]); };
    if (q && ver('baixas')) for (const b of q.baixas) letra(b.lon, b.lat, 'B', b.nome === 'ciclone' ? 'var(--sis-ciclone-texto)' : null, b.nome === 'ciclone' ? 1 : 6, [`${{ ciclone: 'Ciclone', termica: 'Baixa térmica', sotavento: 'Baixa' }[b.nome]} ${b.hpa} hPa`]);
    if (q && ver('ciclones')) for (const b of q.baixas) if (b.nome === 'ciclone') letra(b.lon, b.lat, 'B', 'var(--sis-ciclone-texto)', 1, [`Ciclone ${b.hpa} hPa`]);
    if (q && ver('altas')) for (const [lon, lat, v] of q.altas) letra(lon, lat, 'A', null, 7, [`Alta ${v} hPa`]);
    if (q && ver('centros500')) { for (const [lon, lat, v] of q.altas500) letra(lon, lat, 'A', null, 5, [`Dorsal +${v} m`]); for (const [lon, lat, v] of q.baixas500) letra(lon, lat, 'B', null, 5, [`Cavado −${Math.abs(v)} m`]); }

    if (op.numeros) {
      const tam = 6.5 + larg / 70;
      for (const b of base.contornos.bacias) if (op.numeros[b.id] != null) nomes.append(s('text', { x: f1(px(b.numero[0])), y: f1(py(b.numero[1]) + tam * 0.35), 'text-anchor': 'middle', class: 'valor', style: { 'font-size': `${tam.toFixed(1)}px` } }, op.numeros[b.id]));
    }
    adiar.sort((a, b) => a[0] - b[0]).forEach(([, fazer]) => fazer());
    for (const [v, l] of niveis) { // o valor de cada isolinha, em um trecho dela sem nome por perto
      if (comprimento(l) < 110) continue;
      const t = op.isolinhas.rotulo(v), w = largura(t, NUMERO) + 2;
      let melhor = null;
      for (const [x, y, dx, dy] of aCada(l, 22, 30)) { const b = { x: x - w / 2, y: y - 6, w, a: 12 }, c = cobre({ x: b.x - 7, y: b.y - 7, w: w + 14, a: 26 }, true) + 30 * Math.abs(dy); if (!melhor || c < melhor.c) melhor = { c, b, x, y, g: Math.atan2(dx < 0 ? -dy : dy, Math.abs(dx)) / RAD }; }
      if (!melhor || melhor.c > 32) continue;
      caixas.push(melhor.b);
      nomes.append(s('text', { x: f1(melhor.x), y: f1(melhor.y + 3.5), 'text-anchor': 'middle', class: 'nivel-da-carta', transform: `rotate(${f1(melhor.g)} ${f1(melhor.x)} ${f1(melhor.y)})` }, t));
    }
    // paralelos e meridianos só na beira
    for (const lat of paralelos) nomes.append(s('path', { d: `M0 ${f1(py(lat))}h4`, stroke: 'var(--tinta3)' }), s('text', { x: 6, y: f1(py(lat) + 3.5), class: 'beira-da-carta' }, lat ? `${-lat}°S` : '0°'));
    for (const lon of meridianos) nomes.append(s('path', { d: `M${f1(px(lon))} ${f1(alto)}v-4`, stroke: 'var(--tinta3)' }), s('text', { x: f1(px(lon)), y: f1(alto - 6), 'text-anchor': 'middle', class: 'beira-da-carta' }, `${-lon}°O`));
    g.append(nomes, s('rect', { x: 0.5, y: 0.5, width: larg - 1, height: f1(alto - 1), fill: 'none', stroke: 'var(--eixo)' }));

    if (op.partes) { // de onde vem a chuva, em uma barra só
      svg.append(s('text', { x: 0, y: f1(alto + 15) }, op.tituloPartes));
      let x = 0;
      for (const p of op.partes) {
        const l = (p.valor / 100) * larg;
        if (l < 0.5) continue;
        svg.append(s('rect', { x: f1(x), y: f1(alto + 21), width: f1(Math.max(0.5, l - 1)), height: 17, fill: rgb(p.cor) }));
        if (l > largura(`${num(p.valor)}%`) + 6) svg.append(s('text', { x: f1(x + l / 2), y: f1(alto + 33.5), 'text-anchor': 'middle', style: { fill: tintaSobre(p.cor) } }, `${num(p.valor)}%`));
        x += l;
      }
    }

    // leitura por posição, com o mouse, o dedo ou as setas
    const marca = s('circle', { r: 4, fill: 'none', stroke: 'var(--tinta)', 'stroke-width': 1.6, visibility: 'hidden' });
    g.append(marca);
    let foco = null;
    const sair = () => { foco = null; marca.setAttribute('visibility', 'hidden'); esconderDica(); };
    const ler = (lat, lon, cx, cy) => {
      foco = [lat, lon];
      const r = svg.getBoundingClientRect(), bacia = base.contornos.bacias.find((b) => b.aneis.some((a) => dentro(lon, lat, a)));
      marca.setAttribute('cx', px(lon)); marca.setAttribute('cy', py(lat)); marca.setAttribute('visibility', 'visible');
      mostrarDica(posicao(lat, lon) + (bacia ? ` · bacia ${bacia.nome}` : ''), op.ler(lat, lon), cx ?? r.left + px(lon), cy ?? r.top + py(lat));
    };
    const mover = (e) => { const r = svg.getBoundingClientRect(), x = ((e.clientX - r.left) * larg) / r.width, y = ((e.clientY - r.top) * larg) / r.width; if (x < 0 || x > larg || y < 0 || y > alto) sair(); else ler(JANELA.norte - y / k, JANELA.oeste + x / k, e.clientX, e.clientY); };
    svg.addEventListener('pointermove', mover); svg.addEventListener('pointerdown', mover); svg.addEventListener('pointerleave', sair); svg.addEventListener('blur', sair);
    svg.addEventListener('keydown', (e) => {
      const p = { ArrowLeft: [0, -1], ArrowRight: [0, 1], ArrowUp: [1, 0], ArrowDown: [-1, 0] }[e.key];
      if (e.key === 'Escape') sair();
      if (!p) return;
      e.preventDefault();
      const [lat, lon] = foco || [-15, -50];
      ler(Math.max(JANELA.sul, Math.min(JANELA.norte, lat + p[0])), Math.max(JANELA.oeste, Math.min(JANELA.leste, lon + p[1])));
    });
    return svg;
  };
}

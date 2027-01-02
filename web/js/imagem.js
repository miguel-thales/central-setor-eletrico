// Gráfico, mapa ou mapa de calor em PNG, para colar no chat, no e-mail ou na apresentação.
// O quadro é refeito fora da tela em uma largura fixa, com título, legenda, fonte e data: a imagem sai igual no computador e no celular.
// Cada texto, fundo e traço vira SVG no lugar que o navegador deu a ele, e o SVG vira PNG. Sem <foreignObject>, que nem todo navegador deixa virar imagem.
import { h, s, data, fatia, estatico, entregar } from './nucleo.js';

const ESCALA = 2, LIMITE = 16e6; // pontos por ponto de tela, e o maior desenho que o iPhone aceita
const COMUM = 860, LARGA = 1080, SOZINHO = 760, COLUNA = 380; // larguras da imagem: quadro, quadro de linha inteira, um só gráfico de um painel, cada coluna de um painel que não diz a dele em data-coluna

// ---------------------------------------------------------------- do CSS para o SVG

const pena = document.createElement('canvas').getContext('2d', { willReadFrequently: true }), _cores = new Map(), _altas = new Map();
/** Qualquer cor do CSS, inclusive mistura e oklab, em rgb, que todo programa entende. */
function rgb(c) {
  if (!c || c === 'none') return 'none';
  if (!_cores.has(c)) {
    pena.clearRect(0, 0, 1, 1); pena.fillStyle = '#000'; pena.fillStyle = c; pena.fillRect(0, 0, 1, 1);
    const [r, g, b, a] = pena.getImageData(0, 0, 1, 1).data;
    _cores.set(c, a === 255 ? `rgb(${r},${g},${b})` : a ? `rgba(${r},${g},${b},${(a / 255).toFixed(3)})` : 'none');
  }
  return _cores.get(c);
}
/** Que parte da altura da letra fica acima da linha de base. */
function acima(fonte) {
  if (!_altas.has(fonte)) { pena.font = fonte; const m = pena.measureText('Á'); _altas.set(fonte, m.fontBoundingBoxAscent / (m.fontBoundingBoxAscent + m.fontBoundingBoxDescent)); }
  return _altas.get(fonte);
}
const letra = (c) => ({ 'font-family': c.fontFamily, 'font-size': c.fontSize, 'font-weight': c.fontWeight, ...(c.letterSpacing === 'normal' ? {} : { 'letter-spacing': c.letterSpacing }), ...(c.fontVariantNumeric === 'normal' ? {} : { 'font-variant-numeric': c.fontVariantNumeric }) });
/** Separa por vírgula o que está fora de parênteses. */
function porVirgula(t) {
  const partes = ['']; let dentro = 0;
  for (const x of t) { if (x === '(') dentro++; if (x === ')') dentro--; if (x === ',' && !dentro) partes.push(''); else partes[partes.length - 1] += x; }
  return partes.map((p) => p.trim());
}

const TRACOS = ['stroke-width', 'stroke-dasharray', 'stroke-linecap', 'stroke-linejoin', 'opacity', 'paint-order', 'shape-rendering', 'vector-effect'];
const DE_FABRICA = { 'stroke-width': '1px', 'stroke-dasharray': 'none', 'stroke-linecap': 'butt', 'stroke-linejoin': 'miter', opacity: '1', 'paint-order': 'normal', 'shape-rendering': 'auto', 'vector-effect': 'none' };
/** Cópia de um SVG da página que não depende da folha de estilo. O que está escondido, como a marca de leitura, fica de fora. */
function solto(el) {
  if (el.tagName === 'defs') return el.cloneNode(true);
  const c = getComputedStyle(el), novo = el.cloneNode(false);
  if (c.visibility === 'hidden' || c.display === 'none') return null;
  for (const a of ['style', 'class', 'tabindex', 'role', 'aria-label', 'aria-hidden', 'visibility']) novo.removeAttribute(a);
  novo.setAttribute('fill', rgb(c.fill)); novo.setAttribute('stroke', rgb(c.stroke));
  for (const p of TRACOS) { const v = c.getPropertyValue(p); if (v && v !== DE_FABRICA[p]) novo.setAttribute(p, v); else novo.removeAttribute(p); }
  if (el.tagName === 'text') for (const [k, v] of Object.entries(letra(c))) novo.style.setProperty(k, v);
  for (const f of el.childNodes) { const q = f.nodeType === Node.ELEMENT_NODE ? solto(f) : f.cloneNode(); if (q) novo.append(q); }
  return novo;
}

/** O elemento e tudo o que há nele, como um SVG só. */
function emSVG(raiz) {
  const { left, top, width, height } = raiz.getBoundingClientRect(), folha = s('svg', { viewBox: `0 0 ${width} ${height}` });
  const nota = document.createRange();
  function letras(no, c) {
    const linhas = [], fonte = `${c.fontWeight} ${c.fontSize} ${c.fontFamily}`;
    const juntar = (de, ate) => {
      nota.setStart(no, de); nota.setEnd(no, ate);
      const rs = [...nota.getClientRects()].filter((r) => r.width);
      if (rs.length > 1 && ate - de > 1) { for (let i = de; i < ate; i++) juntar(i, i + 1); return; } // a palavra quebrou de uma linha para a outra
      if (!rs.length) return;
      const [r] = rs, l = linhas.at(-1);
      if (l && Math.abs(l.r.top - r.top) < 2) l.ate = ate; else linhas.push({ r, de, ate });
    };
    for (const p of no.data.matchAll(/[^ \t\r\n]+/g)) juntar(p.index, p.index + p[0].length);
    for (const { r, de, ate } of linhas) folha.append(s('text', { x: (r.left - left).toFixed(2), y: (r.top - top + r.height * acima(fonte)).toFixed(2), fill: rgb(c.color), style: letra(c) }, no.data.slice(de, ate).replace(/[ \t\r\n]+/g, ' ')));
  }
  function andar(el) {
    const c = getComputedStyle(el);
    if (c.display === 'none' || c.visibility === 'hidden') return;
    const r = el.getBoundingClientRect(), x = r.left - left, y = r.top - top;
    if (el instanceof SVGSVGElement) {
      const g = solto(el);
      for (const [k, v] of Object.entries({ x, y, width: r.width, height: r.height, overflow: 'visible' })) g.setAttribute(k, v);
      folha.append(g);
      return;
    }
    const tons = c.backgroundImage.match(/^linear-gradient\((.*)\)$/s);
    let fundo = rgb(c.backgroundColor);
    if (tons) {
      const cores = porVirgula(tons[1]).slice(1), id = `tons${folha.childNodes.length}`;
      folha.append(s('defs', {}, s('linearGradient', { id }, cores.map((q, i) => s('stop', { offset: i / (cores.length - 1), 'stop-color': rgb(q) })))));
      fundo = `url(#${id})`;
    }
    if (fundo !== 'none') folha.append(s('rect', { x, y, width: r.width, height: r.height, rx: parseFloat(c.borderTopLeftRadius) || 0, fill: fundo }));
    for (const [lado, x1, y1, x2, y2] of [['Top', 0, 0, 1, 0], ['Bottom', 0, 1, 1, 1], ['Left', 0, 0, 0, 1], ['Right', 1, 0, 1, 1]]) {
      const w = parseFloat(c[`border${lado}Width`]), cor = rgb(c[`border${lado}Color`]), k = lado === 'Top' || lado === 'Left' ? w / 2 : -w / 2, deitada = y1 === y2;
      if (w && c[`border${lado}Style`] !== 'none' && cor !== 'none') folha.append(s('line', { x1: x + x1 * r.width + (deitada ? 0 : k), x2: x + x2 * r.width + (deitada ? 0 : k), y1: y + y1 * r.height + (deitada ? k : 0), y2: y + y2 * r.height + (deitada ? k : 0),
        stroke: cor, 'stroke-width': w, 'stroke-dasharray': c[`border${lado}Style`] === 'dashed' ? `${2 * w} ${w}` : null }));
    }
    for (const f of el.childNodes) if (f.nodeType === Node.TEXT_NODE) letras(f, c); else if (f.nodeType === Node.ELEMENT_NODE) andar(f);
  }
  andar(raiz);
  return { folha, larg: width, alto: height };
}

async function emPNG({ folha, larg, alto }) {
  const k = Math.min(ESCALA, Math.sqrt(LIMITE / (larg * alto))), tela = h('canvas', { width: Math.round(larg * k), height: Math.round(alto * k) }), img = new Image();
  folha.setAttribute('width', tela.width); folha.setAttribute('height', tela.height);
  await new Promise((certo, erro) => {
    img.onload = certo; img.onerror = () => erro(new Error('O navegador não abriu o desenho da imagem.'));
    img.src = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(new XMLSerializer().serializeToString(folha))}`;
  });
  const c = tela.getContext('2d');
  c.fillStyle = '#fff'; c.fillRect(0, 0, tela.width, tela.height); c.drawImage(img, 0, 0, tela.width, tela.height);
  return new Promise((certo, erro) => tela.toBlob((b) => (b ? certo(b) : erro(new Error('O navegador não gravou a imagem.'))), 'image/png'));
}

// ---------------------------------------------------------------- o quadro refeito

const agora = () => { const t = new Date(), d = (n) => String(n).padStart(2, '0'); return [`${t.getFullYear()}-${d(t.getMonth() + 1)}-${d(t.getDate())}`, `${d(t.getHours())}h${d(t.getMinutes())}`]; };
/** De onde veio a imagem, para quem a recebe achar a página. */
function assinatura() {
  const [dia, hora] = agora();
  return h('div', { class: 'assinatura' }, document.querySelector('.raio svg').cloneNode(true), h('b', {}, 'Mileto'), h('span', {}, 'Central do Setor Elétrico'), estatico ? h('span', {}, `${location.host}${location.pathname.replace(/(index\.html)?$/, '').replace(/\/$/, '')}`) : null, h('span', { class: 'gerada' }, `Imagem de ${data(dia)}, ${hora}`));
}

/** Monta o quadro na página, longe da vista. `so`: um gráfico só, de um painel com vários. Quem chama tira. */
function montar(quadro, so) {
  const copia = quadro.cloneNode(true), alvos = [...quadro.querySelectorAll('.alvo')], daCopia = [...copia.querySelectorAll('.alvo')], minis = [...quadro.querySelectorAll('.mini')];
  if (so) [...copia.querySelectorAll('.mini')].forEach((m, i) => { if (minis[i] !== so) m.remove(); });
  // A legenda de clicar vira legenda de ler: só o que está ligado.
  for (const g of copia.querySelectorAll('.liga-series')) g.replaceWith(h('ul', { class: 'legenda' }, [...g.querySelectorAll('[aria-pressed=true]')].map((b) => h('li', {}, [...b.childNodes]))));
  const escolhidos = [...quadro.querySelectorAll('select')].map((e) => (e.value ? e.selectedOptions[0].textContent : null)); // a cópia de um seletor volta para a primeira opção
  [...copia.querySelectorAll('select')].forEach((e, i) => { const chave = e.parentNode.querySelector('.chave'); if (escolhidos[i]) e.parentNode.replaceChildren(...[chave, escolhidos[i]].filter(Boolean)); else e.parentNode.remove(); });
  for (const e of copia.querySelectorAll('.ferramentas, .exportar, .mini .pe, .so-na-pagina, button, input')) e.remove();
  if (so) { // a rodada de outro modelo do painel não é a deste mapa
    const nome = (m) => m.querySelector('h3').textContent, outros = minis.filter((m) => m !== so).map(nome).join();
    for (const r of copia.querySelectorAll('.pe .ref')) { const q = r.querySelector('b').textContent.split(',')[0]; if (outros.includes(q) && !nome(so).includes(q)) r.remove(); }
  }
  const mostrados = so ? 1 : minis.length, mapas = copia.querySelector('.mapas'), colunas = mostrados < 2 ? 1 : mapas ? +mapas.style.getPropertyValue('--colunas') : mostrados === 4 ? 2 : Math.min(3, mostrados);
  mapas?.style.setProperty('--colunas', colunas);
  const cartaz = h('div', { class: `cartaz${copia.querySelector('.calor') ? ' justo' : ''}`, 'aria-hidden': 'true', style: { width: `${so ? SOZINHO : colunas > 1 ? Math.max(COMUM, colunas * (+mapas?.dataset.coluna || COLUNA) + 48) : quadro.classList.contains('largo') ? LARGA : COMUM}px`, '--colunas': colunas } }, copia, assinatura());
  document.body.append(cartaz);
  alvos.forEach((a, i) => {
    const novo = daCopia[i], { desenho } = a, larg = novo.clientWidth;
    if (!novo.isConnected) return;
    novo.replaceChildren(desenho.desenhar ? h('div', { class: 'desenho' }, desenho.desenhar(larg, a.closest('.mini') ? (so ? 300 : 170) : Math.round(larg * 0.4))) : desenho.cloneNode(true));
  });
  return cartaz;
}

export async function fazer(quadro, so) {
  const cartaz = montar(quadro, so);
  let desenho;
  try { desenho = emSVG(cartaz); } finally { cartaz.remove(); }
  return emPNG(desenho);
}

// ---------------------------------------------------------------- copiar, baixar, enviar

/** Mostra a imagem pronta e o que fazer com ela. Pronta antes do clique, ela pode ir para a área de transferência em qualquer navegador. */
export async function abrir(quadro, so) {
  const titulo = [quadro.querySelector('h2')?.textContent, so?.querySelector('h3')?.textContent].filter(Boolean).join(': '), nome = `${fatia(titulo)}-${agora()[0]}.png`;
  const previa = h('div', { class: 'previa' }, h('p', { class: 'fino' }, 'Montando a imagem…')), recado = h('p', { class: 'fino', role: 'status' }), fechar = h('button', { type: 'button', class: 'botao', onclick: () => janela.close() }, 'Fechar');
  const botoes = h('div', { class: 'botoes' }, fechar), janela = h('dialog', { class: 'envio', 'aria-label': 'Exportar imagem' }, h('div', {}, h('h2', {}, 'Exportar imagem'), previa, recado, botoes));
  let url;
  janela.addEventListener('close', () => { janela.remove(); if (url) URL.revokeObjectURL(url); });
  janela.addEventListener('click', (e) => { if (e.target === janela) janela.close(); });
  addEventListener('hashchange', () => janela.close(), { once: true });
  document.body.append(janela);
  janela.showModal();
  try {
    await new Promise((r) => requestAnimationFrame(() => setTimeout(r))); // a janela aparece antes da conta
    const png = await fazer(quadro, so), arquivo = new File([png], nome, { type: 'image/png' });
    url = URL.createObjectURL(png);
    previa.replaceChildren(h('img', { src: url, alt: `Imagem de ${titulo}` }));
    const botao = (texto, fazerIsto) => h('button', { type: 'button', class: 'botao', onclick: fazerIsto }, texto);
    const copiar = navigator.clipboard?.write && window.ClipboardItem ? botao('Copiar', async () => {
      try { await navigator.clipboard.write([new ClipboardItem({ 'image/png': png })]); recado.textContent = 'Copiada. Agora é só colar no chat, no e-mail ou na apresentação.'; } catch (e) { console.error(e); recado.textContent = 'O navegador não deixou copiar. Use Baixar, ou clique na imagem com o botão direito.'; }
    }) : null;
    const baixar = botao('Baixar PNG', () => { entregar(png, nome); recado.textContent = `Baixada como ${nome}.`; });
    const enviar = navigator.canShare?.({ files: [arquivo] }) ? botao('Enviar', () => navigator.share({ files: [arquivo], title: titulo }).catch((e) => { if (e.name !== 'AbortError') { console.error(e); recado.textContent = 'O navegador não abriu o envio. Use Copiar ou Baixar.'; } })) : null;
    // No celular, mandar por um aplicativo vem primeiro; no computador, copiar e colar.
    const acoes = (matchMedia('(pointer: coarse)').matches ? [enviar, copiar, baixar] : [copiar, baixar, enviar]).filter(Boolean);
    acoes[0].classList.add('cheio');
    botoes.replaceChildren(...acoes, fechar);
    acoes[0].focus();
  } catch (e) {
    console.error(e);
    previa.replaceChildren(h('p', { class: 'fino' }, 'A imagem não saiu. O detalhe está no console do navegador (F12).'));
  }
}

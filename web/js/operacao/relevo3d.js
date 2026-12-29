// O mapa 3D das usinas, desenhado direto no WebGL: o chão com o relevo de verdade, os rios, os limites dos estados e uma coluna por usina.
// Não há biblioteca: são três desenhos (chão, colunas e linhas), uma câmera e os nomes, que ficam por cima em HTML.
// As distâncias estão em graus de latitude (111 km). A longitude encolhe pelo cosseno de 15°, a latitude do meio do país.
import { h, s } from '../nucleo.js';

const ENCOLHE = Math.cos((15 * Math.PI) / 180), OESTE = -54.5, SUL = -14, X = (lon) => (lon - OESTE) * ENCOLHE, Y = (lat) => lat - SUL;
const CAMPO = Math.tan((15 * Math.PI) / 180), LONGE = 62; // abertura da câmera (30°) e a distância de que se vê o país inteiro
const ESTADOS = { AC: [-70.3, -9.2], AL: [-36.7, -9.55], AM: [-64.5, -4.2], AP: [-51.9, 1.5], BA: [-41.7, -12.5], CE: [-39.4, -5.2], ES: [-40.6, -19.6], GO: [-49.8, -15.9], MA: [-45.3, -5.0], MG: [-44.4, -18.4], MS: [-54.8, -20.4], MT: [-55.9, -12.9],
  PA: [-52.9, -4.2], PB: [-36.7, -7.1], PE: [-38.1, -8.5], PI: [-42.8, -7.3], PR: [-51.6, -24.6], RJ: [-42.5, -22.2], RN: [-36.6, -5.7], RO: [-62.9, -10.9], RR: [-61.4, 2.0], RS: [-53.4, -29.6], SC: [-50.5, -27.2], SE: [-37.4, -10.6], SP: [-48.7, -22.3], TO: [-48.3, -10.2] };
const quieto = matchMedia('(prefers-reduced-motion: reduce)');
const limitar = (v, a, b) => Math.max(a, Math.min(b, v)), suave = (t) => t * t * (3 - 2 * t);

// ---------------------------------------------------------------- os três desenhos

const COMUM = `#version 300 es
precision highp float; precision highp sampler2D;
uniform mat4 vp; uniform sampler2D altura; uniform vec4 area; uniform float exagero;
float chao(vec2 p) { float v = texture(altura, vec2((p.x - area.x) / (area.y - area.x), (area.w - p.y) / (area.w - area.z))).r; return v * v * exagero; }
`;
const CHAO = [`${COMUM}uniform int malha; out vec2 uv;
void main() { uv = vec2(float(gl_VertexID % malha), float(gl_VertexID / malha)) / float(malha - 1); vec2 p = vec2(mix(area.x, area.y, uv.x), mix(area.w, area.z, uv.y)); gl_Position = vp * vec4(p, chao(p), 1.); }`,
`#version 300 es
precision highp float; in vec2 uv; uniform sampler2D cor; uniform vec3 fundo; out vec4 saida;
void main() { vec2 b = min(uv, 1. - uv); saida = vec4(mix(fundo, texture(cor, uv).rgb, smoothstep(0., .07, min(b.x, b.y))), 1.); }`];
const COLUNA = [`${COMUM}uniform float escala, t; layout(location=0) in vec3 ponto; layout(location=1) in vec3 normal; layout(location=2) in vec2 lugar; layout(location=3) in vec3 antes; layout(location=4) in vec3 depois; layout(location=5) in vec4 tinta;
uniform vec3 olho; out vec3 n, olhar; out vec4 cor;
void main() { vec3 f = mix(antes, depois, t); vec3 p = vec3(lugar + ponto.xy * f.x * escala, chao(lugar) + mix(f.y, f.z, ponto.z) * escala); n = normal; cor = tinta; olhar = olho - p; gl_Position = f.x > .001 ? vp * vec4(p, 1.) : vec4(2., 2., 2., 1.); }`,
`#version 300 es
precision highp float; in vec3 n, olhar; in vec4 cor; uniform float vidro; out vec4 saida;
void main() { vec3 m = normalize(n); float luz = .70 + .34 * max(dot(m, normalize(vec3(-.55, -.35, .75))), 0.); float borda = 1. - abs(dot(m, normalize(olhar))); saida = vidro > .5 ? vec4(cor.rgb * .8, cor.a * mix(.12, .62, borda * borda)) : vec4(cor.rgb * luz, 1.); }`];
const LINHA = [`${COMUM}uniform vec2 tela; uniform float sobe; layout(location=0) in vec2 lado; layout(location=1) in vec4 pontas; layout(location=2) in vec4 tinta; layout(location=3) in vec3 medida; out vec4 cor; out float ao_longo;
void main() { vec2 m = mix(pontas.xy, pontas.zw, lado.x), u = vec2((m.x - area.x) / (area.y - area.x), (area.w - m.y) / (area.w - area.z)), q0 = min(u, 1. - u); vec4 a = vp * vec4(pontas.xy, chao(pontas.xy) + sobe, 1.), b = vp * vec4(pontas.zw, chao(pontas.zw) + sobe, 1.); cor = vec4(tinta.rgb, tinta.a * smoothstep(.01, .06, min(q0.x, q0.y))); ao_longo = mix(medida.y, medida.z, lado.x);
if (a.w < .02 || b.w < .02) { gl_Position = vec4(2., 2., 2., 1.); return; }
vec2 d = (b.xy / b.w - a.xy / a.w) * tela; float c = length(d); d = c > 1e-4 ? d / c : vec2(1., 0.); vec4 p = mix(a, b, lado.x); vec2 q = (vec2(-d.y, d.x) * lado.y + d * (lado.x * 2. - 1.) * .5) * medida.x / tela; gl_Position = vec4(p.xy + q * p.w, p.z - .0007 * p.w, p.w); }`,
`#version 300 es
precision highp float; in vec4 cor; in float ao_longo; uniform float traco, tempo; out vec4 saida;
void main() { float f = traco > 0. ? step(.72, fract(ao_longo * traco - tempo)) : 0.; saida = vec4(mix(cor.rgb, vec3(1.), f * .72), cor.a); }`];

function programa(gl, [v, f]) {
  const p = gl.createProgram();
  for (const [tipo, texto] of [[gl.VERTEX_SHADER, v], [gl.FRAGMENT_SHADER, f]]) {
    const q = gl.createShader(tipo); gl.shaderSource(q, texto); gl.compileShader(q);
    if (!gl.getShaderParameter(q, gl.COMPILE_STATUS) && !gl.isContextLost()) throw new Error(gl.getShaderInfoLog(q));
    gl.attachShader(p, q);
  }
  gl.linkProgram(p);
  const onde = {}, lugar = (n) => (onde[n] ??= gl.getUniformLocation(p, n));
  return { usar: () => gl.useProgram(p), f: (n, ...v2) => gl[`uniform${v2.length}f`](lugar(n), ...v2), i: (n, v2) => gl.uniform1i(lugar(n), v2), m: (n, v2) => gl.uniformMatrix4fv(lugar(n), false, v2) };
}
/** Um cilindro de lado 1, com a tampa de cima. */
function cilindro(n = 28) {
  const v = [], volta = (i) => [Math.cos((2 * Math.PI * i) / n), Math.sin((2 * Math.PI * i) / n)];
  for (let i = 0; i < n; i++) {
    const [x1, y1] = volta(i), [x2, y2] = volta(i + 1);
    for (const [x, y, z] of [[x1, y1, 0], [x2, y2, 0], [x2, y2, 1], [x1, y1, 0], [x2, y2, 1], [x1, y1, 1]]) v.push(x, y, z, x, y, 0);
    v.push(0, 0, 1, 0, 0, 1, x1, y1, 1, 0, 0, 1, x2, y2, 1, 0, 0, 1);
  }
  return new Float32Array(v);
}
const matriz = (r, u, f, olho, aspecto, perto, longe) => { // câmera e perspectiva em uma conta só
  const sx = 1 / (CAMPO * aspecto), sy = 1 / CAMPO, a = (longe + perto) / (longe - perto), b = (-2 * longe * perto) / (longe - perto), p = (q) => q[0] * olho[0] + q[1] * olho[1] + q[2] * olho[2];
  return new Float32Array([r[0] * sx, u[0] * sy, f[0] * a, f[0], r[1] * sx, u[1] * sy, f[1] * a, f[1], r[2] * sx, u[2] * sy, f[2] * a, f[2], -p(r) * sx, -p(u) * sy, -p(f) * a + b, -p(f)]);
};
const imagem = (src) => new Promise((certo, erro) => { const i = new Image(); i.onload = () => certo(i); i.onerror = () => erro(new Error(`Não abri ${src}.`)); i.src = src; });
/** De que altura a que altura o desenho tem mapa, de 0 a 1: o resto é o branco do fundo, que a imagem baixada não precisa levar. */
const comMapa = (tela) => {
  const l = 48, a = 240, c = h('canvas', { width: l, height: a }).getContext('2d', { willReadFrequently: true }); c.drawImage(tela, 0, 0, l, a);
  const px = c.getImageData(0, 0, l, a).data, linhas = [...Array(a).keys()].filter((i) => { for (let j = 0; j < l; j++) { const k = 4 * (i * l + j); if (Math.min(px[k], px[k + 1], px[k + 2]) < 246) return true; } return false; });
  return linhas.length ? [linhas[0] / a, (linhas.at(-1) + 1) / a] : [0, 1];
};
export const corDoCSS = (nome) => { const t = getComputedStyle(document.documentElement).getPropertyValue(nome).trim(); return [1, 3, 5].map((i) => parseInt(t.slice(i, i + 2), 16) / 255); };

let base = null;
/** Os três arquivos do chão, lidos uma vez só. `em(lon, lat)`: a altura ali, de 0 a 1 na escala da imagem. */
export const abrirBase = () => (base ??= Promise.all([imagem('mapa/relevo.webp'), imagem('mapa/altura.webp'), fetch('mapa/linhas.json').then((r) => r.json())]).then(([relevo, altura, linhas]) => {
  const l = altura.naturalWidth, tela = h('canvas', { width: l, height: l }), c = tela.getContext('2d', { willReadFrequently: true }); c.drawImage(altura, 0, 0);
  const px = c.getImageData(0, 0, l, l).data, [sul, norte, oeste, leste] = linhas.area, v = (i, j) => px[4 * (limitar(i, 0, l - 1) * l + limitar(j, 0, l - 1))] / 255;
  const em = (lon, lat) => { const x = ((lon - oeste) / (leste - oeste)) * l - 0.5, y = ((norte - lat) / (norte - sul)) * l - 0.5, i = Math.floor(y), j = Math.floor(x), a = x - j, b = y - i, q = (v(i, j) * (1 - a) + v(i, j + 1) * a) * (1 - b) + (v(i + 1, j) * (1 - a) + v(i + 1, j + 1) * a) * b; return q * q; };
  const abrir = (t) => { const p = [[t[0], t[1]]]; for (let i = 2; i < t.length; i += 2) { const u = p.at(-1); p.push([u[0] + t[i], u[1] + t[i + 1]]); } return p.map(([x, y]) => [x / 100, y / 100]); };
  let guardada; // o chão visto de cima em um endereço de dados, que é o que uma imagem exportada consegue levar
  const foto = () => { if (!guardada) { const f = h('canvas', { width: 1230, height: 1230 }); f.getContext('2d').drawImage(relevo, 0, 0, 1230, 1230); guardada = f.toDataURL('image/jpeg', 0.86); } return guardada; };
  return { relevo, altura, em, foto, area: linhas.area, alto: linhas.alto, rios: linhas.rios.map(([peso, ...t]) => [peso, abrir(t)]), ufs: linhas.ufs.map(abrir) };
}).catch((e) => { base = null; throw e; }));

/** Sem WebGL, o mesmo mapa visto de cima: serve em computador remoto ou sem placa de vídeo. O laranja do círculo é a parte que verteu, e o nome vai nas maiores. */
export function mapaPlano(b, tela, usinas, formas, escolhida, aoEscolher) {
  const [sul, norte, oeste, leste] = b.area, larg = Math.min(tela, 760), alto = Math.round((larg * (norte - sul)) / ((leste - oeste) * ENCOLHE)), x = (lon) => ((lon - oeste) / (leste - oeste)) * larg, y = (lat) => ((norte - lat) / (norte - sul)) * alto;
  const d = (p) => `M${p.map(([a, c]) => `${x(a).toFixed(1)} ${y(c).toFixed(1)}`).join('L')}`, k = larg / 41, raio = (f) => Math.max(3, f.raio * k * 1.5), postos = [], nomes = [];
  const fatia = (cx, cy, r, p) => (p >= 0.995 ? `M${cx - r} ${cy}a${r} ${r} 0 1 0 ${2 * r} 0a${r} ${r} 0 1 0 ${-2 * r} 0` : `M${cx} ${cy}V${cy - r}A${r} ${r} 0 ${p > 0.5 ? 1 : 0} 1 ${cx + r * Math.sin(2 * Math.PI * p)} ${cy - r * Math.cos(2 * Math.PI * p)}Z`);
  const ordem = usinas.map((_, i) => i).sort((i, j) => (usinas[j].id === escolhida) - (usinas[i].id === escolhida) || formas[j].peso - formas[i].peso);
  for (const i of ordem) {
    const f = formas[i], u = usinas[i], w = 6.4 * Math.max(u.nome.length, f.texto.length * 0.92) + 6, cy = y(u.lat) - raio(f) - 17, r = [x(u.lon) - w / 2, cy - 12, x(u.lon) + w / 2, cy + 16];
    if (f.apagada || !f.peso || nomes.length > 11 || r[0] < 0 || r[2] > larg || r[1] < 0 || postos.some((p) => r[0] < p[2] && r[2] > p[0] && r[1] < p[3] && r[3] > p[1])) continue;
    postos.push(r); nomes.push(s('text', { x: x(u.lon), y: cy, 'text-anchor': 'middle', class: 'rotulo forte halo' }, u.nome), s('text', { x: x(u.lon), y: cy + 13, 'text-anchor': 'middle', class: 'halo' }, f.texto));
  }
  return s('svg', { viewBox: `${(larg - tela) / 2} 0 ${tela} ${alto}`, height: alto, role: 'group', 'aria-label': 'Mapa das usinas visto de cima' }, s('image', { href: b.foto(), width: larg, height: alto, preserveAspectRatio: 'none' }),
    s('path', { d: b.rios.map(([, p]) => d(p)).join(''), fill: 'none', stroke: 'var(--agua)', 'stroke-width': 0.7, opacity: 0.5 }), s('path', { d: b.ufs.map(d).join(''), fill: 'none', stroke: 'var(--tinta3)', 'stroke-width': 0.8, opacity: 0.6 }),
    [...ordem].reverse().map((i) => { const u = usinas[i], f = formas[i], cx = x(u.lon), cy = y(u.lat), r = raio(f), p = f.topo ? 1 - f.meio / f.topo : 0; return s('g', { class: 'usina', tabindex: 0, role: 'button', 'aria-pressed': String(u.id === escolhida), 'aria-label': `${u.nome}: ${f.texto}`, opacity: f.apagada ? 0.25 : 1, onclick: () => aoEscolher(u.id), onkeydown: (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); aoEscolher(u.id); } } }, s('title', {}, `${u.nome}: ${f.texto}`),
      s('circle', { cx, cy, r, fill: f.neutra ? 'var(--contexto)' : 'var(--agua)', stroke: u.id === escolhida ? 'var(--tinta)' : 'var(--quadro)', 'stroke-width': u.id === escolhida ? 2 : 1 }), p > 0.01 && !f.vidro ? s('path', { d: fatia(cx, cy, r, p), fill: 'var(--vertida)' }) : null); }), nomes);
}

/**
 * usinas: [{ id, nome, lat, lon }]. formasDe(): uma por usina, { raio, meio, topo, vidro, tom, texto, peso, apagada }: azul do chão até `meio`, laranja de `meio` até `topo` e, em volta, o vidro do tanque,
 * com a altura dele. ligacoes(): [{ de: [lon, lat], para, larg, laranja }]. aoPerder: a placa de vídeo largou o desenho. Devolve null quando o navegador não abre o WebGL.
 */
export async function abrirMapa3D({ usinas, formasDe, ligacoes, aoEscolher, aoPassar, aoPerder }) {
  const tela = h('canvas', { tabindex: 0, role: 'application', 'aria-label': 'Mapa 3D das usinas. Setas movem, Shift e setas giram e inclinam, mais e menos aproximam e afastam. A tabela abaixo traz os mesmos números.' });
  const gl = tela.getContext('webgl2', { antialias: true, alpha: false });
  if (!gl) return null;
  const b = await abrirBase(), nomes = h('div', { class: 'nomes3d', 'aria-hidden': 'true' }), quadro = h('div', { class: 'cena3d' }, tela, nomes), CORES = { agua: corDoCSS('--agua'), vertida: corDoCSS('--vertida'), vidro: corDoCSS('--agua'), borda: corDoCSS('--tinta3'), foco: corDoCSS('--destaque'), claro: [0.74, 0.79, 0.85], rio: [0.42, 0.65, 0.92] };
  const [sul, norte, oeste, leste] = b.area, area = [X(oeste), X(leste), Y(sul), Y(norte)], pobre = matchMedia('(max-width: 760px)').matches, MALHA = pobre ? 300 : 520;
  const chao = programa(gl, CHAO), coluna = programa(gl, COLUNA), linha = programa(gl, LINHA);

  // Texturas e malhas
  const textura = (img, i, fina) => { gl.activeTexture(gl.TEXTURE0 + i); gl.bindTexture(gl.TEXTURE_2D, gl.createTexture()); gl.pixelStorei(gl.UNPACK_COLORSPACE_CONVERSION_WEBGL, gl.NONE); gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGB8, gl.RGB, gl.UNSIGNED_BYTE, img);
    for (const [k, v] of [[gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE], [gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE], [gl.TEXTURE_MAG_FILTER, gl.LINEAR], [gl.TEXTURE_MIN_FILTER, fina ? gl.LINEAR_MIPMAP_LINEAR : gl.LINEAR]]) gl.texParameteri(gl.TEXTURE_2D, k, v);
    if (fina) { gl.generateMipmap(gl.TEXTURE_2D); const e = gl.getExtension('EXT_texture_filter_anisotropic'); if (e) gl.texParameterf(gl.TEXTURE_2D, e.TEXTURE_MAX_ANISOTROPY_EXT, Math.min(8, gl.getParameter(e.MAX_TEXTURE_MAX_ANISOTROPY_EXT))); } };
  textura(b.altura, 0); textura(b.relevo, 1, true);
  const indices = new Uint32Array((MALHA - 1) ** 2 * 6);
  for (let i = 0, k = 0; i < MALHA - 1; i++) for (let j = 0; j < MALHA - 1; j++) { const a = i * MALHA + j; indices.set([a, a + MALHA, a + 1, a + 1, a + MALHA, a + MALHA + 1], k); k += 6; }
  const vChao = gl.createVertexArray(); gl.bindVertexArray(vChao); gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, gl.createBuffer()); gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, indices, gl.STATIC_DRAW); gl.bindVertexArray(null);
  const atributos = (lista, passo, divisor) => { let x = 0; for (const [lugar, n] of lista) { gl.enableVertexAttribArray(lugar); gl.vertexAttribPointer(lugar, n, gl.FLOAT, false, passo * 4, x * 4); gl.vertexAttribDivisor(lugar, divisor); x += n; } };
  const forma = cilindro(), N = usinas.length, POR = 12, dadosDasColunas = new Float32Array(3 * N * POR), bColunas = gl.createBuffer(), vColunas = gl.createVertexArray();
  gl.bindVertexArray(vColunas); gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer()); gl.bufferData(gl.ARRAY_BUFFER, forma, gl.STATIC_DRAW); atributos([[0, 3], [1, 3]], 6, 0);
  gl.bindBuffer(gl.ARRAY_BUFFER, bColunas); gl.bufferData(gl.ARRAY_BUFFER, dadosDasColunas.byteLength, gl.DYNAMIC_DRAW); atributos([[2, 2], [3, 3], [4, 3], [5, 4]], POR, 1); gl.bindVertexArray(null);
  /** Um feixe de linhas: cada trecho é um retângulo que o vértice abre na largura pedida, em pontos da tela. */
  const canto = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, canto); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([0, -0.5, 1, -0.5, 1, 0.5, 0, -0.5, 1, 0.5, 0, 0.5].map((v, i) => (i % 2 ? v * 2 : v))), gl.STATIC_DRAW);
  function feixe() {
    const v = gl.createVertexArray(), q = gl.createBuffer(); let n = 0;
    gl.bindVertexArray(v); gl.bindBuffer(gl.ARRAY_BUFFER, canto); atributos([[0, 2]], 2, 0); gl.bindBuffer(gl.ARRAY_BUFFER, q); atributos([[1, 4], [2, 4], [3, 3]], 11, 1); gl.bindVertexArray(null);
    return { encher(lista) { n = lista.length / 11; gl.bindBuffer(gl.ARRAY_BUFFER, q); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(lista), gl.DYNAMIC_DRAW); }, desenhar() { if (n) { gl.bindVertexArray(v); gl.drawArraysInstanced(gl.TRIANGLES, 0, 6, n); } } };
  }
  /** Quebra o caminho em passos curtos, para ele acompanhar o chão. */
  function trechos(lista, pontos, larg, cor, alfa, passo) {
    let anda = 0;
    for (let i = 1; i < pontos.length; i++) {
      const [x1, y1] = pontos[i - 1], [x2, y2] = pontos[i], c = Math.hypot(x2 - x1, y2 - y1), n = Math.max(1, Math.ceil(c / passo));
      for (let k = 0; k < n; k++) lista.push(x1 + ((x2 - x1) * k) / n, y1 + ((y2 - y1) * k) / n, x1 + ((x2 - x1) * (k + 1)) / n, y1 + ((y2 - y1) * (k + 1)) / n, ...cor, alfa, larg, anda + (c * k) / n, anda + (c * (k + 1)) / n);
      anda += c;
    }
  }
  const fundo = feixe(), correntes = feixe(), anel = feixe(), noChao = (p) => p.map(([lon, lat]) => [X(lon), Y(lat)]), desenhoDoFundo = [];
  for (const p of b.ufs) trechos(desenhoDoFundo, noChao(p), 0.9, CORES.borda, 0.5, 0.09);
  for (const [peso, p] of b.rios) trechos(desenhoDoFundo, noChao(p), limitar(0.5 + peso * 0.9, 0.7, 2), CORES.rio, 0.75, 0.12);
  fundo.encher(desenhoDoFundo);

  // ---- câmera: o ponto do chão que ela olha, a distância, o giro e a inclinação
  const cam = { x: 0, y: 0, d: LONGE, giro: 0, inclina: 0.75 }, onde = usinas.map((u) => ({ x: X(u.lon), y: Y(u.lat), z: b.em(u.lon, u.lat) }));
  let larg = 0, alto = 0, formas = formasDe(), mudou = 0, voo = null, escolhida = null, pedido = 0, vivo = true, visivel = true, comCorrente = false, espera = 0, lentos = 0, ultimo = 0; const inicio = performance.now();
  const exagero = (d = cam.d) => (b.alto / 111e3) * (7 + 27 * Math.min(1.1, d / LONGE)), escala = (d = cam.d) => 0.92 * (d / LONGE) ** 0.7;
  function eixos(c = cam) {
    const sg = Math.sin(c.giro), cg = Math.cos(c.giro), si = Math.sin(c.inclina), ci = Math.cos(c.inclina);
    return { r: [cg, -sg, 0], u: [sg * ci, cg * ci, si], f: [sg * si, cg * si, -ci], olho: [c.x - c.d * sg * si, c.y - c.d * cg * si, c.d * ci] };
  }
  /** Do mapa para a tela, em pontos; `w` é a distância, e menor que zero quer dizer atrás da câmera. */
  function projetar(x, y, z, e = eixos(), l = larg, a = alto) {
    const p = [x - e.olho[0], y - e.olho[1], z - e.olho[2]], em = (q) => p[0] * q[0] + p[1] * q[1] + p[2] * q[2], w = em(e.f), k = a / (2 * CAMPO * w);
    return { x: l / 2 + em(e.r) * k, y: a / 2 - em(e.u) * k, w };
  }
  /** Da tela para o chão. No alto da tela, com o mapa deitado, a linha não encontra o chão: vale o ponto mais longe. */
  function tocar(px, py) {
    const e = eixos(), nx = ((px - larg / 2) / (alto / 2)) * CAMPO, ny = (-(py - alto / 2) / (alto / 2)) * CAMPO, d = [0, 1, 2].map((i) => e.f[i] + nx * e.r[i] + ny * e.u[i]), t = d[2] < -0.05 ? -e.olho[2] / d[2] : e.olho[2] / 0.05;
    return [e.olho[0] + d[0] * t, e.olho[1] + d[1] * t];
  }
  const conter = () => { cam.x = limitar(cam.x, area[0] + 3, area[1] - 3); cam.y = limitar(cam.y, area[2] + 3, area[3] - 3); cam.d = limitar(cam.d, 3.2, 90); cam.inclina = limitar(cam.inclina, 0, 1.22); };
  const topoDe = (i, d) => onde[i].z * exagero(d) + Math.max(formas[i].topo, formas[i].vidro || 0) * escala(d);

  function gravar(antes) {
    formas.forEach((f, i) => {
      const { x, y } = onde[i], cor = (c) => (f.apagada ? CORES.claro : c), tom = cor(f.tom || CORES.agua);
      [[f.raio, 0, f.meio, tom, 1], [f.topo > f.meio + 1e-4 ? f.raio : 0, f.meio, f.topo, cor(CORES.vertida), 1], [f.vidro ? f.raio * 1.05 : 0, 0, f.vidro || 0, cor(CORES.vidro), f.apagada ? 0.35 : 1]].forEach(([r, z0, z1, c, a], k) => {
        const o = (k * N + i) * POR, era = antes ? [dadosDasColunas[o + 5], dadosDasColunas[o + 6], dadosDasColunas[o + 7]] : [r, z0, z0]; // na primeira vez, sobe do chão
        dadosDasColunas.set([x, y, ...era, r, z0, z1, ...c, a], o);
      });
    });
    gl.bindBuffer(gl.ARRAY_BUFFER, bColunas); gl.bufferSubData(gl.ARRAY_BUFFER, 0, dadosDasColunas);
    const l = [], lista = ligacoes();
    for (const q of lista) trechos(l, noChao([q.de, q.para]), q.larg, q.laranja ? CORES.vertida : CORES.agua, 0.95, 0.1);
    correntes.encher(l); comCorrente = lista.length > 0;
    mudou = performance.now(); marcar(); pedir();
  }
  function marcar() {
    const i = usinas.findIndex((u) => u.id === escolhida), l = [];
    if (i >= 0) { const r = Math.max(0.16, formas[i].raio * 1.45) * escala(), p = Array.from({ length: 41 }, (_, k) => [onde[i].x + r * Math.cos((k * Math.PI) / 20), onde[i].y + r * Math.sin((k * Math.PI) / 20)]); trechos(l, p, 2.6, CORES.foco, 1, 0.2); }
    anel.encher(l);
  }

  // ---- um quadro
  const porPonto = () => Math.min(window.devicePixelRatio || 1, pobre ? 1.75 : 2);
  function pintar(l, a, k, agora) {
    const e = eixos(), M = matriz(e.r, e.u, e.f, e.olho, l / a, cam.d * 0.04, cam.d * 5 + 70), t = quieto.matches ? 1 : limitar((agora - mudou) / 650, 0, 1);
    gl.viewport(0, 0, Math.round(l * k), Math.round(a * k)); gl.clearColor(1, 1, 1, 1); gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT); gl.enable(gl.DEPTH_TEST); gl.disable(gl.BLEND); gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
    const comum = (p) => { p.usar(); p.m('vp', M); p.i('altura', 0); p.f('area', ...area); p.f('exagero', exagero()); };
    comum(chao); chao.i('cor', 1); chao.i('malha', MALHA); chao.f('fundo', 1, 1, 1); gl.bindVertexArray(vChao); gl.drawElements(gl.TRIANGLES, indices.length, gl.UNSIGNED_INT, 0);
    comum(linha); linha.f('tela', l / 2, a / 2); linha.f('sobe', 0.004 * (cam.d / LONGE)); linha.f('traco', 0); gl.enable(gl.BLEND); gl.depthMask(false); fundo.desenhar(); anel.desenhar();
    linha.f('traco', 2.1 / escala()); linha.f('tempo', quieto.matches ? 0 : ((agora - inicio) / 900) % 1); correntes.desenhar(); gl.depthMask(true); gl.disable(gl.BLEND);
    comum(coluna); coluna.f('escala', escala()); coluna.f('t', suave(t)); coluna.f('olho', ...e.olho); coluna.f('vidro', 0); gl.bindVertexArray(vColunas); gl.drawArraysInstanced(gl.TRIANGLES, 0, forma.length / 6, 2 * N);
    if (formas.some((f) => f.vidro)) { // o vidro vem depois do que está dentro dele
      gl.bindBuffer(gl.ARRAY_BUFFER, bColunas); const deslocar = (n) => { let x = n * N * POR; for (const [lugar, q] of [[2, 2], [3, 3], [4, 3], [5, 4]]) { gl.vertexAttribPointer(lugar, q, gl.FLOAT, false, POR * 4, x * 4); x += q; } };
      deslocar(2); coluna.f('vidro', 1); gl.enable(gl.BLEND); gl.depthMask(false); gl.drawArraysInstanced(gl.TRIANGLES, 0, forma.length / 6, N); gl.depthMask(true); gl.disable(gl.BLEND); deslocar(0);
    }
    gl.bindVertexArray(null);
    return t;
  }

  /** Os nomes que cabem sem encostar uns nos outros, dos maiores para os menores. A escolhida entra sempre. */
  function legiveis(l, a, medir, ocupado = []) {
    const e = eixos(), postos = [...ocupado], livre = (r) => !postos.some((p) => r[0] < p[2] && r[2] > p[0] && r[1] < p[3] && r[3] > p[1]), saida = [], teto = limitar(Math.round((l / 62) * (LONGE / cam.d) ** 0.55), 6, 46);
    const ordem = formas.map((f, i) => i).filter((i) => !formas[i].apagada && (formas[i].peso > 0 || cam.d < 16)).sort((i, j) => (usinas[j].id === escolhida) - (usinas[i].id === escolhida) || formas[j].peso - formas[i].peso);
    // As colunas maiores são o assunto do mapa: o nome de outra usina não pode ficar em cima delas.
    const obstaculos = formas.map((f, i) => i).filter((i) => formas[i].peso > 0 && !formas[i].apagada).sort((i, j) => formas[j].peso - formas[i].peso).slice(0, 16).map((i) => {
      const o = onde[i], p = projetar(o.x, o.y, o.z * exagero(), e, l, a), q = projetar(o.x, o.y, topoDe(i), e, l, a), r = ((formas[i].raio * escala()) / (2 * CAMPO * p.w)) * a; return [i, p.x - r, q.y - 1, p.x + r, p.y + r * 0.5];
    }), cobre = (r, i) => obstaculos.some(([k, x0, y0, x1, y1]) => k !== i && r[0] < x1 && r[2] > x0 && r[1] < y1 && r[3] > y0);
    for (const i of ordem) {
      if (saida.length >= teto) break;
      const p = projetar(onde[i].x, onde[i].y, topoDe(i), e, l, a), [w, alt] = medir(usinas[i].nome, formas[i].texto), ao_lado = ((formas[i].raio * escala()) / (2 * CAMPO * p.w)) * a + w / 2 + 5;
      if (p.w <= 0 || p.x < 0 || p.x > l || p.y < 0 || p.y > a) continue;
      // Em cima da coluna; de perto, também ao lado dela.
      for (const [meio, y] of [[p.x, p.y - alt - 5], ...(cam.d < 30 ? [[p.x + ao_lado, p.y - 3], [p.x - ao_lado, p.y - 3]] : [])]) {
        const x = limitar(meio, w / 2 + 3, l - w / 2 - 3), r = [x - w / 2, y, x + w / 2, y + alt];
        if (r[1] < 2 || r[3] > a - 2 || !livre(r) || (usinas[i].id !== escolhida && cobre(r, i))) continue;
        postos.push([r[0] - 3, r[1] - 2, r[2] + 3, r[3] + 2]); saida.push({ i, x, y, w, alt });
        break;
      }
    }
    const ufs = [];
    for (const [uf, [lon, lat]] of Object.entries(ESTADOS)) { const p = projetar(X(lon), Y(lat), b.em(lon, lat) * exagero(), e, l, a), r = [p.x - 9, p.y - 7, p.x + 9, p.y + 7]; if (p.w > 0 && r[0] > 2 && r[2] < l - 2 && r[1] > 2 && r[3] < a - 2 && livre(r)) ufs.push({ uf, x: p.x, y: p.y }); }
    return { saida, ufs };
  }
  const pena = document.createElement('canvas').getContext('2d'), medidas = new Map();
  const medir = (nome, texto) => { const k = `${nome}|${texto}`; if (!medidas.has(k)) { pena.font = '650 12px system-ui, "Segoe UI", sans-serif'; const a = pena.measureText(nome).width; pena.font = '11px system-ui, "Segoe UI", sans-serif'; medidas.set(k, [Math.max(a, pena.measureText(texto).width) + 10, 30]); } return medidas.get(k); };
  const etiquetas = new Map(), siglas = new Map();
  function nomear() {
    const { saida, ufs } = legiveis(larg, alto, medir, larg > 600 ? [[larg - 54, 0, larg, 250]] : []), ficam = new Set(saida.map((q) => usinas[q.i].id)), estados = new Set(ufs.map((q) => q.uf));
    for (const [id, el] of etiquetas) if (!ficam.has(id)) { el.remove(); etiquetas.delete(id); }
    for (const [uf, el] of siglas) if (!estados.has(uf)) { el.remove(); siglas.delete(uf); }
    for (const q of saida) {
      const u = usinas[q.i]; let el = etiquetas.get(u.id);
      if (!el) { el = h('div', { class: 'nome3d' }, h('b', {}, u.nome), h('span')); etiquetas.set(u.id, el); nomes.append(el); }
      el.lastChild.textContent = formas[q.i].texto; el.classList.toggle('escolhida', u.id === escolhida); el.style.transform = `translate(${(q.x - q.w / 2).toFixed(1)}px, ${q.y.toFixed(1)}px)`; el.style.width = `${q.w}px`;
    }
    for (const q of ufs) { let el = siglas.get(q.uf); if (!el) { el = h('span', { class: 'uf3d' }, q.uf); siglas.set(q.uf, el); nomes.prepend(el); } el.style.transform = `translate(${(q.x - 9).toFixed(1)}px, ${(q.y - 8).toFixed(1)}px)`; }
  }
  function quadroAQuadro(agora) {
    pedido = 0;
    if (!vivo) return;
    if (!tela.isConnected) { encerrar(); return; }
    if (!larg) return;
    if (voo) { const t = limitar((agora - voo.inicio) / voo.dura, 0, 1), k = suave(t); for (const c of ['x', 'y', 'giro', 'inclina']) cam[c] = voo.de[c] + (voo.para[c] - voo.de[c]) * k; cam.d = Math.exp(Math.log(voo.de.d) + (Math.log(voo.para.d) - Math.log(voo.de.d)) * k) * (1 + voo.arco * Math.sin(Math.PI * t)); if (t >= 1) voo = null; marcar(); }
    const t = pintar(larg, alto, porPonto(), agora); nomear();
    if (ultimo && agora - ultimo < 1000) lentos = agora - ultimo > 90 ? lentos + 1 : Math.max(0, lentos - 1);
    ultimo = agora;
    if (voo || t < 1) pedir();
    // Quando só a água corre nas linhas, metade dos quadros basta. Sem placa de vídeo, cada quadro demora, e ela para.
    else if (comCorrente && visivel && lentos < 12 && !quieto.matches && !document.hidden) espera ||= setTimeout(() => { espera = 0; pedir(); }, 25);
  }
  const pedir = () => { if (!pedido && vivo) pedido = requestAnimationFrame(quadroAQuadro); };
  function mover(para, { dura = 900 } = {}) {
    const alvo = { ...cam, ...para }; alvo.giro = cam.giro + ((((alvo.giro - cam.giro + Math.PI) % (2 * Math.PI)) + 2 * Math.PI) % (2 * Math.PI)) - Math.PI;
    if (quieto.matches || !larg) { Object.assign(cam, alvo); voo = null; marcar(); pedir(); return; }
    const longe = Math.hypot(alvo.x - cam.x, alvo.y - cam.y) / Math.max(cam.d, alvo.d); voo = { de: { ...cam }, para: alvo, inicio: performance.now(), dura: dura * (1 + Math.min(0.8, longe)), arco: Math.min(0.6, longe * 0.5) }; pedir();
  }
  /** A câmera mais próxima de que se veem todos estes pontos, com folga para os nomes no alto. */
  function enquadrar(lista, { giro = 0, inclina = 0.72 } = {}, l = larg, a = alto) {
    const p = lista.map((i) => ({ ...onde[i], i })), xs = p.map((q) => q.x), ys = p.map((q) => q.y), c = { x: (Math.min(...xs) + Math.max(...xs)) / 2, y: (Math.min(...ys) + Math.max(...ys)) / 2, giro, inclina };
    const cabe = (d) => { let e; const caixa = () => { e = eixos({ ...c, d }); return p.flatMap((q) => [projetar(q.x, q.y, q.z * exagero(d), e, l, a), projetar(q.x, q.y, topoDe(q.i, d), e, l, a)]); };
      for (let n = 0; n < 3; n++) { const q = caixa(), k = (2 * CAMPO * d) / a; c.x += ((Math.min(...q.map((v) => v.x)) + Math.max(...q.map((v) => v.x))) / 2 - l / 2) * k; c.y -= (((Math.min(...q.map((v) => v.y)) + Math.max(...q.map((v) => v.y))) / 2 - a / 2) * k) / Math.max(0.4, Math.cos(inclina)); }
      return caixa().every((q) => q.w > 0 && q.x > 26 && q.x < l - 26 && q.y > 34 && q.y < a - 22); };
    let perto = 3.2, longe = 90;
    for (let n = 0; n < 18; n++) { const m = (perto + longe) / 2; if (cabe(m)) longe = m; else perto = m; }
    cabe(longe); return { ...c, d: Math.max(longe, 6) };
  }

  // ---- mão, roda, dedos e teclado
  const dedos = new Map(); let girar = false, andou = 0, ativo = false;
  const local = (e) => { const r = tela.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; };
  /** A usina debaixo do ponteiro: a mais perto da câmera entre as que ele toca. */
  function achar(px, py, folga = 5) {
    const e = eixos(); let melhor = null;
    formas.forEach((f, i) => {
      if (f.apagada && usinas[i].id !== escolhida) return;
      const p = projetar(onde[i].x, onde[i].y, onde[i].z * exagero(), e), t = projetar(onde[i].x, onde[i].y, topoDe(i), e), r = Math.max(folga, ((f.raio * escala()) / (2 * CAMPO * p.w)) * alto + 2);
      const v = [t.x - p.x, t.y - p.y], c = v[0] ** 2 + v[1] ** 2, k = c ? limitar(((px - p.x) * v[0] + (py - p.y) * v[1]) / c, 0, 1) : 0, longe = Math.hypot(px - p.x - v[0] * k, py - p.y - v[1] * k);
      if (p.w > 0 && longe <= r && (!melhor || longe / r - (melhor.w - p.w) * 0.02 < melhor.longe)) melhor = { i, longe: longe / r, w: p.w };
    });
    return melhor ? melhor.i : -1;
  }
  const arrastar = (de, para) => { const a = tocar(...de), c = tocar(...para); cam.x += a[0] - c[0]; cam.y += a[1] - c[1]; }, rodar = (dx, dy) => { cam.giro += dx * 0.006; cam.inclina -= dy * 0.005; };
  function aproximar(k, px = larg / 2, py = alto / 2) { const p = tocar(px, py), d = limitar(cam.d * k, 3.2, 90), q = d / cam.d; cam.x = p[0] + (cam.x - p[0]) * q; cam.y = p[1] + (cam.y - p[1]) * q; cam.d = d; }
  const mexeu = () => { voo = null; conter(); marcar(); pedir(); };
  tela.addEventListener('pointerdown', (e) => { ativo = true; andou = 0; dedos.set(e.pointerId, local(e)); tela.setPointerCapture(e.pointerId); aoPassar(null); });
  tela.addEventListener('pointermove', (e) => {
    const p = local(e), era = dedos.get(e.pointerId);
    if (!era) { if (e.pointerType === 'mouse') { const i = achar(...p); tela.style.cursor = i >= 0 ? 'pointer' : girar ? 'move' : 'grab'; aoPassar(i < 0 ? null : usinas[i], e.clientX, e.clientY); } return; }
    andou += Math.hypot(p[0] - era[0], p[1] - era[1]);
    if (dedos.size === 1) { if (girar !== !!(e.buttons & 2 || e.ctrlKey || e.shiftKey)) rodar(p[0] - era[0], p[1] - era[1]); else arrastar(era, p); }
    else {
      const outro = [...dedos].find(([id]) => id !== e.pointerId)[1], v = [era[0] - outro[0], era[1] - outro[1]], q = [p[0] - outro[0], p[1] - outro[1]], meio = [(p[0] + outro[0]) / 2, (p[1] + outro[1]) / 2];
      arrastar([(era[0] + outro[0]) / 2, (era[1] + outro[1]) / 2], meio); aproximar(limitar(Math.hypot(...v) / Math.max(1, Math.hypot(...q)), 0.7, 1.4), ...meio); const g = Math.atan2(q[1], q[0]) - Math.atan2(v[1], v[0]); if (Math.abs(g) < 1) cam.giro += g;
    }
    dedos.set(e.pointerId, p); mexeu();
  });
  const soltar = (e) => { const p = dedos.get(e.pointerId); dedos.delete(e.pointerId); if (p && e.type === 'pointerup' && andou < 6 && !dedos.size) { const i = achar(...p, e.pointerType === 'mouse' ? 6 : 16); if (i >= 0) aoEscolher(usinas[i].id); } };
  tela.addEventListener('pointerup', soltar); tela.addEventListener('pointercancel', soltar);
  tela.addEventListener('pointerleave', () => { if (!dedos.size) { aoPassar(null); ativo = false; } });
  tela.addEventListener('contextmenu', (e) => e.preventDefault());
  tela.addEventListener('dblclick', (e) => { const p = tocar(...local(e)); mover({ x: p[0], y: p[1], d: Math.max(5, cam.d * 0.5) }, { dura: 450 }); });
  // A roda só aproxima depois de um clique no mapa: antes disso, quem está descendo a página continua descendo.
  tela.addEventListener('wheel', (e) => { if (!ativo && !e.ctrlKey) return; e.preventDefault(); aproximar(Math.exp(limitar(e.deltaMode ? e.deltaY * 20 : e.deltaY, -240, 240) * 0.0016), ...local(e)); mexeu(); }, { passive: false });
  tela.addEventListener('keydown', (e) => {
    const passo = cam.d * 0.06, seta = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, 1], ArrowDown: [0, -1] }[e.key];
    if (seta) { if (e.shiftKey) { cam.giro += seta[0] * 0.12; cam.inclina += seta[1] * 0.08; } else { const g = eixos(); cam.x += (seta[0] * g.r[0] + seta[1] * Math.sin(cam.giro)) * passo; cam.y += (seta[0] * g.r[1] + seta[1] * Math.cos(cam.giro)) * passo; } }
    else if (e.key === '+' || e.key === '=') aproximar(0.8); else if (e.key === '-') aproximar(1.25); else return;
    e.preventDefault(); mexeu();
  });

  // ---- tamanho, vista e fim
  let primeira = true, casa = null;
  const olheiro = new ResizeObserver(([q]) => {
    if (!tela.isConnected) { encerrar(); return; }
    const l = Math.round(q.contentRect.width), a = Math.round(q.contentRect.height); if (!l || !a) return;
    larg = l; alto = a; const k = porPonto(); tela.width = Math.round(l * k); tela.height = Math.round(a * k);
    if (primeira) { primeira = false; Object.assign(cam, casa ? casa() : enquadrar(usinas.map((_, i) => i))); marcar(); }
    if (pedido) cancelAnimationFrame(pedido); pedido = 0; quadroAQuadro(performance.now()); // no mesmo quadro, para a tela não piscar em branco
  }), vigia = new IntersectionObserver(([q]) => { visivel = q.isIntersecting; if (visivel) pedir(); });
  const voltou = () => { if (!document.hidden) pedir(); };
  function encerrar() { if (!vivo) return; vivo = false; clearTimeout(espera); olheiro.disconnect(); vigia.disconnect(); document.removeEventListener('visibilitychange', voltou); gl.getExtension('WEBGL_lose_context')?.loseContext(); }
  document.addEventListener('visibilitychange', voltou);
  tela.addEventListener('webglcontextlost', () => { if (!vivo) return; encerrar(); aoPerder(); });
  olheiro.observe(quadro); vigia.observe(tela); gravar(false);

  return {
    el: quadro, gl, camera: () => ({ ...cam }),
    atualizar() { formas = formasDe(); gravar(true); },
    escolher(id) { escolhida = id; marcar(); pedir(); },
    irPara(id, d) { const i = usinas.findIndex((u) => u.id === id); if (i < 0) return; const para = { x: onde[i].x, y: onde[i].y, d: Math.min(cam.d, d || 9), inclina: Math.max(0.6, cam.inclina) }; if (primeira) casa = () => ({ ...cam, ...para, d: d || 9 }); else mover(para); },
    enquadrar(ids, vista) { const lista = ids ? usinas.map((u, i) => [u.id, i]).filter(([id]) => ids.has(id)).map(([, i]) => i) : usinas.map((_, i) => i); if (primeira) casa = () => enquadrar(lista, vista); else if (lista.length) mover(enquadrar(lista, vista)); },
    aproximar(k) { voo = null; mover({ d: limitar(cam.d * k, 3.2, 90) }, { dura: 300 }); },
    virar(g) { mover({ giro: cam.giro + g }, { dura: 350 }); }, inclinar(v) { mover({ inclina: v }, { dura: 500 }); },
    girando(v) { girar = v; }, naTela: (id) => { const i = usinas.findIndex((u) => u.id === id); return projetar(onde[i].x, onde[i].y, topoDe(i)); },
    /** A vista de agora em outro tamanho, com os nomes, para a imagem que se baixa. */
    desenhar(l) {
      const a = Math.round((l * alto) / larg), k = 2, era = [tela.width, tela.height]; tela.width = l * k; tela.height = a * k; pintar(l, a, k, mudou + 1e4);
      const { saida, ufs } = legiveis(l, a, medir), [de, ate] = comMapa(tela).map((v) => v * a), y0 = Math.max(0, Math.floor(Math.min(de, ...saida.map((q) => q.y - 8)))), y1 = Math.min(a, Math.ceil(Math.max(ate, ...saida.map((q) => q.y + q.alt + 8)))), corte = h('canvas', { width: l * k, height: (y1 - y0) * k });
      corte.getContext('2d').drawImage(tela, 0, -y0 * k); const foto = corte.toDataURL('image/jpeg', 0.93); for (const q of [...saida, ...ufs]) q.y -= y0;
      [tela.width, tela.height] = era; pintar(larg, alto, porPonto(), performance.now()); pedir();
      return s('svg', { viewBox: `0 0 ${l} ${y1 - y0}`, height: y1 - y0 }, s('image', { href: foto, width: l, height: y1 - y0 }), ufs.map((q) => s('text', { x: q.x, y: q.y + 4, 'text-anchor': 'middle' }, q.uf)),
        saida.map((q) => [s('rect', { x: q.x - q.w / 2, y: q.y, width: q.w, height: q.alt, rx: 5, fill: 'var(--quadro)', opacity: 0.86 }), s('text', { x: q.x, y: q.y + 12, 'text-anchor': 'middle', class: 'rotulo forte' }, usinas[q.i].nome), s('text', { x: q.x, y: q.y + 25, 'text-anchor': 'middle', class: 'num' }, formas[q.i].texto)]));
    },
  };
}

// O mapa 3D das usinas, desenhado direto no WebGL: o chão com o relevo de verdade, os rios, os limites dos estados e das bacias e uma coluna por usina.
// Não há biblioteca: são três desenhos (chão, colunas e linhas), uma câmera e os nomes, que ficam por cima em HTML.
// O chão tem duas roupas: a imagem de satélite e o relevo colorido pela altura. A imagem do país inteiro vem de uma vez; de perto, os quadros mais finos chegam aos poucos.
// As distâncias estão em graus de latitude (111 km). A longitude encolhe pelo cosseno de 15°, a latitude do meio do país.
import { h, s } from '../nucleo.js';
import { abrirBacias, abrirTraco, lerJson } from '../mapas.js';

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
// No chão, `janela` diz quantos quadros de perto o mapa tem por lado, quantos cabem na textura (zero: nenhum) e qual é o primeiro. Um quadro só aparece quando ele e o vizinho mais
// próximo já chegaram, e só onde a imagem do país inteiro já não basta. O que não é assunto fica claro e sem cor: os países vizinhos e, com bacias escolhidas, o resto do mapa. Na borda, o mapa se desfaz na cor de `fundo`.
const CHAO = [`${COMUM}uniform int malha; out vec2 uv;
void main() { uv = vec2(float(gl_VertexID % malha), float(gl_VertexID / malha)) / float(malha - 1); vec2 p = vec2(mix(area.x, area.y, uv.x), mix(area.w, area.z, uv.y)); gl_Position = vp * vec4(p, chao(p), 1.); }`,
`#version 300 es
precision highp float; precision highp sampler2D; in vec2 uv; uniform sampler2D cor, perto, chegou, onde; uniform vec3 fundo, nevoa; uniform vec4 janela; uniform float vizinhos, resto; out vec4 saida;
float veio(vec2 q) { vec2 v = floor(q) - janela.zw; return min(v.x, v.y) < 0. || max(v.x, v.y) >= janela.y ? 0. : texelFetch(chegou, ivec2(mod(floor(q), janela.y)), 0).r; }
void main() {
  vec3 c = texture(cor, uv).rgb;
  if (janela.y > 0.) {
    vec2 q = uv * janela.x, dx = dFdx(q * 512.), dy = dFdy(q * 512.); float longe = .5 * log2(max(dot(dx, dx), dot(dy, dy)) + 1e-9), k = 1. - smoothstep(1.4, 2.4, longe);
    vec3 p = texture(perto, q / janela.y).rgb;
    if (k > 0.) c = mix(c, p, k * min(min(veio(q + vec2(.02, .02)), veio(q - vec2(.02, .02))), min(veio(q + vec2(.02, -.02)), veio(q + vec2(-.02, .02)))));
  }
  vec2 m = texture(onde, uv).rg, b = min(uv, 1. - uv); float apaga = max(vizinhos * m.r * (1. - resto * m.g), resto * (1. - m.g));
  c = mix(fundo, c, smoothstep(0., .07, min(b.x, b.y)));
  saida = vec4(mix(c, mix(vec3(dot(c, vec3(.3, .59, .11))), nevoa, .7), apaga), 1.);
}`];
const COLUNA = [`${COMUM}uniform float escala, t; layout(location=0) in vec3 ponto; layout(location=1) in vec3 normal; layout(location=2) in vec2 lugar; layout(location=3) in vec3 antes; layout(location=4) in vec3 depois; layout(location=5) in vec4 tinta;
uniform vec3 olho; out vec3 n, olhar; out vec4 cor;
void main() { vec3 f = mix(antes, depois, t); vec3 p = vec3(lugar + ponto.xy * f.x * escala, chao(lugar) + mix(f.y, f.z, ponto.z) * escala); n = normal; cor = tinta; olhar = olho - p; gl_Position = f.x > .001 ? vp * vec4(p, 1.) : vec4(2., 2., 2., 1.); }`,
`#version 300 es
precision highp float; in vec3 n, olhar; in vec4 cor; uniform float vidro; out vec4 saida;
void main() { vec3 m = normalize(n); float luz = .70 + .34 * max(dot(m, normalize(vec3(-.55, -.35, .75))), 0.); float borda = 1. - abs(dot(m, normalize(olhar))); saida = vidro > .5 ? vec4(cor.rgb * .8, cor.a * mix(.12, .62, borda * borda)) : vec4(cor.rgb * luz, 1.); }`];
const LINHA = [`${COMUM}uniform vec2 tela; uniform float sobe, engrossa; layout(location=0) in vec2 lado; layout(location=1) in vec4 pontas; layout(location=2) in vec4 tinta; layout(location=3) in vec3 medida; out vec4 cor; out float ao_longo;
void main() { vec2 m = mix(pontas.xy, pontas.zw, lado.x), u = vec2((m.x - area.x) / (area.y - area.x), (area.w - m.y) / (area.w - area.z)), q0 = min(u, 1. - u); vec4 a = vp * vec4(pontas.xy, chao(pontas.xy) + sobe, 1.), b = vp * vec4(pontas.zw, chao(pontas.zw) + sobe, 1.); cor = vec4(tinta.rgb, tinta.a * smoothstep(.01, .06, min(q0.x, q0.y))); ao_longo = mix(medida.y, medida.z, lado.x);
if (a.w < .02 || b.w < .02) { gl_Position = vec4(2., 2., 2., 1.); return; }
vec2 d = (b.xy / b.w - a.xy / a.w) * tela; float c = length(d); d = c > 1e-4 ? d / c : vec2(1., 0.); vec4 p = mix(a, b, lado.x); vec2 q = (vec2(-d.y, d.x) * lado.y + d * (lado.x * 2. - 1.) * .5) * medida.x * engrossa / tela; gl_Position = vec4(p.xy + q * p.w, p.z - .0007 * p.w, p.w); }`,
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
const FUNDOS = { satelite: 'mapa/satelite.webp', relevo: 'mapa/relevo.webp' };
/** O que o mapa usa com qualquer roupa, lido uma vez só. `em(lon, lat)`: a altura ali, de 0 a 1 na escala da imagem. `chao(qual)`: a imagem do satélite ou a do relevo, lida quando alguém a pede. */
export const abrirBase = () => (base ??= Promise.all([imagem('mapa/altura.webp'), lerJson('mapa/linhas.json'), abrirBacias()]).then(([altura, linhas, b]) => {
  const l = altura.naturalWidth, tela = h('canvas', { width: l, height: l }), c = tela.getContext('2d', { willReadFrequently: true }); c.drawImage(altura, 0, 0);
  const px = c.getImageData(0, 0, l, l).data, [sul, norte, oeste, leste] = linhas.area, v = (i, j) => px[4 * (limitar(i, 0, l - 1) * l + limitar(j, 0, l - 1))] / 255;
  const em = (lon, lat) => { const x = ((lon - oeste) / (leste - oeste)) * l - 0.5, y = ((norte - lat) / (norte - sul)) * l - 0.5, i = Math.floor(y), j = Math.floor(x), a = x - j, b = y - i, q = (v(i, j) * (1 - a) + v(i, j + 1) * a) * (1 - b) + (v(i + 1, j) * (1 - a) + v(i + 1, j + 1) * a) * b; return q * q; };
  const lidos = {}, fotos = {}, chao = (qual) => (lidos[qual] ??= imagem(FUNDOS[qual]).catch((e) => { delete lidos[qual]; throw e; }));
  /** O chão visto de cima em um endereço de dados, que é o que uma imagem exportada consegue levar. */
  const foto = async (qual) => { if (!fotos[qual]) { const i = await chao(qual), f = h('canvas', { width: 1600, height: 1600 }); f.getContext('2d').drawImage(i, 0, 0, 1600, 1600); fotos[qual] = f.toDataURL('image/jpeg', 0.86); } return fotos[qual]; };
  return { altura, em, chao, foto, area: linhas.area, alto: linhas.alto, perto: linhas.perto, rios: linhas.rios.map(([peso, ...t]) => [peso, abrirTraco(t, 100)]), ufs: linhas.ufs.map((t) => abrirTraco(t, 100)), ...b };
}).catch((e) => { base = null; throw e; }));

/** Sem WebGL, o mesmo mapa visto de cima: serve em computador remoto ou sem placa de vídeo. O laranja do círculo é a parte que verteu, e o nome vai nas maiores.
 * `foto` é o chão, `satelite` diz se é o de satélite, e `acesas` são as bacias escolhidas: com elas, o desenho se aproxima e o resto do mapa fica claro. */
export function mapaPlano(b, tela, { usinas, formas, escolhida, aoEscolher, aoTocarBacia, foto, satelite, acesas }) {
  const vistas = usinas.map((_, i) => i).filter((i) => !formas[i].fora), bacias = b.bacias.filter((x) => acesas.has(x.id)), caixa = (p, folga) => [Math.min(...p.map((q) => q[1])) - folga, Math.max(...p.map((q) => q[1])) + folga, Math.min(...p.map((q) => q[0])) - folga, Math.max(...p.map((q) => q[0])) + folga];
  const [sul, norte, oeste, leste] = acesas.size ? caixa([...vistas.map((i) => [usinas[i].lon, usinas[i].lat]), ...bacias.flatMap((x) => x.cantos)], 0.8) : b.area, escala = Math.min(Math.min(tela, 760) / ((leste - oeste) * ENCOLHE), 760 / (norte - sul)), larg = (leste - oeste) * ENCOLHE * escala, alto = Math.round((norte - sul) * escala);
  const x = (lon) => (lon - oeste) * ENCOLHE * escala, y = (lat) => (norte - lat) * escala, d = (p) => `M${p.map(([a, c]) => `${x(a).toFixed(1)} ${y(c).toFixed(1)}`).join('L')}`, k = Math.min(larg, 760) / 41, raio = (f) => Math.max(3, f.raio * k * 1.5), postos = [], nomes = [], bate = (r) => r[0] < 0 || r[2] > larg || r[1] < 0 || r[3] > alto || postos.some((p) => r[0] < p[2] && r[2] > p[0] && r[1] < p[3] && r[3] > p[1]), corte = `corte-${Math.random().toString(36).slice(2)}`;
  const fatia = (cx, cy, r, p) => (p >= 0.995 ? `M${cx - r} ${cy}a${r} ${r} 0 1 0 ${2 * r} 0a${r} ${r} 0 1 0 ${-2 * r} 0` : `M${cx} ${cy}V${cy - r}A${r} ${r} 0 ${p > 0.5 ? 1 : 0} 1 ${cx + r * Math.sin(2 * Math.PI * p)} ${cy - r * Math.cos(2 * Math.PI * p)}Z`);
  const ordem = vistas.sort((i, j) => (usinas[j].id === escolhida) - (usinas[i].id === escolhida) || formas[j].peso - formas[i].peso), traco = (p, cor, w, opacity = 1) => s('path', { d: p.map(d).join(''), fill: 'none', stroke: cor, 'stroke-width': w, opacity, 'stroke-linejoin': 'round' });
  const roda = (i) => { const r = raio(formas[i]), [cx, cy] = [x(usinas[i].lon), y(usinas[i].lat)]; return [cx - r, cy - r, cx + r, cy + r]; }, cobre = (r, i) => ordem.slice(0, 16).some((k) => { const q = roda(k); return k !== i && r[0] < q[2] && r[2] > q[0] && r[1] < q[3] && r[3] > q[1]; });
  for (const i of ordem) {
    const f = formas[i], u = usinas[i], w = 7.3 * Math.max(u.nome.length, f.texto.length * 0.8) + 8, cy = y(u.lat) - raio(f) - 17, r = [x(u.lon) - w / 2, cy - 12, x(u.lon) + w / 2, cy + 16];
    if (!(f.peso || acesas.size) || postos.length >= (larg > 500 ? 14 : 6) || bate(r) || cobre(r, i)) continue;
    postos.push(r); nomes.push(s('rect', { x: r[0], y: r[1], width: w, height: 30, rx: 5, fill: 'var(--quadro)', opacity: 0.86 }), s('text', { x: x(u.lon), y: cy, 'text-anchor': 'middle', class: 'rotulo forte' }, u.nome), s('text', { x: x(u.lon), y: cy + 13, 'text-anchor': 'middle' }, f.texto));
  }
  const claro = acesas.size && bacias.length === acesas.size, titulos = [];
  postos.push(...vistas.map(roda));
  for (const q of [...b.bacias].sort((m, n) => acesas.has(n.id) - acesas.has(m.id))) { // o nome da bacia fica onde não cobre usina nem outro nome
    const w = 6.8 * q.nome.length + 6, cx = x(q.miolo[0]), cy = [0, 17, -17, 34, -34].map((v) => y(q.miolo[1]) + v).find((v) => !bate([cx - w / 2, v - 9, cx + w / 2, v + 6])), quieta = acesas.size > 0 && !acesas.has(q.id), branca = satelite && !(quieta && claro);
    if (cy == null) continue;
    postos.push([cx - w / 2, cy - 9, cx + w / 2, cy + 6]);
    titulos.push(s('text', { x: cx, y: cy + 3, 'text-anchor': 'middle', onclick: () => aoTocarBacia(q.id), style: { cursor: 'pointer', fill: branca ? '#fff' : 'var(--tinta2)', stroke: branca ? '#1c2a22' : '#fff', 'stroke-width': 3, 'paint-order': 'stroke', 'font-style': 'italic', 'font-weight': quieta ? 500 : 600, 'font-size': '12px' } }, q.nome));
  }
  const fechado = (aneis) => aneis.map((p) => `${d(p)}Z`).join('');
  return s('svg', { viewBox: `${(larg - tela) / 2} 0 ${tela} ${alto}`, height: alto, role: 'group', 'aria-label': 'Mapa das usinas visto de cima' }, s('defs', {}, s('clipPath', { id: corte }, s('rect', { width: larg, height: alto }))),
    s('g', { 'clip-path': `url(#${corte})` }, s('image', { href: foto, x: x(b.area[2]), y: y(b.area[1]), width: (b.area[3] - b.area[2]) * ENCOLHE * escala, height: (b.area[1] - b.area[0]) * escala, preserveAspectRatio: 'none' }),
      claro ? s('path', { d: `M0 0H${larg}V${alto}H0Z${fechado(bacias.flatMap((q) => q.aneis))}`, fill: 'var(--quadro)', 'fill-rule': 'evenodd', opacity: 0.68 }) : satelite ? s('path', { d: fechado(b.vizinhos), fill: 'var(--quadro)', 'fill-rule': 'evenodd', opacity: 0.5 }) : null,
      traco(b.rios.map(([, p]) => p), satelite ? '#8cc7f2' : 'var(--agua)', 0.7, 0.5), traco(b.ufs, satelite ? '#fff' : 'var(--tinta3)', 0.7, satelite ? 0.4 : 0.6),
      acesas.size ? [traco(bacias.flatMap((q) => q.aneis), satelite ? '#1c2a22' : '#fff', 4), traco(bacias.flatMap((q) => q.aneis), satelite ? '#fff' : 'var(--tinta)', 2)] : [traco(b.divisas, satelite ? '#1c2a22' : '#fff', 2.6, 0.8), traco(b.divisas, satelite ? '#fff' : 'var(--tinta2)', 1.2)]),
    [...ordem].reverse().map((i) => { const u = usinas[i], f = formas[i], cx = x(u.lon), cy = y(u.lat), r = raio(f), p = f.topo ? 1 - f.meio / f.topo : 0; return s('g', { class: 'usina', tabindex: 0, role: 'button', 'aria-pressed': String(u.id === escolhida), 'aria-label': `${u.nome}: ${f.texto}`, onclick: () => aoEscolher(u.id), onkeydown: (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); aoEscolher(u.id); } } }, s('title', {}, `${u.nome}: ${f.texto}`),
      s('circle', { cx, cy, r, fill: f.neutra ? 'var(--contexto)' : 'var(--agua)', stroke: u.id === escolhida ? 'var(--tinta)' : 'var(--quadro)', 'stroke-width': u.id === escolhida ? 2 : 1 }), p > 0.01 && !f.vidro ? s('path', { d: fatia(cx, cy, r, p), fill: 'var(--vertida)' }) : null); }), titulos, nomes);
}

/**
 * usinas: [{ id, nome, lat, lon }]. formasDe(): uma por usina, { raio, meio, topo, vidro, tom, texto, peso, fora }: azul do chão até `meio`, laranja de `meio` até `topo` e, em volta, o vidro do tanque,
 * com a altura dele; a que está `fora` some do mapa. ligacoes(): [{ de: [lon, lat], para, larg, laranja }]. roupa: 'satelite' ou 'relevo'. acesas(): as bacias escolhidas, um Set; vazio, todas.
 * aoPassar(usina, x, y, bacia): o que está debaixo do ponteiro, uma usina ou o nome de uma bacia. aoTocarBacia(id): um clique no nome dela. aoPerder: a placa de vídeo largou o desenho. Devolve null quando o navegador não abre o WebGL.
 */
export async function abrirMapa3D({ usinas, formasDe, ligacoes, roupa, acesas, aoEscolher, aoPassar, aoTocarBacia, aoPerder }) {
  const tela = h('canvas', { tabindex: 0, role: 'application', 'aria-label': 'Mapa 3D das usinas. Setas movem, Shift e setas giram e inclinam, mais e menos aproximam e afastam. A tabela abaixo traz os mesmos números.' });
  const gl = tela.getContext('webgl2', { antialias: true, alpha: false });
  if (!gl) return null;
  const b = await abrirBase(), nomes = h('div', { class: 'nomes3d', 'aria-hidden': 'true' }), quadro = h('div', { class: 'cena3d' }, tela, nomes), CORES = { agua: corDoCSS('--agua'), vertida: corDoCSS('--vertida'), vidro: corDoCSS('--agua'), foco: corDoCSS('--destaque') };
  // As linhas mudam com o chão: claras com borda escura sobre a imagem de satélite, escuras com borda branca sobre o relevo claro.
  const FUNDO = { satelite: [0.1, 0.22, 0.31], relevo: [1, 1, 1] }, NEVOA = [0.95, 0.965, 0.98], TRACOS = { satelite: { uf: [1, 1, 1, 0.34], rio: [0.55, 0.78, 0.96, 0.5], divisa: [1, 1, 1], borda: [0.1, 0.16, 0.13], quieta: [0.62, 0.68, 0.66] }, relevo: { uf: [...corDoCSS('--tinta3'), 0.5], rio: [0.42, 0.65, 0.92, 0.75], divisa: corDoCSS('--tinta'), borda: [1, 1, 1], quieta: [0.62, 0.67, 0.73] } };
  const [sul, norte, oeste, leste] = b.area, area = [X(oeste), X(leste), Y(sul), Y(norte)], pobre = matchMedia('(max-width: 760px)').matches, MALHA = pobre ? 300 : 520;
  const chao = programa(gl, CHAO), coluna = programa(gl, COLUNA), linha = programa(gl, LINHA);

  // Texturas e malhas
  const textura = (img, i, fina) => { gl.activeTexture(gl.TEXTURE0 + i); gl.bindTexture(gl.TEXTURE_2D, gl.createTexture()); gl.pixelStorei(gl.UNPACK_COLORSPACE_CONVERSION_WEBGL, gl.NONE); gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGB8, gl.RGB, gl.UNSIGNED_BYTE, img);
    for (const [k, v] of [[gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE], [gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE], [gl.TEXTURE_MAG_FILTER, gl.LINEAR], [gl.TEXTURE_MIN_FILTER, fina ? gl.LINEAR_MIPMAP_LINEAR : gl.LINEAR]]) gl.texParameteri(gl.TEXTURE_2D, k, v);
    if (fina) { gl.generateMipmap(gl.TEXTURE_2D); const e = gl.getExtension('EXT_texture_filter_anisotropic'); if (e) gl.texParameterf(gl.TEXTURE_2D, e.TEXTURE_MAX_ANISOTROPY_EXT, Math.min(8, gl.getParameter(e.MAX_TEXTURE_MAX_ANISOTROPY_EXT))); } return gl.getParameter(gl.TEXTURE_BINDING_2D); };
  const roupas = {}, vazia = (i) => { gl.activeTexture(gl.TEXTURE0 + i); gl.bindTexture(gl.TEXTURE_2D, gl.createTexture()); gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGB8, 1, 1, 0, gl.RGB, gl.UNSIGNED_BYTE, new Uint8Array(3)); };
  textura(b.altura, 0); roupas[roupa] = textura(await b.chao(roupa), 1, true); vazia(2); vazia(3);
  const pano = h('canvas', { width: pobre ? 1024 : 2048, height: pobre ? 1024 : 2048 }), tPano = gl.createTexture();
  /** O que é o quê no chão: no vermelho, a terra dos países vizinhos; no verde, as bacias escolhidas. */
  function recortar() {
    const c = pano.getContext('2d'), l = pano.width, cabe = (aneis, cor) => { c.fillStyle = cor; c.beginPath(); for (const a of aneis) a.forEach(([lon, lat], i) => c[i ? 'lineTo' : 'moveTo'](((lon - oeste) / (leste - oeste)) * l, ((norte - lat) / (norte - sul)) * l)); c.fill(); };
    c.globalCompositeOperation = 'source-over'; c.fillStyle = '#000'; c.fillRect(0, 0, l, l); c.globalCompositeOperation = 'lighter'; cabe(b.vizinhos, '#f00'); cabe(b.bacias.filter((x) => acesas().has(x.id)).flatMap((x) => x.aneis), '#0f0');
    gl.activeTexture(gl.TEXTURE4); gl.bindTexture(gl.TEXTURE_2D, tPano); gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGB8, gl.RGB, gl.UNSIGNED_BYTE, pano);
    for (const [k, v] of [[gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE], [gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE], [gl.TEXTURE_MIN_FILTER, gl.LINEAR], [gl.TEXTURE_MAG_FILTER, gl.LINEAR]]) gl.texParameteri(gl.TEXTURE_2D, k, v);
  }

  // Os quadros de perto. Na textura cabem LADO por LADO deles, em volta do ponto que a câmera olha, e cada um tem lugar certo nela: quem sai da vizinhança cede o lugar a quem entra.
  const { lados, ponto, tem } = b.perto, LADO = Math.min(pobre ? 4 : 8, Math.floor(gl.getParameter(gl.MAX_TEXTURE_SIZE) / ponto)), GRAU = (leste - oeste) / lados, daImagem = 2560 / (leste - oeste); // pontos por grau da imagem do país inteiro
  const lugares = Array.from({ length: LADO * LADO }, () => ({ id: null, desde: 0 })), brilho = new Uint8Array(LADO * LADO), aCaminho = new Set(), semVolta = new Set(), pincel = h('canvas', { width: ponto / 2, height: ponto / 2 }).getContext('2d', { willReadFrequently: true });
  let janela = null;
  const lugarDe = (l, c) => (janela && l >= janela[1] && l < janela[1] + LADO && c >= janela[0] && c < janela[0] + LADO ? (l % LADO) * LADO + (c % LADO) : -1);
  async function buscar(l, c) {
    const id = `${l}-${c}`; aCaminho.add(id);
    try {
      const r = await fetch(`mapa/perto/${id}.webp`); if (!r.ok) throw new Error(`Não abri o quadro ${id}.`);
      const foto = await createImageBitmap(await r.blob()), k = lugarDe(l, c); if (!vivo || k < 0) return;
      gl.activeTexture(gl.TEXTURE2); gl.pixelStorei(gl.UNPACK_COLORSPACE_CONVERSION_WEBGL, gl.NONE); gl.texSubImage2D(gl.TEXTURE_2D, 0, (c % LADO) * ponto, (l % LADO) * ponto, gl.RGB, gl.UNSIGNED_BYTE, foto);
      for (const n of [1, 2]) { const m = ponto >> n; pincel.drawImage(foto, 0, 0, m, m); gl.texSubImage2D(gl.TEXTURE_2D, n, (c % LADO) * m, (l % LADO) * m, gl.RGB, gl.UNSIGNED_BYTE, pincel.getImageData(0, 0, m, m)); }
      foto.close(); lugares[k] = { id, desde: performance.now() };
    } catch (e) { console.warn(e); semVolta.add(id); } finally { aCaminho.delete(id); pedir(); } // sem ele, fica a imagem do país inteiro
  }
  /** Pede os quadros que a tela mostra de perto o bastante para a imagem do país inteiro parecer borrada, começando pelo meio. */
  function procurar(agora) {
    const px = (alto / (2 * CAMPO)) * porPonto(), falta = daImagem * 1.15;
    if (roupa !== 'satelite' || LADO < 2) return;
    if (px / cam.d > falta) {
      if (!janela) {
        gl.activeTexture(gl.TEXTURE2); gl.bindTexture(gl.TEXTURE_2D, gl.createTexture()); gl.texStorage2D(gl.TEXTURE_2D, 3, gl.RGB8, LADO * ponto, LADO * ponto); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR); const e = gl.getExtension('EXT_texture_filter_anisotropic'); if (e) gl.texParameterf(gl.TEXTURE_2D, e.TEXTURE_MAX_ANISOTROPY_EXT, 4);
        gl.activeTexture(gl.TEXTURE3); gl.bindTexture(gl.TEXTURE_2D, gl.createTexture()); for (const k of [gl.TEXTURE_MIN_FILTER, gl.TEXTURE_MAG_FILTER]) gl.texParameteri(gl.TEXTURE_2D, k, gl.NEAREST);
      }
      const cx = (cam.x / ENCOLHE + OESTE - oeste) / GRAU, cy = (norte - cam.y - SUL) / GRAU, e = eixos(), querem = [];
      janela = [cx, cy].map((v) => limitar(Math.round(v - LADO / 2), 0, lados - LADO));
      for (let l = janela[1]; l < janela[1] + LADO; l++) for (let c = janela[0]; c < janela[0] + LADO; c++) {
        const k = lugarDe(l, c), id = `${l}-${c}`; if (lugares[k].id === id) continue;
        lugares[k].id = null; if (tem[l][c] !== '1' || aCaminho.has(id) || semVolta.has(id)) continue;
        const p = projetar(X(oeste + (c + 0.5) * GRAU), Y(norte - (l + 0.5) * GRAU), 0, e), r = (GRAU * 0.8 * alto) / (2 * CAMPO * p.w); // meia diagonal do quadro na tela
        if (p.w > 0 && px / p.w > falta && p.x > -r && p.x < larg + r && p.y > -r && p.y < alto + r) querem.push([Math.hypot(c + 0.5 - cx, l + 0.5 - cy), l, c]);
      }
      for (const [, l, c] of querem.sort((x, y) => x[0] - y[0]).slice(0, Math.max(0, 6 - aCaminho.size))) buscar(l, c);
    }
    if (!janela) return;
    let muda = false, chegando = false;
    lugares.forEach((q, k) => { const v = q.id ? (quieto.matches ? 255 : Math.round(255 * limitar((agora - q.desde) / 280, 0, 1))) : 0; if (v !== brilho[k]) { brilho[k] = v; muda = true; } if (q.id && v < 255) chegando = true; });
    if (muda) { gl.activeTexture(gl.TEXTURE3); gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1); gl.texImage2D(gl.TEXTURE_2D, 0, gl.R8, LADO, LADO, 0, gl.RED, gl.UNSIGNED_BYTE, brilho); gl.pixelStorei(gl.UNPACK_ALIGNMENT, 4); }
    if (chegando) pedir();
  }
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
  const fundo = feixe(), contornos = feixe(), correntes = feixe(), anel = feixe(), noChao = (p) => p.map(([lon, lat]) => [X(lon), Y(lat)]), divisas = b.divisas.map(noChao);
  function riscarFundo() {
    const { uf, rio } = TRACOS[roupa], l = [];
    for (const p of b.ufs) trechos(l, noChao(p), 0.9, uf.slice(0, 3), uf[3], 0.09);
    for (const [peso, p] of b.rios) trechos(l, noChao(p), limitar(0.5 + peso * 0.9, 0.7, 2), rio.slice(0, 3), rio[3], 0.12);
    fundo.encher(l);
  }
  /** As divisas das bacias, com borda para aparecerem em qualquer chão. As das escolhidas vão mais grossas, e as outras quase somem. */
  function riscarBacias() {
    const q = TRACOS[roupa], quais = acesas(), l = [], ativas = new Set(b.bacias.filter((x) => quais.has(x.id)).flatMap((x) => [...x.arcos])), riscar = (larg, cor, vale = () => true) => divisas.forEach((p, n) => { if (vale(n)) trechos(l, p, larg, cor, 1, 0.1); });
    if (quais.size) { riscar(0.8, q.quieta, (n) => !ativas.has(n)); riscar(3.6, q.borda, (n) => ativas.has(n)); riscar(1.8, q.divisa, (n) => ativas.has(n)); } else { riscar(2.6, q.borda); riscar(1.2, q.divisa); }
    contornos.encher(l);
  }

  // ---- câmera: o ponto do chão que ela olha, a distância, o giro e a inclinação
  const cam = { x: 0, y: 0, d: LONGE, giro: 0, inclina: 0.75 }, onde = usinas.map((u) => ({ x: X(u.lon), y: Y(u.lat), z: b.em(u.lon, u.lat) }));
  let resto = [0, 0], larg = 0, alto = 0, formas = formasDe(), mudou = 0, voo = null, escolhida = null, pedido = 0, vivo = true, visivel = true, comCorrente = false, espera = 0, lentos = 0, ultimo = 0; const inicio = performance.now();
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
  const passou = ([de, para], agora) => de + (para - de) * suave(quieto.matches ? 1 : limitar((agora - mudou) / 650, 0, 1));
  const topoDe = (i, d) => onde[i].z * exagero(d) + Math.max(formas[i].topo, formas[i].vidro || 0) * escala(d);

  function gravar(antes) {
    formas.forEach((f, i) => {
      const { x, y } = onde[i];
      [[f.raio, 0, f.meio, f.tom || CORES.agua, 1], [f.topo > f.meio + 1e-4 ? f.raio : 0, f.meio, f.topo, CORES.vertida, 1], [f.vidro ? f.raio * 1.05 : 0, 0, f.vidro || 0, CORES.vidro, 1]].forEach(([r0, z0, z1, c, a], k) => {
        const r = f.fora ? 0 : r0, o = (k * N + i) * POR, era = antes ? [dadosDasColunas[o + 5], dadosDasColunas[o + 6], dadosDasColunas[o + 7]] : [r, z0, z0]; // na primeira vez, sobe do chão
        dadosDasColunas.set([x, y, ...era, r, z0, z1, ...c, a], o);
      });
    });
    gl.bindBuffer(gl.ARRAY_BUFFER, bColunas); gl.bufferSubData(gl.ARRAY_BUFFER, 0, dadosDasColunas);
    const l = [], lista = ligacoes();
    for (const q of lista) trechos(l, noChao([q.de, q.para]), q.larg, q.laranja ? CORES.vertida : CORES.agua, 0.95, 0.1);
    correntes.encher(l); comCorrente = lista.length > 0;
    // O resto do mapa só fica claro quando todas as bacias escolhidas têm contorno. Ao desmarcar, o recorte de antes fica até o claro sumir.
    const quais = acesas(), claro = quais.size && [...quais].every((q) => b.bacias.some((x) => x.id === q)) ? 1 : 0;
    quadro.classList.toggle('claro', Boolean(claro)); resto = [antes ? passou(resto, performance.now()) : claro, claro]; if (quais.size || !antes) recortar();
    riscarBacias(); mudou = performance.now(); marcar(); pedir();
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
    gl.viewport(0, 0, Math.round(l * k), Math.round(a * k));
    // O que passa da borda do mapa tem a cor do mar fundo, e clareia junto com o resto quando há bacias escolhidas.
    const claro = passou(resto, agora), mar = FUNDO[roupa], cinza = 0.3 * mar[0] + 0.59 * mar[1] + 0.11 * mar[2]; gl.clearColor(...mar.map((v, i) => v + (cinza * 0.3 + NEVOA[i] * 0.7 - v) * (roupa === 'satelite' ? claro : 0)), 1); gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT); gl.enable(gl.DEPTH_TEST); gl.disable(gl.BLEND); gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
    const comum = (p) => { p.usar(); p.m('vp', M); p.i('altura', 0); p.f('area', ...area); p.f('exagero', exagero()); };
    gl.activeTexture(gl.TEXTURE1); gl.bindTexture(gl.TEXTURE_2D, roupas[roupa]);
    comum(chao); [['cor', 1], ['perto', 2], ['chegou', 3], ['onde', 4], ['malha', MALHA]].forEach((q) => chao.i(...q)); chao.f('fundo', ...mar); chao.f('nevoa', ...NEVOA); chao.f('janela', lados, roupa === 'satelite' && janela ? LADO : 0, ...(janela || [0, 0])); chao.f('vizinhos', roupa === 'satelite' ? 0.62 : 0); chao.f('resto', claro); gl.bindVertexArray(vChao); gl.drawElements(gl.TRIANGLES, indices.length, gl.UNSIGNED_INT, 0);
    comum(linha); linha.f('tela', l / 2, a / 2); linha.f('sobe', 0.004 * (cam.d / LONGE)); linha.f('traco', 0); gl.enable(gl.BLEND); gl.depthMask(false); linha.f('engrossa', 1); fundo.desenhar(); linha.f('engrossa', limitar((26 / cam.d) ** 0.5, 0.7, 1.25) * (l < 600 ? 0.8 : 1)); contornos.desenhar(); linha.f('engrossa', 1); anel.desenhar();
    linha.f('traco', 2.1 / escala()); linha.f('tempo', quieto.matches ? 0 : ((agora - inicio) / 900) % 1); correntes.desenhar(); gl.depthMask(true); gl.disable(gl.BLEND);
    comum(coluna); coluna.f('escala', escala()); coluna.f('t', suave(t)); coluna.f('olho', ...e.olho); coluna.f('vidro', 0); gl.bindVertexArray(vColunas); gl.drawArraysInstanced(gl.TRIANGLES, 0, forma.length / 6, 2 * N);
    if (formas.some((f) => f.vidro)) { // o vidro vem depois do que está dentro dele
      gl.bindBuffer(gl.ARRAY_BUFFER, bColunas); const deslocar = (n) => { let x = n * N * POR; for (const [lugar, q] of [[2, 2], [3, 3], [4, 3], [5, 4]]) { gl.vertexAttribPointer(lugar, q, gl.FLOAT, false, POR * 4, x * 4); x += q; } };
      deslocar(2); coluna.f('vidro', 1); gl.enable(gl.BLEND); gl.depthMask(false); gl.drawArraysInstanced(gl.TRIANGLES, 0, forma.length / 6, N); gl.depthMask(true); gl.disable(gl.BLEND); deslocar(0);
    }
    gl.bindVertexArray(null);
    return t;
  }

  /** Os nomes que cabem sem encostar uns nos outros, dos maiores para os menores. A escolhida entra sempre. Com bacias escolhidas há menos usinas, e o nome sem lugar junto da coluna sobe, com um fio até ela. */
  function legiveis(l, a, medir, ocupado = []) {
    const e = eixos(), postos = [...ocupado], livre = (r) => !postos.some((p) => r[0] < p[2] && r[2] > p[0] && r[1] < p[3] && r[3] > p[1]), saida = [], quais = acesas(), teto = limitar(Math.round((l / 62) * (LONGE / cam.d) ** 0.55), quais.size ? 12 : 6, 46);
    const ordem = formas.map((f, i) => i).filter((i) => !formas[i].fora && (formas[i].peso > 0 || cam.d < 16)).sort((i, j) => (usinas[j].id === escolhida) - (usinas[i].id === escolhida) || formas[j].peso - formas[i].peso);
    // As colunas maiores são o assunto do mapa: o nome de outra usina não pode ficar em cima delas.
    const obstaculos = formas.map((f, i) => i).filter((i) => formas[i].peso > 0 && !formas[i].fora).sort((i, j) => formas[j].peso - formas[i].peso).slice(0, 16).map((i) => {
      const o = onde[i], p = projetar(o.x, o.y, o.z * exagero(), e, l, a), q = projetar(o.x, o.y, topoDe(i), e, l, a), r = ((formas[i].raio * escala()) / (2 * CAMPO * p.w)) * a; return [i, p.x - r, q.y - 1, p.x + r, p.y + r * 0.5];
    }), cobre = (r, i) => obstaculos.some(([k, x0, y0, x1, y1]) => k !== i && r[0] < x1 && r[2] > x0 && r[1] < y1 && r[3] > y0);
    for (const i of ordem) {
      if (saida.length >= teto) break;
      const p = projetar(onde[i].x, onde[i].y, topoDe(i), e, l, a), [w, alt] = medir(usinas[i].nome, formas[i].texto), ao_lado = ((formas[i].raio * escala()) / (2 * CAMPO * p.w)) * a + w / 2 + 5;
      if (p.w <= 0 || p.x < 0 || p.x > l || p.y < 0 || p.y > a) continue;
      // Em cima da coluna; de perto, também ao lado dela; e, com um fio, mais acima.
      for (const [meio, y, fio] of [[p.x, p.y - alt - 5, 0], ...(cam.d < 30 || quais.size ? [[p.x + ao_lado, p.y - 3, 0], [p.x - ao_lado, p.y - 3, 0]] : []), ...(quais.size ? [1, 2, 3, 4, 5].map((n) => [p.x, p.y - alt - 5 - n * 18, n * 18]) : [])]) {
        const x = limitar(meio, w / 2 + 3, l - w / 2 - 3), r = [x - w / 2, y, x + w / 2, y + alt], linha = [p.x - 2, y + alt, p.x + 2, p.y - 4];
        if (r[1] < 2 || r[3] > a - 2 || !livre(r) || (usinas[i].id !== escolhida && cobre(r, i)) || (fio && (Math.abs(x - p.x) > w / 2 - 6 || !livre(linha)))) continue;
        postos.push([r[0] - 3, r[1] - 2, r[2] + 3, r[3] + 2]); if (fio) postos.push(linha); saida.push({ i, x, y, w, alt, fio, pe: p.x });
        break;
      }
    }
    const bacias = [];
    for (const q of [...b.bacias].sort((m, n) => quais.has(n.id) - quais.has(m.id))) { // as que não foram escolhidas ainda dão o nome, mais fraco: um clique as soma
      const p = projetar(X(q.miolo[0]), Y(q.miolo[1]), b.em(...q.miolo) * exagero(), e, l, a), w = medirBacia(q.nome), caixa = (y) => [p.x - w / 2, y - 8, p.x + w / 2, y + 8];
      const y = p.w > 0 ? [0, 17, -17, 34, -34].map((k) => p.y + k).find((v) => { const r = caixa(v); return r[0] > 2 && r[2] < l - 2 && r[1] > 2 && r[3] < a - 2 && livre(r) && !cobre(r, -1); }) : null;
      if (y != null) { postos.push(caixa(y)); bacias.push({ id: q.id, nome: q.nome, x: p.x, y, w, quieta: quais.size > 0 && !quais.has(q.id) }); }
    }
    const ufs = [];
    for (const [uf, [lon, lat]] of Object.entries(ESTADOS)) { const p = projetar(X(lon), Y(lat), b.em(lon, lat) * exagero(), e, l, a), r = [p.x - 9, p.y - 7, p.x + 9, p.y + 7]; if (p.w > 0 && r[0] > 2 && r[2] < l - 2 && r[1] > 2 && r[3] < a - 2 && livre(r)) ufs.push({ uf, x: p.x, y: p.y }); }
    return { saida, bacias, ufs };
  }
  const pena = document.createElement('canvas').getContext('2d'), medidas = new Map();
  const medir = (nome, texto) => { const k = `${nome}|${texto}`; if (!medidas.has(k)) { pena.font = '650 12px system-ui, "Segoe UI", sans-serif'; const a = pena.measureText(nome).width; pena.font = '11px system-ui, "Segoe UI", sans-serif'; medidas.set(k, [Math.max(a, pena.measureText(texto).width) + 10, 30]); } return medidas.get(k); };
  const medirBacia = (nome) => { if (!medidas.has(nome)) { pena.font = 'italic 600 12px system-ui, "Segoe UI", sans-serif'; medidas.set(nome, pena.measureText(nome).width + nome.length * 0.5 + 8); } return medidas.get(nome); };
  const etiquetas = new Map(), siglas = new Map(), titulos = new Map(); let letreiros = [];
  function nomear() {
    const { saida, bacias, ufs } = legiveis(larg, alto, medir, larg > 600 ? [[larg - 54, 0, larg, 250], [0, alto - 52, 190, alto]] : []);
    for (const [quais, ficam] of [[etiquetas, saida.map((q) => usinas[q.i].id)], [siglas, ufs.map((q) => q.uf)], [titulos, bacias.map((q) => q.id)]]) { const sim = new Set(ficam); for (const [k, el] of quais) if (!sim.has(k)) { el.remove(); quais.delete(k); } }
    for (const q of saida) {
      const u = usinas[q.i]; let el = etiquetas.get(u.id);
      if (!el) { el = h('div', { class: 'nome3d' }, h('b', {}, u.nome), h('span')); etiquetas.set(u.id, el); nomes.append(el); }
      el.lastChild.textContent = formas[q.i].texto; el.classList.toggle('escolhida', u.id === escolhida); el.style.transform = `translate(${(q.x - q.w / 2).toFixed(1)}px, ${q.y.toFixed(1)}px)`; el.style.width = `${q.w}px`; el.style.setProperty('--fio', `${q.fio}px`); el.style.setProperty('--pe', `${(q.pe - q.x + q.w / 2).toFixed(1)}px`);
    }
    letreiros = bacias; for (const q of bacias) { let el = titulos.get(q.id); if (!el) { el = h('i', { class: 'bacia3d' }, q.nome); titulos.set(q.id, el); nomes.prepend(el); } el.classList.toggle('quieta', q.quieta); el.style.width = `${q.w}px`; el.style.transform = `translate(${(q.x - q.w / 2).toFixed(1)}px, ${(q.y - 8).toFixed(1)}px)`; }
    for (const q of ufs) { let el = siglas.get(q.uf); if (!el) { el = h('span', { class: 'uf3d' }, q.uf); siglas.set(q.uf, el); nomes.prepend(el); } el.style.transform = `translate(${(q.x - 9).toFixed(1)}px, ${(q.y - 8).toFixed(1)}px)`; }
  }
  function quadroAQuadro(agora) {
    pedido = 0;
    if (!vivo) return;
    if (!tela.isConnected) { encerrar(); return; }
    if (!larg) return;
    if (voo) { const t = limitar((agora - voo.inicio) / voo.dura, 0, 1), k = suave(t); for (const c of ['x', 'y', 'giro', 'inclina']) cam[c] = voo.de[c] + (voo.para[c] - voo.de[c]) * k; cam.d = Math.exp(Math.log(voo.de.d) + (Math.log(voo.para.d) - Math.log(voo.de.d)) * k) * (1 + voo.arco * Math.sin(Math.PI * t)); if (t >= 1) voo = null; marcar(); }
    procurar(agora); const t = pintar(larg, alto, porPonto(), agora); nomear();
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
  /** A câmera mais próxima de que se veem todas estas usinas e os pontos do chão em `cantos`, com folga para os nomes no alto. */
  function enquadrar(lista, { giro = 0, inclina = 0.72, cantos = [] } = {}, l = larg, a = alto) {
    const p = [...lista.map((i) => ({ ...onde[i], i })), ...cantos.map(([lon, lat]) => ({ x: X(lon), y: Y(lat), z: b.em(lon, lat) }))], xs = p.map((q) => q.x), ys = p.map((q) => q.y), c = { x: (Math.min(...xs) + Math.max(...xs)) / 2, y: (Math.min(...ys) + Math.max(...ys)) / 2, giro, inclina };
    const cabe = (d) => { let e; const caixa = () => { e = eixos({ ...c, d }); return p.flatMap((q) => [projetar(q.x, q.y, q.z * exagero(d), e, l, a), ...(q.i == null ? [] : [projetar(q.x, q.y, topoDe(q.i, d), e, l, a)])]); };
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
      if (f.fora) return;
      const p = projetar(onde[i].x, onde[i].y, onde[i].z * exagero(), e), t = projetar(onde[i].x, onde[i].y, topoDe(i), e), r = Math.max(folga, ((f.raio * escala()) / (2 * CAMPO * p.w)) * alto + 2);
      const v = [t.x - p.x, t.y - p.y], c = v[0] ** 2 + v[1] ** 2, k = c ? limitar(((px - p.x) * v[0] + (py - p.y) * v[1]) / c, 0, 1) : 0, longe = Math.hypot(px - p.x - v[0] * k, py - p.y - v[1] * k);
      if (p.w > 0 && longe <= r && (!melhor || longe / r - (melhor.w - p.w) * 0.02 < melhor.longe)) melhor = { i, longe: longe / r, w: p.w };
    });
    return melhor ? melhor.i : -1;
  }
  const noLetreiro = (px, py, folga) => letreiros.find((q) => Math.abs(px - q.x) < q.w / 2 + folga && Math.abs(py - q.y) < 8 + folga);
  const arrastar = (de, para) => { const a = tocar(...de), c = tocar(...para); cam.x += a[0] - c[0]; cam.y += a[1] - c[1]; }, rodar = (dx, dy) => { cam.giro += dx * 0.006; cam.inclina -= dy * 0.005; };
  function aproximar(k, px = larg / 2, py = alto / 2) { const p = tocar(px, py), d = limitar(cam.d * k, 3.2, 90), q = d / cam.d; cam.x = p[0] + (cam.x - p[0]) * q; cam.y = p[1] + (cam.y - p[1]) * q; cam.d = d; }
  const mexeu = () => { voo = null; conter(); marcar(); pedir(); };
  tela.addEventListener('pointerdown', (e) => { ativo = true; andou = 0; dedos.set(e.pointerId, local(e)); tela.setPointerCapture(e.pointerId); aoPassar(null); });
  tela.addEventListener('pointermove', (e) => {
    const p = local(e), era = dedos.get(e.pointerId);
    if (!era) { if (e.pointerType === 'mouse') { const i = achar(...p), q = i < 0 ? noLetreiro(...p, 1) : null; tela.style.cursor = i >= 0 || q ? 'pointer' : girar ? 'move' : 'grab'; aoPassar(i < 0 ? null : usinas[i], e.clientX, e.clientY, q?.id); } return; }
    andou += Math.hypot(p[0] - era[0], p[1] - era[1]);
    if (dedos.size === 1) { if (girar !== !!(e.buttons & 2 || e.ctrlKey || e.shiftKey)) rodar(p[0] - era[0], p[1] - era[1]); else arrastar(era, p); }
    else {
      const outro = [...dedos].find(([id]) => id !== e.pointerId)[1], v = [era[0] - outro[0], era[1] - outro[1]], q = [p[0] - outro[0], p[1] - outro[1]], meio = [(p[0] + outro[0]) / 2, (p[1] + outro[1]) / 2];
      arrastar([(era[0] + outro[0]) / 2, (era[1] + outro[1]) / 2], meio); aproximar(limitar(Math.hypot(...v) / Math.max(1, Math.hypot(...q)), 0.7, 1.4), ...meio); const g = Math.atan2(q[1], q[0]) - Math.atan2(v[1], v[0]); if (Math.abs(g) < 1) cam.giro += g;
    }
    dedos.set(e.pointerId, p); mexeu();
  });
  const soltar = (e) => { const p = dedos.get(e.pointerId); dedos.delete(e.pointerId); if (p && e.type === 'pointerup' && andou < 6 && !dedos.size) { const rato = e.pointerType === 'mouse', q = noLetreiro(...p, rato ? 1 : 5), i = achar(...p, rato || q ? 6 : 16); if (i >= 0) aoEscolher(usinas[i].id); else if (q) aoTocarBacia(q.id); } };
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
  const vestir = () => { quadro.classList.toggle('satelite', roupa === 'satelite'); riscarFundo(); };
  olheiro.observe(quadro); vigia.observe(tela); vestir(); gravar(false);

  return {
    el: quadro, gl, camera: () => ({ ...cam }),
    atualizar() { formas = formasDe(); gravar(true); },
    async vestir(qual) { const foto = await b.chao(qual); if (!vivo) return; roupas[qual] ??= textura(foto, 1, true); roupa = qual; vestir(); riscarBacias(); pedir(); },
    escolher(id) { escolhida = id; marcar(); pedir(); },
    irPara(id, d) { const i = usinas.findIndex((u) => u.id === id); if (i < 0) return; const para = { x: onde[i].x, y: onde[i].y, d: Math.min(cam.d, d || 9), inclina: Math.max(0.6, cam.inclina) }; if (primeira) casa = () => ({ ...cam, ...para, d: d || 9 }); else mover(para); },
    enquadrar(ids, vista) { const lista = ids ? usinas.map((u, i) => [u.id, i]).filter(([id]) => ids.has(id)).map(([, i]) => i) : usinas.map((_, i) => i); if (primeira) casa = () => enquadrar(lista, vista); else if (lista.length) mover(enquadrar(lista, vista)); },
    aproximar(k) { voo = null; mover({ d: limitar(cam.d * k, 3.2, 90) }, { dura: 300 }); },
    virar(g) { mover({ giro: cam.giro + g }, { dura: 350 }); }, inclinar(v) { mover({ inclina: v }, { dura: 500 }); },
    girando(v) { girar = v; }, naTela: (id) => { const i = usinas.findIndex((u) => u.id === id); return projetar(onde[i].x, onde[i].y, topoDe(i)); },
    /** A vista de agora em outro tamanho, com os nomes, para a imagem que se baixa. */
    desenhar(l) {
      const a = Math.round((l * alto) / larg), k = 2, era = [tela.width, tela.height]; tela.width = l * k; tela.height = a * k; pintar(l, a, k, mudou + 1e4);
      const { saida, bacias, ufs } = legiveis(l, a, medir), escura = { fill: 'var(--tinta2)', stroke: '#fff' }, letra = roupa === 'satelite' ? { fill: '#fff', stroke: '#1c2a22' } : escura, [de, ate] = comMapa(tela).map((v) => v * a), y0 = Math.max(0, Math.floor(Math.min(de, ...saida.map((q) => q.y - 8)))), y1 = Math.min(a, Math.ceil(Math.max(ate, ...saida.map((q) => q.y + q.alt + 8)))), corte = h('canvas', { width: l * k, height: (y1 - y0) * k });
      corte.getContext('2d').drawImage(tela, 0, -y0 * k); const foto = corte.toDataURL('image/jpeg', 0.93); for (const q of [...saida, ...bacias, ...ufs]) q.y -= y0;
      [tela.width, tela.height] = era; pintar(larg, alto, porPonto(), performance.now()); pedir();
      return s('svg', { viewBox: `0 0 ${l} ${y1 - y0}`, height: y1 - y0 }, s('image', { href: foto, width: l, height: y1 - y0 }), ufs.map((q) => s('text', { x: q.x, y: q.y + 4, 'text-anchor': 'middle', style: { ...letra, 'stroke-width': 2, 'paint-order': 'stroke' } }, q.uf)),
        bacias.map((q) => s('text', { x: q.x, y: q.y + 4, 'text-anchor': 'middle', style: { ...(q.quieta && resto[1] ? escura : letra), 'stroke-width': 3, 'paint-order': 'stroke', 'font-style': 'italic', 'font-weight': q.quieta ? 500 : 600, 'font-size': '12px' } }, q.nome)),
        saida.map((q) => [q.fio ? s('line', { x1: q.pe, x2: q.pe, y1: q.y + q.alt, y2: q.y + q.alt + q.fio, stroke: letra.fill }) : null, s('rect', { x: q.x - q.w / 2, y: q.y, width: q.w, height: q.alt, rx: 5, fill: 'var(--quadro)', opacity: 0.86 }), s('text', { x: q.x, y: q.y + 12, 'text-anchor': 'middle', class: 'rotulo forte' }, usinas[q.i].nome), s('text', { x: q.x, y: q.y + 25, 'text-anchor': 'middle', class: 'num' }, formas[q.i].texto)]));
    },
  };
}

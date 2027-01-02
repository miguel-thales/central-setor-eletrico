// Mapas de grade: células pintadas por classe, contornos e leitura por posição. Tudo em SVG, com as cores da folha de estilo.
import { h, s, dados, num, pe } from './nucleo.js';
import { area, cabecaDePainel, legenda, moldura, mostrarDica, esconderDica } from './graficos.js';

export const COPERNICUS = 'Contém informação modificada do Copernicus Climate Change Service; nem a Comissão Europeia nem o ECMWF respondem pelo uso feito aqui.';
export const AMERICA = { sul: -36, norte: 8, oeste: -82, leste: -33 };
export const OCEANOS = { sul: -50, norte: 50, oeste: 30, leste: 390 }; // Pacífico no centro
/** Área que entra em Anos de similaridade: Pacífico e Atlântico tropicais. */
export const AREA_PARECIDOS = { sul: -30, norte: 30, oeste: 120, leste: 380 };

const classes = (cores, limites, nomes) => ({ limites, itens: nomes.map((nome, i) => ({ nome, cor: `var(--${cores[i]})`, tinta: TINTAS[cores[i].slice(-1)] })) });
// Letra sobre a cor: os tons do meio pedem letra escura; os das pontas, clara.
const TINTAS = { 2: '#191919', 3: 'var(--tinta-inv)' }, SECO_UMIDO = ['seco3', 'seco2', 'seco1', 'div-0', 'umido1', 'umido2', 'umido3'];
export const CHUVA_MM = classes(SECO_UMIDO, [-100, -50, -20, 20, 50, 100], ['−100 mm ou menos', '−100 a −50', '−50 a −20', 'perto da média', '+20 a +50', '+50 a +100', '+100 mm ou mais']);
export const CHUVA_PCT = classes(SECO_UMIDO, [50, 75, 90, 110, 125, 150], ['até 50%', '50 a 75%', '75 a 90%', '90 a 110%', '110 a 125%', '125 a 150%', 'acima de 150%']);
// Chuva em mm, sem comparar com nada: do cinza, quase seco, ao azul mais forte.
const CHUVA = ['chuva0', 'chuva1', 'chuva2', 'chuva3', 'chuva4', 'chuva5'], azuis = (limites, nomes) => ({ limites, itens: nomes.map((nome, i) => ({ nome, cor: `var(--${CHUVA[i]})`, tinta: `var(--${CHUVA[i]}-t)` })) });
export const CHUVA_DIA = azuis([1, 5, 10, 20, 40], ['até 1 mm', '1 a 5', '5 a 10', '10 a 20', '20 a 40', '40 mm ou mais']);
export const CHUVA_SOMA = azuis([5, 25, 50, 100, 200], ['até 5 mm', '5 a 25', '25 a 50', '50 a 100', '100 a 200', '200 mm ou mais']);
/** O que já choveu: uma escala só para 24 horas e para 14 dias, para a cor dizer o mesmo nos quatro mapas. */
export const CHUVA_CAIU = { limites: [1, 5, 10, 25, 50, 100, 200], itens: ['até 1 mm', '1 a 5', '5 a 10', '10 a 25', '25 a 50', '50 a 100', '100 a 200', '200 mm ou mais'].map((nome, i) => ({ nome, cor: `var(--${i ? `caiu${i}` : 'chuva0'})`, tinta: i > 4 ? 'var(--tinta-inv)' : 'var(--tinta)' })) };
/** Previsto menos observado, por dias do período: quanto maior ele é, mais largas as classes. −20 redondo ganha cor como +20. */
const erro = (a, b, c) => classes(SECO_UMIDO, [1e-9 - c, 1e-9 - b, 1e-9 - a, a, b, c], [`−${c} mm ou menos`, `−${c} a −${b}`, `−${b} a −${a}`, 'perto do observado', `+${a} a +${b}`, `+${b} a +${c}`, `+${c} mm ou mais`]);
export const CHUVA_ERRO = { 1: erro(5, 10, 20), 3: erro(10, 25, 50), 7: erro(20, 50, 100), 14: erro(20, 50, 100) };
export const MAR = classes(['div-pos3', 'div-pos2', 'div-pos1', 'div-0', 'div-neg1', 'div-neg2', 'div-neg3', 'quente4'], [-2, -1, -0.5, 0.5, 1, 2, 3.5],
  ['−2 °C ou menos', '−2 a −1', '−1 a −0,5', 'perto da média', '+0,5 a +1', '+1 a +2', '+2 a +3,5', '+3,5 °C ou mais']);
const FRIO_QUENTE = ['div-pos3', 'div-pos2', 'div-pos1', 'div-0', 'div-neg1', 'div-neg2', 'div-neg3', 'quente4'];
export const TEMPERATURA = classes(FRIO_QUENTE, [12, 16, 20, 24, 28, 32, 36], ['até 12 °C', '12 a 16', '16 a 20', '20 a 24', '24 a 28', '28 a 32', '32 a 36', '36 °C ou mais']);
export const DESVIO_DIAS = classes(FRIO_QUENTE, [-4, -2, -1, 1, 2, 4, 6], ['−4 °C ou menos', '−4 a −2', '−2 a −1', 'perto da média', '+1 a +2', '+2 a +4', '+4 a +6', '+6 °C ou mais']);
export const DESVIO_MESES = classes(FRIO_QUENTE, [-1.5, -1, -0.5, 0.5, 1, 1.5, 2.5], ['−1,5 °C ou menos', '−1,5 a −1', '−1 a −0,5', 'perto da média', '+0,5 a +1', '+1 a +1,5', '+1,5 a +2,5', '+2,5 °C ou mais']);
/** Classe de um valor: a do primeiro limite que ele não passa. */
export const classeDe = (c, v) => { const i = c.limites.findIndex((l) => v < l); return i < 0 ? c.limites.length : i; };

// ---------------------------------------------------------------- campos

/** Um campo vindo da central: um inteiro de 8 bits por mês e célula, vezes q. -128 é falta. */
export function abrir(t) {
  const texto = atob(t.b64), bruto = new Int8Array(texto.length), n = t.celulas.length;
  for (let i = 0; i < texto.length; i++) bruto[i] = texto.charCodeAt(i);
  const [lat0, dlat, , lon0, dlon, nlon] = t.grade, ini = +t.inicio.slice(0, 4) * 12 + +t.inicio.slice(5, 7) - 1;
  const indice = new Map(t.celulas.map((c, i) => [c, i]));
  return {
    n, meses: t.n, inicio: ini, dlat: Math.abs(dlat), dlon,
    lat: (i) => lat0 + dlat * Math.floor(t.celulas[i] / nlon), lon: (i) => lon0 + dlon * (t.celulas[i] % nlon),
    /** Célula em uma posição, ou undefined onde não há dado. A longitude dá a volta no mundo; a grade, nem sempre. */
    em: (lat, lon) => {
      const j = Math.round(((((lon - lon0 + dlon / 2) % 360) + 360) % 360) / dlon - 0.5);
      return j < nlon ? indice.get(Math.round((lat - lat0) / dlat) * nlon + j) : undefined;
    },
    /** `mes` em meses desde o ano 0. */
    tem: (mes) => mes >= ini && mes < ini + t.n,
    valor: (mes, i) => { const b = bruto[(mes - ini) * n + i]; return b === -128 ? null : b * t.q; },
  };
}
export const mesDe = (texto) => +texto.slice(0, 4) * 12 + +texto.slice(5, 7) - 1; // "2026-11" em meses desde o ano 0
export const textoDe = (mes) => `${Math.floor(mes / 12)}-${String((mes % 12) + 1).padStart(2, '0')}`;
export const diasDe = (mes) => new Date(Date.UTC(Math.floor(mes / 12), (mes % 12) + 1, 0)).getUTCDate();

/** Média dos meses dados em cada célula. Falta um mês, falta a célula. `fator(mes)` multiplica cada mês. */
export function media(campo, meses, fator = () => 1) {
  return Array.from({ length: campo.n }, (_, i) => {
    let soma = 0;
    for (const m of meses) { const v = campo.tem(m) ? campo.valor(m, i) : null; if (v == null) return null; soma += v * fator(m); }
    return soma / meses.length;
  });
}

// ---------------------------------------------------------------- correlação

const semTendencia = (v, t) => {
  const n = v.length, mv = v.reduce((a, b) => a + b, 0) / n, mt = t.reduce((a, b) => a + b, 0) / n;
  let c = 0, q = 0;
  for (let i = 0; i < n; i++) { c += (t[i] - mt) * v[i]; q += (t[i] - mt) ** 2; }
  return v.map((x, i) => x - mv - ((t[i] - mt) * c) / q);
};
/** Correlação que só 5% dos sorteios passariam com n anos, já descontada a tendência. A mesma conta de indices.py. */
export function limiteDoAcaso(n) {
  const gl = n - 3, z = 1.959964, t = z + (z ** 3 + z) / (4 * gl) + (5 * z ** 5 + 16 * z ** 3 + 3 * z) / (96 * gl ** 2);
  return t / Math.sqrt(gl + t * t);
}
/** Correlação entre anos de `x` (um valor por ano) com cada célula de `campo` na média dos `meses(ano)`. */
export function correlacao(campo, x, meses) {
  const anos = x.map((_, a) => a).filter((a) => x[a] != null && meses(a).every(campo.tem)), r = new Array(campo.n).fill(null);
  if (anos.length < 20) return { r, anos: anos.length, limite: null };
  const alvo = semTendencia(anos.map((a) => x[a]), anos), qa = Math.sqrt(alvo.reduce((s2, v) => s2 + v * v, 0)), quando = anos.map(meses);
  for (let i = 0; i < campo.n; i++) {
    const v = quando.map((ms) => { let soma = 0; for (const m of ms) { const k = campo.valor(m, i); if (k == null) return null; soma += k; } return soma / ms.length; });
    if (v.includes(null)) continue;
    const y = semTendencia(v, anos);
    let c = 0, q = 0;
    for (let k = 0; k < y.length; k++) { c += y[k] * alvo[k]; q += y[k] * y[k]; }
    if (q > 1e-9) r[i] = c / (qa * Math.sqrt(q));
  }
  return { r, anos: anos.length, limite: limiteDoAcaso(anos.length) };
}

/**
 * Média dos `meses` (os do ano de referência) em cada célula, em cada ano, como diferença para a reta de tendência da célula.
 * Devolve uma função: quantos anos para trás -> um valor por célula. É o mapa que a central compara em Anos de similaridade.
 */
export function semAquecimento(campo, meses) {
  const anos = [];
  for (let k = 0; meses.every((m) => campo.tem(m - 12 * k)); k++) anos.push(k);
  const celulas = Array.from({ length: campo.n }, (_, i) => {
    const v = anos.map((k) => { let soma = 0; for (const m of meses) { const x = campo.valor(m - 12 * k, i); if (x == null) return null; soma += x; } return soma / meses.length; });
    return v.includes(null) ? null : semTendencia(v, anos);
  });
  return (k) => celulas.map((v) => v?.[k] ?? null);
}

// ---------------------------------------------------------------- as bacias inteiras

export const lerJson = (u) => fetch(u).then((r) => { if (!r.ok) throw new Error(`Não abri ${u}.`); return r.json(); });
/** Os traços vêm como o primeiro ponto e o passo de cada um para o seguinte, em centésimos ou milésimos de grau. */
export const abrirTraco = (t, por) => { let x = 0, y = 0; const p = []; for (let i = 0; i < t.length; i += 2) p.push([(x += t[i]) / por, (y += t[i + 1]) / por]); return p; };
let inteiras = null;
/** As 13 bacias da nascente à foz. `divisas` são os traços, e cada bacia diz de quais ela é feita (`arcos`) e dá as voltas fechadas (`aneis`). `vizinhos` é a terra fora do Brasil. */
export const abrirBacias = () => (inteiras ??= lerJson('mapa/bacias.json').then((b) => {
  const divisas = b.arcos.map((t) => abrirTraco(t, 1000)), volta = (v) => v.flatMap((n) => (n >= 0 ? divisas[n] : [...divisas[~n]].reverse()).slice(1));
  return { divisas, vizinhos: b.vizinhos.map((t) => abrirTraco(t, 1000)), bacias: b.bacias.map((x) => ({ ...x, aneis: x.voltas.map(volta), arcos: new Set(x.voltas.flat().map((n) => (n >= 0 ? n : ~n))) })) };
}).catch((e) => { inteiras = null; throw e; }));
/** Os contornos da rota mapa/contornos com as bacias inteiras: os dela param nas últimas usinas, que é onde a média de chuva é medida. Num mapa pequeno basta um ponto a cada 0,05°. */
export async function contornosInteiros() {
  const [c, b] = await Promise.all([dados('mapa/contornos'), abrirBacias().catch(() => null)]);
  const ralo = (anel) => { let [a, o] = [Infinity, Infinity]; return anel.flatMap(([x, y]) => (Math.hypot(x - a, y - o) < 0.05 ? [] : [(a = x), (o = y)])); };
  return b ? { ...c, bacias: b.bacias.map((x) => ({ nome: x.nome, aneis: x.aneis.map(ralo) })) } : c;
}

// ---------------------------------------------------------------- desenho

let vezes = 0;
/** Se um ponto está dentro de um anel, dado como [x, y, x, y, …]. */
export const dentro = (x, y, anel) => {
  let d = false;
  for (let i = 0, j = anel.length - 2; i < anel.length; j = i, i += 2) {
    const [x1, y1, x2, y2] = [anel[i], anel[i + 1], anel[j], anel[j + 1]];
    if ((y1 > y) !== (y2 > y) && x < ((x2 - x1) * (y - y1)) / (y2 - y1) + x1) d = !d;
  }
  return d;
};
export const posicao = (lat, lon) => {
  const l = ((((lon + 180) % 360) + 360) % 360) - 180, a = Math.round(Math.abs(lat)), o = Math.round(Math.abs(l));
  return `${a}°${a ? (lat > 0 ? 'N' : 'S') : ''}, ${o}°${o && o !== 180 ? (l > 0 ? 'L' : 'O') : ''}`;
};

/**
 * op: { titulo, sub, fonte, nota, campo, valores (um por célula), cores: { limites, itens }, classe(v, i) quando a cor não sai só do valor,
 *   area: { sul, norte, oeste, leste }, contornos, estados (desenha), bacias (desenha e nomeia, com os estados), numeros: { id da bacia: valor escrito nela },
 *   moldura: área com borda, unidade, casas, sinal, extra(i), mini, semLegenda }
 */
export function mapa(op) {
  const { campo, valores, cores, area: a, contornos, casas = 1, unidade = '' } = op;
  const formato = (v) => (op.sinal === false || v <= 0 ? '' : '+') + num(v, casas), classe = op.classe || ((v) => classeDe(cores, v));
  const voltas = (lon) => { let l = lon; while (l < a.oeste) l += 360; while (l >= a.oeste + 360) l -= 360; return l; };
  const id = `mapa${++vezes}`;

  function desenhar(larg) {
    const k = larg / (a.leste - a.oeste), alto = (a.norte - a.sul) * k, rotulos = op.mini ? 0 : 16;
    const px = (lon) => (lon - a.oeste) * k, py = (lat) => (a.norte - lat) * k, f = (v) => (v + 1e-6).toFixed(1); // a soma desempata: a borda de duas células vizinhas arredonda igual, sem vão entre elas
    const svg = s('svg', { viewBox: `0 0 ${larg} ${Math.round(alto + rotulos)}`, height: Math.round(alto + rotulos), tabindex: 0, role: 'img', 'aria-label': `${op.titulo}. Use as setas para percorrer o mapa.` });
    svg.append(s('defs', {}, s('clipPath', { id }, s('rect', { width: larg, height: alto }))));
    const g = s('g', { 'clip-path': `url(#${id})` }, s('rect', { width: larg, height: alto, fill: 'var(--terra)' }));
    svg.append(g);

    // Células vizinhas da mesma classe viram um retângulo só.
    const partes = cores.itens.map(() => '');
    let ini = null;
    const fechar = () => { if (ini) partes[ini.c] += `M${f(ini.x)} ${f(ini.y)}H${f(ini.x + ini.w)}V${f(ini.y + campo.dlat * k)}H${f(ini.x)}Z`; ini = null; };
    for (let i = 0; i < campo.n; i++) {
      const v = valores[i];
      if (v == null) { fechar(); continue; }
      const c = classe(v, i), y = py(campo.lat(i) + campo.dlat / 2), x = px(voltas(campo.lon(i) + 0.001) - campo.dlon / 2);
      if (ini && ini.c === c && Math.abs(ini.y - y) < 0.01 && Math.abs(ini.x + ini.w - x) < 0.05) ini.w += campo.dlon * k;
      else { fechar(); ini = { c, x, y, w: campo.dlon * k }; }
    }
    fechar();
    partes.forEach((d, c) => { if (d) g.append(s('path', { d, fill: cores.itens[c].cor, 'shape-rendering': 'crispEdges' })); });

    const traco = (aneis) => aneis.map((anel) => {
      let d = '', antes = null;
      for (let i = 0; i < anel.length; i += 2) {
        const x = voltas(anel[i]);
        d += `${antes == null || Math.abs(x - antes) > 90 ? 'M' : 'L'}${f(px(x))} ${f(py(anel[i + 1]))}`; // o contorno que cruza a borda do mapa recomeça do outro lado
        antes = x;
      }
      return d;
    }).join('');
    if (contornos) {
      g.append(s('path', { d: traco(contornos.costa), fill: 'none', stroke: 'var(--costa)', 'stroke-width': op.bacias ? 1 : 0.8 }));
      if (op.estados || op.bacias) g.append(s('path', { d: traco(contornos.ufs), fill: 'none', stroke: op.estados ? 'var(--tinta)' : 'var(--costa)', 'stroke-width': op.estados ? 0.8 : 0.6, opacity: op.estados ? 0.5 : 0.8 }));
      if (op.bacias) {
        const d = traco(contornos.bacias.flatMap((b) => b.aneis)), fio = op.mini ? 1 : 1.3; // o claro por baixo separa a linha das cores escuras
        g.append(s('path', { d, fill: 'none', stroke: 'var(--quadro)', 'stroke-width': fio + 1.4, opacity: 0.6 }), s('path', { d, fill: 'none', stroke: 'var(--tinta)', 'stroke-width': fio }));
      }
      if (op.numeros) {
        const letra = 6.5 + larg / 70; // cresce menos que o mapa: quanto maior ele é, mais da bacia aparece em volta do número
        for (const b of contornos.bacias) if (b.numero && op.numeros[b.id] != null) g.append(s('text', { x: f(px(b.numero[0])), y: f(py(b.numero[1]) + letra * 0.35), 'text-anchor': 'middle', class: 'valor', style: { 'font-size': `${letra.toFixed(1)}px` } }, formato(op.numeros[b.id])));
      }
    }
    if (op.moldura) g.append(s('rect', { x: px(op.moldura.oeste), y: py(op.moldura.norte), width: (op.moldura.leste - op.moldura.oeste) * k, height: (op.moldura.norte - op.moldura.sul) * k, fill: 'none', stroke: 'var(--tinta)', 'stroke-width': 1.2, 'stroke-dasharray': '5 4' }));
    if (rotulos) {
      const passo = larg > 700 ? 30 : 60;
      for (let lon = Math.ceil(a.oeste / passo) * passo; lon <= a.leste; lon += passo) {
        const x = px(lon);
        if (x > 14 && x < larg - 14) svg.append(s('text', { x, y: alto + 12, 'text-anchor': 'middle', class: 'num' }, posicao(0, lon).split(', ')[1]));
      }
      for (const lat of [30, 0, -30]) if (lat < a.norte && lat > a.sul) svg.append(s('text', { x: 4, y: py(lat) + 4, class: 'num', stroke: 'var(--quadro)', 'stroke-width': 3, 'paint-order': 'stroke' }, posicao(lat, 0).split(', ')[0]));
    }
    const marca = s('rect', { width: campo.dlon * k, height: campo.dlat * k, fill: 'none', stroke: 'var(--tinta)', 'stroke-width': 2, visibility: 'hidden' });
    g.append(marca);

    let foco = null;
    const sair = () => { foco = null; marca.setAttribute('visibility', 'hidden'); esconderDica(); };
    const ler = (lat, lon, cx, cy) => {
      const i = campo.em(lat, lon);
      if (i === undefined || valores[i] == null) { if (cx != null) sair(); else { foco = [lat, lon]; } return; }
      foco = [campo.lat(i), lon];
      const x = px(voltas(campo.lon(i) + 0.001) - campo.dlon / 2), y = py(campo.lat(i) + campo.dlat / 2), r = svg.getBoundingClientRect();
      marca.setAttribute('x', x); marca.setAttribute('y', y); marca.setAttribute('visibility', 'visible');
      const l180 = ((((lon + 180) % 360) + 360) % 360) - 180, bacia = op.bacias && contornos.bacias.find((b) => b.aneis.some((anel) => dentro(l180, lat, anel)));
      const v = valores[i];
      mostrarDica(posicao(campo.lat(i), campo.lon(i)) + (bacia ? ` · bacia ${bacia.nome}` : ''), [[`${formato(v)}${unidade === '%' ? '%' : ''}`, unidade === '%' ? '' : unidade, cores.itens[classe(v, i)].cor, 'cheia'], ...(op.extra?.(i) || [])], cx ?? r.left + x, cy ?? r.top + y);
    };
    const mover = (e) => {
      const r = svg.getBoundingClientRect(), x = ((e.clientX - r.left) * larg) / r.width, y = ((e.clientY - r.top) * larg) / r.width;
      if (y > alto || y < 0 || x < 0 || x > larg) sair(); else ler(a.norte - y / k, a.oeste + x / k, e.clientX, e.clientY);
    };
    svg.addEventListener('pointermove', mover); svg.addEventListener('pointerdown', mover);
    svg.addEventListener('pointerleave', sair); svg.addEventListener('blur', sair);
    svg.addEventListener('keydown', (e) => {
      const p = { ArrowLeft: [0, -1], ArrowRight: [0, 1], ArrowUp: [1, 0], ArrowDown: [-1, 0] }[e.key];
      if (e.key === 'Escape') sair();
      if (!p) return;
      e.preventDefault();
      const [lat, lon] = foco || [(a.norte + a.sul) / 2, (a.oeste + a.leste) / 2];
      ler(Math.max(a.sul, Math.min(a.norte, lat + p[0] * campo.dlat)), Math.max(a.oeste, Math.min(a.leste, lon + p[1] * campo.dlon)));
    });
    return svg;
  }

  const lon180 = (l) => ((((l + 180) % 360) + 360) % 360) - 180;
  return moldura({
    ...op, itens: op.mini || op.semLegenda ? [] : cores.itens.map((c) => ({ ...c, tipo: 'coluna' })), desenho: area(desenhar),
    pegar: () => [[['Latitude', 'numero', 1], ['Longitude', 'numero', 1], [unidade ? `${op.medida || 'Valor'} (${unidade})` : op.medida || 'Valor', 'numero', casas]],
      valores.flatMap((v, i) => (v == null ? [] : [[campo.lat(i), lon180(campo.lon(i)), v]]))],
  });
}

/** Mapas pequenos lado a lado, com uma legenda só. */
export function mapas({ titulo, sub, fonte, nota, ref, cores, itens, colunas, ...comum }) {
  return h('section', { class: 'quadro largo' }, cabecaDePainel(titulo, sub),
    legenda(cores.itens.map((c) => ({ ...c, tipo: 'coluna' }))),
    h('div', { class: 'minis mapas', style: { '--colunas': colunas || itens.length } }, itens.map((i) => mapa({ ...comum, cores, ...i, mini: true }))),
    nota ? h('p', { class: 'fino', style: { 'margin-top': '8px' } }, nota) : null, pe(ref, fonte && `Fonte: ${fonte}`));
}

let abertos = new Map();
/** Campo de uma rota de mapa, aberto uma vez só enquanto o dado não muda. */
export async function campoDe(rota) {
  const t = await dados(rota);
  if (abertos.get(rota)?.t !== t) abertos.set(rota, { t, campo: abrir(t) });
  return abertos.get(rota).campo;
}

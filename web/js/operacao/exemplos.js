// Os desenhos da página que explica a operação: uma barragem, a descida de um rio e dois submercados ligados por um caminho com limite.
import { h, s, num } from '../nucleo.js';
import { vazao } from './cascata.js';

/** Um controle de arrastar, com o valor escrito ao lado do nome. `por(v)` muda o valor por fora. */
export function puxador({ rotulo, max, passo = 1, valor, ver, aoMudar }) {
  const texto = h('b'), mostrar = (v) => { texto.textContent = ver(v); faixa.setAttribute('aria-valuetext', ver(v)); };
  const faixa = h('input', { type: 'range', min: 0, max, step: passo, value: valor, 'aria-label': rotulo, oninput: () => { mostrar(+faixa.value); aoMudar(+faixa.value); } });
  mostrar(valor);
  return Object.assign(h('label', { class: 'puxador' }, h('span', {}, rotulo, texto), faixa), { por(v, novoMax, novoPasso) { if (novoMax) { faixa.step = novoPasso; faixa.max = novoMax; } faixa.value = v; mostrar(v); } });
}
const corre = (d, largura, cor) => [s('path', { d, fill: 'none', stroke: cor, 'stroke-width': largura, 'stroke-linecap': 'butt' }), largura > 4 ? s('path', { class: 'corrente', d, fill: 'none', stroke: '#fff', opacity: 0.55, 'stroke-width': Math.min(2.5, largura / 4), 'stroke-dasharray': '6 8' }) : null];
const texto = (x, y, linhas, { meio, fim } = {}) => s('text', { x, y, 'text-anchor': meio ? 'middle' : fim ? 'end' : 'start', class: 'halo num' }, linhas.map(([t, forte], i) => s('tspan', { x, dy: i ? 16 : 0, class: forte ? 'forte' : null, style: forte ? { fill: 'var(--tinta)', 'font-size': '14px' } : { 'font-size': '12px' } }, t)));

/**
 * A usina cortada ao meio. `e`: { fio, chega, turbina, verte, guarda, volume, mw, perdida, maior }, vazões em m³/s. A água entra pela esquerda, sai pelas turbinas (azul) ou por cima da barragem (laranja).
 */
export function barragem(larg, e) {
  const alto = 330, base = alto - 46, estreito = larg < 520, x1 = larg * (estreito ? 0.44 : 0.46), x2 = x1 + (estreito ? 58 : 84), cheio = 104, minimo = e.fio ? 124 : 214, crista = 74, agua = minimo - ((minimo - cheio) * Math.max(0, Math.min(100, e.volume))) / 100;
  const g = (q) => (q > 0 ? 3 + 20 * Math.sqrt(q / e.maior) : 0), sai = e.turbina + e.verte, chao = base - 62, face = (y) => x1 - 12 + (12 * (y - crista)) / (base - crista), eixo = base - 24, casa = x2 + 10, m3 = (q) => `${vazao(q)} m³/s`;
  const saida = Math.max(6, g(sai)), solta = Math.max(0.01, g(e.verte)), direita = larg - 8;
  return s('svg', { viewBox: `0 0 ${larg} ${alto}`, height: alto, role: 'img', 'aria-label': `Chegam ${m3(e.chega)}, passam pelas turbinas ${m3(e.turbina)}, vertem ${m3(e.verte)}. ${e.guarda >= 0 ? 'Ficam guardados' : 'Saem do que estava guardado'} ${m3(Math.abs(e.guarda))}.` },
    s('path', { d: `M0 ${agua}H${face(agua)}L${x1} ${base}L0 ${chao}Z`, fill: 'var(--trilho)' }), s('path', { d: `M0 ${agua}H${face(agua)}`, stroke: 'var(--agua)', 'stroke-width': 2, fill: 'none' }),
    s('path', { d: `M0 ${chao}L${x1} ${base}H${larg}V${alto}H0Z`, fill: '#dcd6ca' }),
    s('rect', { x: x2, y: base - saida, width: larg - x2, height: saida, fill: 'var(--trilho)' }),
    e.fio ? null : [s('path', { d: `M0 ${Math.max(minimo, agua)}H${face(minimo)}L${x1} ${base}L0 ${chao}Z`, fill: '#a9c3e2' }), [[cheio, 'cheio, 100%', -6], [minimo, 'nível mínimo, 0%', -6], [minimo, estreito ? 'não usa' : 'abaixo dele a usina não usa', 15]].map(([y, t, dy], i) => [i < 2 ? s('path', { d: `M0 ${y}H${face(y)}`, stroke: 'var(--tinta3)', 'stroke-width': 1, 'stroke-dasharray': '4 4', fill: 'none' }) : null, s('text', { x: face(y) - 8, y: y + dy, 'text-anchor': 'end', class: 'halo' }, t)])],
    s('path', { d: `M${face(crista)} ${crista}H${x1 + 16}L${x2} ${base}H${x1}Z`, fill: '#a7b1bd' }),
    e.turbina > 0 ? corre(`M${x1 - 26} ${eixo}H${casa}`, Math.min(24, g(e.turbina)), 'var(--agua)') : null,
    s('rect', { x: casa - 4, y: eixo - 24, width: 40, height: 48, rx: 3, fill: '#8793a1' }), s('circle', { cx: casa + 16, cy: eixo, r: 14, fill: '#fff' }),
    s('g', { class: e.turbina > 0 ? 'roda' : null, style: e.turbina > 0 ? { 'animation-duration': `${(1.2 + 5 * (1 - Math.min(1, e.turbina / e.maior))).toFixed(1)}s` } : null }, s('circle', { cx: casa + 16, cy: eixo, r: 11.5, fill: 'none' }), [0, 60, 120].map((a) => s('path', { d: `M${casa + 16} ${eixo - 11}V${eixo + 11}`, transform: `rotate(${a} ${casa + 16} ${eixo})`, stroke: 'var(--agua)', 'stroke-width': 3.5, 'stroke-linecap': 'round' }))),
    e.verte > 0 ? corre(`M${x1 - 30} ${crista - solta / 2 + 2}H${x1 + 8}C${x1 + 30} ${crista - solta / 2 + 2} ${x2 + 26} ${base - 120} ${x2 + 62} ${base - 6}`, solta, 'var(--vertida)') : null,
    corre(estreito ? `M2 54H16Q38 54 40 ${agua + 4}` : `M4 54H64Q88 54 90 ${agua + 4}`, Math.max(1.5, Math.min(20, g(e.chega))), 'var(--agua)'),
    texto(6, 14, [['Chega'], [m3(e.chega), 1]]),
    e.fio ? texto(x1 * 0.6, 176, [["fio d'água:"], ['quase não guarda']], { meio: 1 }) : texto(x1 * (estreito ? 0.3 : 0.42), 168, [[e.guarda >= 0 ? 'Guarda' : 'Gasta do guardado'], [m3(Math.abs(e.guarda)), 1]], { meio: 1 }),
    texto(x1 + (estreito ? 26 : 40), 24, [['Verte'], [m3(e.verte), 1]]),
    estreito ? texto(direita, eixo - 92, [['Passa pelas turbinas'], [m3(e.turbina), 1], [`${num(e.mw)} MW`]], { fim: 1 }) : texto(casa + 48, eixo - 16, [['Passa pelas turbinas'], [`${m3(e.turbina)}, ${num(e.mw)} MW`, 1]]),
    texto(direita, alto - 12, [[`Sai ${m3(sai)}`]], { fim: 1 }));
}

/** O que uma mesma água gera em cada usina do caminho. `itens`: [{ nome, mw, cheia }]; `cheia` já verte, e nela a água a mais não vira energia. */
export function descida(larg, itens, unidade = 'MW') {
  const linha = 25, estreito = larg < 520, esq = estreito ? 142 : 190, dir = estreito ? 58 : 190, max = Math.max(...itens.map((i) => i.mw)), alto = itens.length * linha + 6;
  return s('svg', { viewBox: `0 0 ${larg} ${alto}`, height: alto, role: 'img', 'aria-label': itens.map((i) => `${i.nome}: ${num(i.mw)} ${unidade}${i.cheia ? ', já verte' : ''}`).join('; ') },
    s('path', { d: `M${esq} 0V${alto}`, stroke: 'var(--eixo)' }),
    itens.map((i, k) => { const y = 3 + k * linha, w = Math.max(2, ((larg - esq - dir) * i.mw) / max); return [s('text', { x: esq - 10, y: y + 14, 'text-anchor': 'end', class: 'rotulo' }, i.nome),
      s('path', { d: `M${esq} ${y}H${esq + w - 4}q4 0 4 4V${y + 14}q0 4 -4 4H${esq}Z`, fill: i.cheia ? 'var(--quadro)' : 'var(--agua)', stroke: i.cheia ? 'var(--vertida)' : 'none', 'stroke-width': 1.5, 'stroke-dasharray': i.cheia ? '4 3' : null }),
      s('text', { x: esq + w + 8, y: y + 14, class: 'num rotulo' }, `${num(i.mw)} ${unidade}`, i.cheia && !estreito ? s('tspan', { dx: 8, style: { fill: 'var(--tinta2)' } }, 'já verte') : null)]; }));
}

/** Dois submercados e o caminho entre eles. `e`: { sobra, limite, falta, passa, presa, cara, precoNE, precoSE } em MW e em palavras. */
export function doisMercados(larg, e) {
  const estreito = larg < 520, w = estreito ? larg * 0.33 : Math.min(230, larg * 0.31), alto = 210, y = 34, a = 130, x2 = larg - w, meio = larg / 2, g = (q) => (q > 0 ? 3 + 27 * (q / 14000) : 0), cheio = e.passa >= e.limite && e.limite > 0, mw = (q) => `${num(q)} MW`;
  const caixa = (x, nome, linhas, cor) => [s('rect', { x: x + 1, y, width: w - 2, height: a, rx: 10, fill: 'var(--quadro)', stroke: 'var(--eixo)' }), s('text', { x: x + w / 2, y: y + 22, 'text-anchor': 'middle', class: 'rotulo forte' }, nome),
    linhas.map(([t, v], i) => s('text', { x: x + w / 2, y: y + 44 + i * 33, 'text-anchor': 'middle' }, t, s('tspan', { x: x + w / 2, dy: 15, class: 'num', style: { fill: 'var(--tinta)', 'font-size': '13px', 'font-weight': 600 } }, v))), s('path', { d: `M${x + 14} ${y + a - 7}H${x + w - 14}`, stroke: cor, 'stroke-width': 3, 'stroke-linecap': 'round' })];
  const y0 = y + a / 2, porta = 3 + 27 * (e.limite / 14000);
  return s('svg', { viewBox: `0 0 ${larg} ${alto}`, height: alto, role: 'img', 'aria-label': `Do Nordeste para o Sudeste passam ${mw(e.passa)}, com limite de ${mw(e.limite)}. Preço no Nordeste: ${e.precoNE}. Preço no Sudeste: ${e.precoSE}.` },
    caixa(0, 'Nordeste', [['Sobra', mw(e.sobra)], ['Preço', e.precoNE]], e.precoNE === e.precoSE ? 'var(--c3)' : 'var(--c1)'), caixa(x2, 'Sudeste', [['Falta', mw(e.falta)], ['Preço', e.precoSE]], e.precoNE === e.precoSE ? 'var(--c3)' : 'var(--c2)'),
    s('rect', { x: w + 2, y: y0 - porta / 2, width: larg - 2 * w - 4, height: porta, fill: 'var(--leve)' }), e.passa > 0 ? corre(`M${w + 2} ${y0}H${x2 - 2}`, Math.min(porta, g(e.passa)), cheio ? 'var(--critico)' : 'var(--uso)') : null,
    s('text', { x: meio, y: y0 - 26, 'text-anchor': 'middle', class: 'num halo' }, s('tspan', { class: 'forte', style: { fill: 'var(--tinta)', 'font-size': '14px' } }, mw(e.passa)), estreito ? null : ' passam'), s('text', { x: meio, y: y0 + 34, 'text-anchor': 'middle', class: 'num halo' }, `limite ${mw(e.limite)}`),
    s('text', { x: 2, y: alto - 22, class: 'num' }, e.presa > 0 ? `${mw(e.presa)} não saem: são cortados` : 'nada fica preso'), s('text', { x: larg - 2, y: alto - (estreito ? 5 : 22), 'text-anchor': 'end', class: 'num' }, e.cara > 0 ? `${mw(e.cara)} vêm de usina mais cara` : 'não liga usina mais cara'));
}

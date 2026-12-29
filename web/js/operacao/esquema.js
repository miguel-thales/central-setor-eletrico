// O sistema em quatro caixas, com as setas do intercâmbio entre elas, e a régua de dia e hora que move o desenho.
import { h, s, num, data, ms, CURTOS, NOMES } from '../nucleo.js';
import { area, mostrarDica, esconderDica } from '../graficos.js';

const SEMANA = ['dom', 'seg', 'ter', 'qua', 'qui', 'sex', 'sáb'];
export const diaComSemana = (d) => `${SEMANA[new Date(ms(d)).getUTCDay()]}, ${data(d)}`;
/** Ligações entre submercados, no sentido em que o ONS as mede. */
export const PARES = [['N', 'NE'], ['N', 'SE'], ['NE', 'SE'], ['SE', 'S']];
export const FAIXAS_DE_USO = [[90, 'var(--critico)', '90% do limite ou mais'], [70, 'var(--atencao)', 'de 70% a 90%'], [0, 'var(--uso)', 'até 70%']];
export const corDoUso = (u) => (u == null ? 'var(--contexto)' : FAIXAS_DE_USO.find(([de]) => u >= de)[1]);
/** Quanto cada submercado manda (positivo) ou recebe, a partir dos quatro fluxos. */
export const saldo = (f) => { const v = (k) => f[k]; return { N: v('N-NE') + v('N-SE'), NE: v('NE-SE') - v('N-NE'), SE: v('SE-S') - v('N-SE') - v('NE-SE'), S: -v('SE-S') }; };

function lugares(larg, bh) {
  const largo = larg >= 520, bw = Math.round(Math.min(232, largo ? larg * 0.33 : (larg - 74) / 2)), m = largo ? Math.round(Math.max(0, larg * 0.03)) : 0, meio = Math.round((larg - bw) / 2), um = 2 + bh + (largo ? 80 : 66), dois = um + bh + (largo ? 76 : 66);
  return { bw, alto: dois + bh + 2, caixa: { N: [m, 2], NE: [larg - bw - m, 2], SE: [meio, um], S: [meio, dois] } };
}

/**
 * caixas: { SE: { linhas: [[texto, valor]], partes: [[valor, cor, nome]], canto, dica: [[valor, nome, cor]] } }
 * setas: { 'NE-SE': { v, prog, uso, limite } }, com v positivo no sentido do par. `fora`: o que saiu para outros países, pela fronteira do Sul (negativo, o que entrou). `escolher(dim)`: clique na caixa.
 */
export function esquema({ caixas, setas, fora, escolhida, escolher, titulo, quando }) {
  return area((larg) => {
    const barra = Object.values(caixas).some((c) => c.partes?.length), bh = barra ? 82 : 64, { bw, alto, caixa } = lugares(larg, bh), svg = s('svg', { viewBox: `0 0 ${larg} ${alto}`, height: alto, role: 'img', 'aria-label': titulo });
    const maior = Math.max(4000, ...Object.values(setas).map((q) => Math.abs(q.v || 0)));
    const ponta = { 'N-NE': [[caixa.N[0] + bw, caixa.N[1] + bh / 2], [caixa.NE[0], caixa.NE[1] + bh / 2]], 'N-SE': [[caixa.N[0] + bw * 0.5, caixa.N[1] + bh], [caixa.SE[0] + bw * 0.22, caixa.SE[1]]],
      'NE-SE': [[caixa.NE[0] + bw * 0.5, caixa.NE[1] + bh], [caixa.SE[0] + bw * 0.78, caixa.SE[1]]], 'SE-S': [[caixa.SE[0] + bw / 2, caixa.SE[1] + bh], [caixa.S[0] + bw / 2, caixa.S[1]]] };
    const nomes = [];
    for (const [a, b] of PARES) {
      const k = `${a}-${b}`, q = setas[k] || {}, vai = (q.v ?? 0) >= 0, [de, ate] = vai ? ponta[k] : [...ponta[k]].reverse(), [x1, y1] = de, [x2, y2] = ate, comp = Math.hypot(x2 - x1, y2 - y1) || 1, ux = (x2 - x1) / comp, uy = (y2 - y1) / comp;
      const w = q.v == null ? 2 : 3 + 13 * Math.min(1, Math.abs(q.v) / maior), cab = Math.min(comp * 0.4, 9 + w * 0.7), cor = q.uso === undefined ? 'var(--uso)' : corDoUso(q.uso), xf = x2 - ux * (cab + 2), yf = y2 - uy * (cab + 2);
      const sentido = `${NOMES[vai ? a : b]} para ${NOMES[vai ? b : a]}`;
      const dica = (e) => mostrarDica(`${sentido} · MW`, [[num(Math.abs(q.v)), 'medido', cor, 'cheia'], ...(q.prog == null ? [] : [[num(q.prog * (vai ? 1 : -1)), 'programado']]), ...(q.limite == null ? [] : [[num(q.limite), 'limite'], [`${num(q.uso)}%`, 'do limite']])], e.clientX, e.clientY);
      const g = s('g', q.v == null ? {} : { onpointermove: dica, onpointerdown: dica, onpointerleave: esconderDica },
        s('line', { x1: x1 + ux * 2, y1: y1 + uy * 2, x2: xf, y2: yf, stroke: cor, 'stroke-width': w, 'stroke-dasharray': q.v == null ? '4 4' : null }));
      if (q.v != null && Math.abs(q.v) >= 1) g.append(s('path', { d: `M${x2 - ux * 2} ${y2 - uy * 2}L${xf - uy * (w / 2 + 5)} ${yf + ux * (w / 2 + 5)}L${xf + uy * (w / 2 + 5)} ${yf - ux * (w / 2 + 5)}Z`, fill: cor }),
        s('line', { class: 'corrente', x1: x1 + ux * 2, y1: y1 + uy * 2, x2: xf, y2: yf, stroke: 'var(--quadro)', 'stroke-width': Math.max(1, w * 0.22), 'stroke-dasharray': '3 11', 'stroke-linecap': 'round' }));
      svg.append(g);
      const linhas = [q.v == null ? 'sem dado' : `${num(Math.abs(q.v))} MW`, ...(q.uso != null ? [`${num(q.uso)}% do limite`] : q.prog != null && larg >= 520 ? [`programado ${num(q.prog * (vai ? 1 : -1))}`] : [])];
      nomes.push([linhas, (x1 + x2) / 2, (y1 + y2) / 2, k]);
    }
    if (Math.abs(fora || 0) >= 1) {
      const x1 = caixa.S[0] + bw + 3, x2 = Math.min(larg - 4, x1 + 110), y = caixa.S[1] + bh / 2, w = 3 + 13 * Math.min(1, Math.abs(fora) / maior), cab = 9 + w * 0.7, [de, ate, u] = fora > 0 ? [x1, x2, 1] : [x2, x1, -1], xf = ate - u * cab, meio = (x1 + x2) / 2, cor = 'var(--uso)';
      const dica = (e) => mostrarDica(fora > 0 ? 'Para outros países · MW' : 'De outros países · MW', [[num(Math.abs(fora)), fora > 0 ? 'exportados' : 'importados', cor, 'cheia']], e.clientX, e.clientY);
      svg.append(s('g', { onpointermove: dica, onpointerdown: dica, onpointerleave: esconderDica }, s('line', { x1: de, y1: y, x2: xf, y2: y, stroke: cor, 'stroke-width': w }), s('path', { d: `M${ate} ${y}L${xf} ${y - w / 2 - 5}L${xf} ${y + w / 2 + 5}Z`, fill: cor }),
        s('line', { class: 'corrente', x1: de, y1: y, x2: xf, y2: y, stroke: 'var(--quadro)', 'stroke-width': Math.max(1, w * 0.22), 'stroke-dasharray': '3 11', 'stroke-linecap': 'round' })),
      s('text', { x: meio, y: y - w / 2 - 11, 'text-anchor': 'middle', class: 'rotulo forte' }, `${num(Math.abs(fora))} MW`), s('text', { x: meio, y: y + w / 2 + 20, 'text-anchor': 'middle' }, 'outros países'));
    }
    for (const [linhas, x, y, k] of nomes) {
      const l = Math.max(...linhas.map((t, i) => t.length * (i ? 5.6 : 6.8))) + 12, a = linhas.length * 14 + 6, estreito = k === 'N-NE' && larg < 520, yc = estreito ? y - 34 : y;
      if (estreito) { const [n, un] = linhas[0].split(' '); svg.append(s('text', { x, y: y - 24, 'text-anchor': 'middle', class: 'rotulo forte' }, n), un === 'MW' ? s('text', { x, y: y + 24, 'text-anchor': 'middle' }, linhas[1]?.replace(' do limite', '') || 'MW') : null); continue; }
      svg.append(s('rect', { x: x - l / 2, y: yc - a / 2, width: l, height: a, rx: 6, fill: 'var(--quadro)', stroke: 'var(--borda)' }),
        ...linhas.map((t, i) => s('text', { x, y: yc - a / 2 + 14 + i * 14, 'text-anchor': 'middle', class: i ? null : 'rotulo forte' }, t)));
    }
    for (const [d, [x, y]] of Object.entries(caixa)) {
      const c = caixas[d], lista = c.linhas, total = (c.partes || []).reduce((t, [v]) => t + Math.max(0, v || 0), 0), dica = c.dica && ((e) => mostrarDica(`${NOMES[d]}, ${quando}`, c.dica, e.clientX, e.clientY)), abrir = escolher && (() => escolher(d));
      const g = s('g', { class: escolher ? 'caixa clica' : 'caixa', tabindex: escolher ? 0 : null, role: escolher ? 'button' : null, 'aria-label': `${NOMES[d]}: ${lista.map((l) => l.join(' ')).join('; ')}`, onclick: abrir, onpointermove: dica, onpointerleave: dica && esconderDica,
        onkeydown: abrir && ((e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); abrir(); } }) },
        s('rect', { x, y, width: bw, height: bh, rx: 10, fill: 'var(--quadro)', stroke: d === escolhida ? 'var(--destaque)' : 'var(--eixo)', 'stroke-width': d === escolhida ? 2 : 1 }),
        s('text', { x: x + 12, y: y + 20, class: 'rotulo forte' }, NOMES[d].length * 7 + (c.canto || '').length * 6 + 30 < bw ? NOMES[d] : CURTOS[d]), c.canto ? s('text', { x: x + bw - 12, y: y + 20, 'text-anchor': 'end', class: 'num' }, c.canto) : null,
        ...lista.flatMap(([nome, valor], i) => [s('text', { x: x + 12, y: y + 38 + i * 16 }, nome), s('text', { x: x + bw - 12, y: y + 38 + i * 16, 'text-anchor': 'end', class: 'rotulo num' }, valor)]));
      let px = x + 12;
      if (total) for (const [v, cor] of c.partes) { const l = (Math.max(0, v || 0) / total) * (bw - 24); if (l > 0.5) g.append(s('rect', { x: px, y: y + bh - 17, width: Math.max(0.5, l - (l > 4 ? 1.5 : 0)), height: 9, rx: 1.5, fill: cor })); px += l; }
      svg.append(g);
    }
    return svg;
  });
}

/** Dia e hora: um seletor, uma régua que começa na média do dia e um botão que percorre as horas. `mudar(dia, hora)`, com hora null na média. */
export function regua({ dias, dia, hora = null, mudar, nota }) {
  let d = dia, k = hora, relogio = 0;
  const texto = h('span', { class: 'fino', style: { 'min-width': '9.5em' } }), faixa = h('input', { type: 'range', min: 0, max: 24, value: k == null ? 0 : k + 1, 'aria-label': 'Hora do dia', oninput: () => { parar(); ir(+faixa.value ? +faixa.value - 1 : null); } });
  const botao = h('button', { type: 'button', class: 'botao', 'aria-label': 'Percorrer as horas do dia', onclick: () => { if (relogio) { parar(); return; } botao.textContent = 'Parar'; relogio = setInterval(() => { if (!faixa.isConnected) parar(); else ir(k == null || k > 22 ? 0 : k + 1); }, 900); } }, 'Percorrer');
  const parar = () => { clearInterval(relogio); relogio = 0; botao.textContent = 'Percorrer'; };
  const escrever = () => { texto.textContent = k == null ? 'média do dia' : `das ${k}h às ${k + 1}h`; faixa.setAttribute('aria-valuetext', texto.textContent); faixa.value = k == null ? 0 : k + 1; };
  const ir = (nova) => { k = nova; escrever(); mudar(d, k); };
  escrever();
  return h('div', { class: 'filtros regua-do-dia so-na-pagina' }, h('label', { class: 'campo' }, 'Dia', h('select', { onchange: (e) => { d = e.target.value; mudar(d, k); } }, [...dias].reverse().map((q) => h('option', { value: q, selected: q === d }, diaComSemana(q))))),
    h('div', { class: 'campo' }, 'Hora', h('span', { class: 'linha-do-tempo' }, faixa, texto, botao)), nota ? h('p', { class: 'fino' }, nota) : null);
}

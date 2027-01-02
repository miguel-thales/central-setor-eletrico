// Mapa de calor em tabela: o número fica legível na célula, a primeira coluna não some ao rolar, e o texto se copia para o Excel.
import { h } from './nucleo.js';
import { moldura, mostrarDica, esconderDica } from './graficos.js';

const PARADAS = { frio: ['div-0', 'div-pos1', 'div-pos2', 'div-pos3'], quente: ['div-0', 'div-neg1', 'div-neg2', 'div-neg3'] };

/** Azul abaixo do meio, vermelho acima, cinza nele. Devolve a cor e a tinta do texto para cada valor. */
export function divergente(min, meio, max) {
  const cor = (v) => {
    const quente = v >= meio, t = Math.min(1, Math.abs(v - meio) / (quente ? max - meio : meio - min)) * 3, k = Math.min(2, Math.floor(t));
    const [a, b] = PARADAS[quente ? 'quente' : 'frio'].slice(k, k + 2);
    return { cor: `color-mix(in oklab, var(--${b}) ${Math.round((t - k) * 100)}%, var(--${a}))`, tinta: t < 1.4 ? 'var(--tinta)' : t < 2.4 ? 'var(--quente2-t)' : 'var(--quente3-t)' };
  };
  return Object.assign(cor, { min, meio, max });
}

/** Um tom só, do claro ao escuro: grandeza sem lado bom nem ruim. A tinta muda onde o contraste pede. */
export function sequencial(min, max) {
  const cor = (v) => {
    const t = Math.min(1, Math.max(0, (v - min) / (max - min))) * 5, k = Math.min(4, Math.floor(t));
    return { cor: `color-mix(in oklab, var(--chuva${k + 1}) ${Math.round((t - k) * 100)}%, var(--chuva${k}))`, tinta: `var(--chuva${t < 1 ? 0 : t < 2.7 ? 2 : t < 3.5 ? 3 : 4}-t)` };
  };
  return Object.assign(cor, { min, max });
}

/** A régua de cores, com os valores das pontas e, se houver, do meio. */
function regua(escala, unidade, nomeMeio, pontas) {
  const passos = Array.from({ length: 13 }, (_, i) => escala(escala.min + ((escala.max - escala.min) * i) / 12).cor);
  const n = (v) => `${v > 0 && escala.meio === 0 ? '+' : ''}${String(v).replace('.', ',').replace('-', '−')}`;
  return h('div', { class: 'regua', role: 'img', 'aria-label': `Cores de ${n(escala.min)} a ${n(escala.max)} ${unidade}` },
    h('span', {}, pontas ? pontas[0] : `${n(escala.min)} ${unidade} ou menos`), h('i', { style: { background: `linear-gradient(90deg, ${passos.join(', ')})` } }), h('span', {}, pontas ? pontas[1] : `${n(escala.max)} ${unidade} ou mais`), escala.meio == null ? null : h('span', {}, `Cinza: ${nomeMeio || `${n(escala.meio)} ${unidade}`}`));
}

/**
 * op: { titulo, sub, fonte, nota, ref, unidade, casas, escala, nomeMeio, pontas: o que escrever nas pontas da régua, nomeLinhas, nomeDetalhe,
 *   linhas: [{ nome, detalhe, peso, secao, altura }], altura: quantas linhas o nome ocupa; as seguintes vêm sem nome,
 *   colunas: [{ nome, completo, leve }], faixas: [{ nome, n }], divisa: coluna em que começa a previsão,
 *   celula(i, j): { valor, texto, linhas, dica, titulo, cor e tinta se elas não saem da escala }, null (sem dado) ou undefined (a de cima ocupa o lugar) }. Sem `escala`, toda célula traz a cor dela. }
 */
export function calor(op) {
  const { linhas, colunas, faixas = [], escala, celula, divisa, unidade = '', casas = 1 } = op;
  const comPeso = linhas.some((l) => l.peso != null), comDetalhe = linhas.some((l) => l.detalhe), antes = 1 + comDetalhe + comPeso;
  const inicioDeFaixa = new Set(faixas.reduce((a, f) => [...a, a.at(-1) + f.n], [0]).slice(1, -1));
  const divide = (j) => (j === divisa || (divisa == null && inicioDeFaixa.has(j)) ? ' divisa' : '');
  const corpo = h('tbody');
  let secao = null;
  const quais = linhas.map((l, i) => colunas.map((_, j) => celula(i, j)));
  linhas.forEach((l, i) => {
    if (l.secao && l.secao !== secao) { corpo.append(h('tr', { class: 'grupo' }, h('th', { colspan: antes + colunas.length, scope: 'rowgroup' }, l.secao))); secao = l.secao; }
    corpo.append(h('tr', {}, l.nome != null ? h('th', { scope: 'row', rowspan: l.altura || null }, l.nome) : null, comDetalhe ? h('td', { class: 'peso', style: { 'text-align': 'left' } }, l.detalhe) : null, comPeso ? h('td', { class: 'peso' }, l.peso) : null,
      quais[i].map((c, j) => {
        if (c === undefined) return null;
        if (!c || c.valor == null) return h('td', { class: `c vago${divide(j)}` }, '–');
        const { cor, tinta } = c.cor ? c : escala(c.valor);
        return h('td', { class: `c${divide(j)}`, rowspan: c.linhas || null, 'data-i': i, 'data-j': j, style: { background: cor, color: tinta } }, c.texto);
      })));
  });
  const tab = h('table', { class: 'calor', tabindex: 0, 'aria-label': `${op.titulo}. Use as setas para percorrer as células.` }, h('thead', {},
    faixas.length ? h('tr', {}, h('td', { colspan: antes }), faixas.map((f) => h('th', { colspan: f.n, class: 'faixa', scope: 'colgroup' }, f.nome))) : null,
    h('tr', {}, h('th', { style: { 'text-align': 'left' } }, op.nomeLinhas || ''), comDetalhe ? h('th', { style: { 'text-align': 'left' } }, op.nomeDetalhe || '') : null, comPeso ? h('th', { style: { 'text-align': 'right', 'padding-right': '8px' } }, op.nomePeso || 'Peso') : null,
      colunas.map((c, j) => h('th', { scope: 'col', class: `${c.leve ? 'fimdesemana' : ''}${divide(j)}`.trim() || null, title: c.completo }, c.nome)))), corpo);

  const ler = (td, x, y) => {
    const i = +td.dataset.i, j = +td.dataset.j, c = quais[i][j], r = td.getBoundingClientRect();
    mostrarDica(c.titulo, c.dica, x ?? r.right, y ?? r.top);
  };
  let foco = null;
  tab.addEventListener('pointermove', (e) => { const td = e.target.closest('td[data-i]'); if (td) ler(td, e.clientX, e.clientY); else esconderDica(); });
  tab.addEventListener('pointerdown', (e) => { const td = e.target.closest('td[data-i]'); if (td) ler(td, e.clientX, e.clientY); });
  tab.addEventListener('pointerleave', esconderDica);
  tab.addEventListener('focusout', esconderDica);
  tab.addEventListener('keydown', (e) => {
    const p = { ArrowLeft: [0, -1], ArrowRight: [0, 1], ArrowUp: [-1, 0], ArrowDown: [1, 0] }[e.key];
    if (e.key === 'Escape') esconderDica();
    if (!p) return;
    e.preventDefault();
    let [i, j] = foco || [0, -1];
    for (let n = 0; n < Math.max(linhas.length, colunas.length); n++) { // pula célula vazia ou ocupada pela de cima
      i += p[0]; j += p[1];
      const td = tab.querySelector(`td[data-i="${i}"][data-j="${j}"]`);
      if (i < 0 || j < 0 || i >= linhas.length || j >= colunas.length) return;
      if (td) { foco = [i, j]; td.tabIndex = -1; td.focus({ preventScroll: true }); td.scrollIntoView({ block: 'nearest', inline: 'nearest' }); ler(td); return; }
    }
  });

  const nomeDa = (i) => { let k = i; while (linhas[k].nome == null) k--; return linhas[k].nome; };
  return moldura({
    ...op, desenho: h('div', { style: { overflow: 'auto', 'scrollbar-width': 'thin' } }, tab), antes: [op.antes, escala ? regua(escala, unidade, op.nomeMeio, op.pontas) : null], semTabela: true,
    pegar: () => [[[op.nomeLinhas || 'Local', 'texto'], ...(comDetalhe ? [[op.nomeDetalhe || 'Detalhe', 'texto']] : []), ...(comPeso ? [[op.nomePeso || 'Peso', 'texto']] : []), ...colunas.map((c) => [`${c.completo || c.nome}${unidade ? ` (${unidade})` : ''}`, 'numero', casas])],
      linhas.map((l, i) => [nomeDa(i), ...(comDetalhe ? [l.detalhe ?? null] : []), ...(comPeso ? [l.peso ?? null] : []), ...colunas.map((_, j) => { let k = i; while (k > 0 && quais[k][j] === undefined) k--; return quais[k][j]?.valor ?? null; })])],
  });
}

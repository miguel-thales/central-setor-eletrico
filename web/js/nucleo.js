// Base da tela: elementos, formatos em português, leitura de dados, controles e tabelas.

export const estatico = document.documentElement.dataset.modo === 'estatico';
/** Dentro de outra página, o navegador costuma barrar download e troca de endereço. Aberta sozinha, a cópia faz os dois. */
export const solta = !estatico || window.top === window.self;

// ---------------------------------------------------------------- elementos

const PROPS = new Set(['value', 'checked', 'disabled', 'selected', 'hidden', 'indeterminate']);

function povoar(el, attrs, filhos) {
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
    else if (PROPS.has(k)) el[k] = v;
    else if (k === 'style') for (const [p, x] of Object.entries(v)) el.style.setProperty(p, x);
    else el.setAttribute(k, v === true ? '' : v);
  }
  // Texto entra sempre como texto: nomes e descrições vêm de fora.
  for (const f of filhos.flat(Infinity)) if (f != null && f !== false) el.append(f instanceof Node ? f : String(f));
  return el;
}
export const h = (nome, attrs, ...filhos) => povoar(document.createElement(nome), attrs, filhos);
export const s = (nome, attrs, ...filhos) => povoar(document.createElementNS('http://www.w3.org/2000/svg', nome), attrs, filhos);
/** Frase que só vale na página, como “clique” ou “mais abaixo”: não vai na imagem nem no arquivo exportado. */
export const soNaPagina = (texto) => h('span', { class: 'so-na-pagina' }, texto);
/** O contrário: o que a página já diz em outro lugar, mas a imagem precisa levar junto. */
export const soNaImagem = (texto) => h('span', { class: 'so-na-imagem' }, texto);

// ---------------------------------------------------------------- formatos

const _nf = new Map();
export function num(v, casas = 0) {
  if (v == null || Number.isNaN(v)) return '–';
  if (!_nf.has(casas)) _nf.set(casas, new Intl.NumberFormat('pt-BR', { minimumFractionDigits: casas, maximumFractionDigits: casas }));
  const t = _nf.get(casas).format(v);
  return t.replace('-', /[1-9]/.test(t) ? '−' : '');
}
export const sinal = (v, casas = 0) => {
  const t = num(v, casas);
  return v > 0 && /[1-9]/.test(t) ? '+' + t : t;
};
export const MESES = ['jan', 'fev', 'mar', 'abr', 'mai', 'jun', 'jul', 'ago', 'set', 'out', 'nov', 'dez'];
export const MESES_LONGOS = ['janeiro', 'fevereiro', 'março', 'abril', 'maio', 'junho', 'julho', 'agosto', 'setembro', 'outubro', 'novembro', 'dezembro'];
// Datas sempre em UTC, para o fuso do navegador não mudar o dia.
export const ms = (iso) => Date.UTC(+iso.slice(0, 4), +iso.slice(5, 7) - 1, +(iso.slice(8, 10) || 1), +(iso.slice(11, 13) || 0), +(iso.slice(14, 16) || 0));
const d2 = (n) => String(n).padStart(2, '0');
export const iso = (t) => new Date(t).toISOString().slice(0, 10);
export const data = (x) => { const t = typeof x === 'string' ? ms(x) : x; const d = new Date(t); return `${d2(d.getUTCDate())}/${d2(d.getUTCMonth() + 1)}/${d.getUTCFullYear()}`; };
export const dia = (x) => data(x).slice(0, 5);
export const hora = (x) => { const d = new Date(typeof x === 'string' ? ms(x) : x); return `${d2(d.getUTCHours())}:${d2(d.getUTCMinutes())}`; };
export const mes = (x) => { const d = new Date(typeof x === 'string' ? ms(x) : x); return `${MESES[d.getUTCMonth()]}/${d.getUTCFullYear()}`; };
/** Dias sem dado entre o primeiro e o último de uma série diária. */
export function faltantes(datas) {
  const tem = new Set(datas), saida = [];
  for (let t = ms(datas[0]); t < ms(datas.at(-1)); t += 864e5) if (!tem.has(iso(t))) saida.push(iso(t));
  return saida;
}
export const quando = (x) => (x ? `${dia(x)} às ${x.slice(11, 16)}` : 'nunca');

export const sem_acento = (t) => t.normalize('NFKD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
export const fatia = (t) => sem_acento(t).replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');
/** Número e unidade não se separam na quebra de linha. */
export const colar = (t) => t.replace(/R\$ (?=\S)/g, 'R$\u00a0').replace(/(\d) (?=R\$|MW|GW|mm\b|°C|p\.p\.)/g, '$1\u00a0');
const MENORES = new Set(['de', 'da', 'do', 'das', 'dos', 'e', 'em']);
// Palavras que chegam sem acento, e siglas que não viram nome próprio.
const ESCRITA = Object.fromEntries(('Aimorés Amapá Antônio Apiacás Apolônio Araucária Aripuanã Azulão Baturité Caçu Caldeirão Camaçari Cecília Chapecó Colíder Colômbia Comemoração Corumbá Cubatão Cuiabá Curuá Goiânia Guaporé Ibirité Igarapé '
  + 'Iguaçu Ijuí Irapé Itajaí Itaúba Jacuí Jerônimo João José Jupiá Macaé Macaíba Maracanaú Maranhão Mauá Médici Osório Paraguaçu Paraíba Paraná Paranaíba Parnaíba Pecém Pilão Povoação São Sepé Seropédica Simplício '
  + 'Termoceará Tietê Três Tucuruí Uatumã Venécia Vigário Xingó II III IV VI UTE GNA BBF CSA ERB MG PR CM CS').split(' ').map((p) => [sem_acento(p), p]));
// Nomes do ONS vêm em maiúsculas: "SERRA DA MESA" vira "Serra da Mesa".
export const titulo = (t) => (t && t === t.toUpperCase() && t.length > 3
  ? t.toLowerCase().replace(/[\p{L}\d]+/gu, (p, i) => (i && MENORES.has(p) ? p : ESCRITA[p] || p[0].toUpperCase() + p.slice(1))) : t);
export const NOMES = { SIN: 'SIN', SE: 'Sudeste/Centro-Oeste', S: 'Sul', NE: 'Nordeste', N: 'Norte' };
export const CURTOS = { SIN: 'SIN', SE: 'SE/CO', S: 'S', NE: 'NE', N: 'N' };
export const SUBS = ['SE', 'S', 'NE', 'N'];

// ---------------------------------------------------------------- referência de data e hora

let refs = {};
/** As referências vêm prontas do servidor (central/referencias.py); a página só diz a chave de cada produto. */
export async function carregarRefs() { refs = await dados('referencias').catch(() => ({})); }
const lidoEm = (x) => `${data(x)} às ${x.slice(11, 13)}h${x.slice(14, 16)}`;
const ateQuando = (x) => (x.length === 7 ? mes(`${x}-01`) : x.length > 10 && x.slice(11, 16) !== '23:00' && x.slice(11, 16) !== '23:30' ? `${data(x)} ${x.slice(11, 13)}h${x.slice(14, 16)}` : data(x));
/** O deck do DESSEM que entrou na conta de uma página, como ela o recebe: { dia, ate, rodou, lido }. */
export const doDeck = (d) => (d ? { nome: 'Deck do DESSEM, CCEE', deck: d } : null);
/** [nome, texto, explicação] de uma chave ou de um objeto { nome, rodada, edicao, ate, lido } ou { nome, deck }. */
function referencia(chave) {
  const r = typeof chave === 'string' ? refs[chave] : chave;
  if (!r) return null;
  if (r.deck) return [r.nome, `de ${data(r.deck.dia)}, rodado em ${lidoEm(r.deck.rodou)}`, `Deck que forma o PLD de ${data(r.deck.dia)} e vai até ${data(r.deck.ate)}: rodado em ${lidoEm(r.deck.rodou)}, lido em ${lidoEm(r.deck.lido)}.`];
  const lido = r.lido ? `lido em ${lidoEm(r.lido)}` : null;
  if (r.edicao) return [r.nome, `edição de ${mes(`${r.edicao}-01`)}`, `Edição mensal de ${mes(`${r.edicao}-01`)}${lido ? `; ${lido}` : ''}.`];
  if (r.rodada?.length === 10) return [r.nome, `rodada ${data(r.rodada)}`, `Rodada de ${data(r.rodada)}; a fonte não informa a hora${lido ? `; ${lido}` : ''}.`];
  if (r.rodada?.length > 7) {
    const t = ms(r.rodada), h2 = r.rodada.slice(11, 13), aqui = t - 3 * 36e5;
    return [r.nome, `rodada ${data(r.rodada)} ${h2}Z`, `Rodada das ${h2}Z de ${data(r.rodada)}, ${hora(aqui).slice(0, 2)}h de ${dia(aqui)} em Brasília${lido ? `; ${lido}` : ''}.`];
  }
  if (r.rodada) return [r.nome, `rodada ${mes(`${r.rodada}-01`)}${r.lido ? `, lida em ${lidoEm(r.lido)}` : ''}`, `Rodada mensal de ${mes(`${r.rodada}-01`)}${lido ? `; ${lido}` : ''}.`];
  return [r.nome, [r.ate && `até ${ateQuando(r.ate)}`, lido].filter(Boolean).join(', '), `${r.nome}: ${[r.ate && `dado até ${ateQuando(r.ate)}`, lido].filter(Boolean).join('; ')}.`];
}
const relogio = () => s('svg', { viewBox: '0 0 14 14', 'aria-hidden': 'true' }, s('circle', { cx: 7, cy: 7, r: 5.6 }), s('path', { d: 'M7 4v3.2l2.2 1.3' }));
const semRepetir = (chaves) => [...new Map([chaves].flat().filter(Boolean).map(referencia).filter(Boolean).map((r) => [r[0] + r[1], r])).values()];
/** Etiquetas de data e hora de um produto. `chaves`: uma, ou uma lista. */
export const carimbo = (chaves) => semRepetir(chaves).map(([nome, texto, tudo]) => h('span', { class: 'ref', title: tudo }, relogio(), h('span', {}, h('b', {}, nome), ` ${texto}`)));
/** Só a data ou a rodada, para o canto de uma frase; a hora da leitura fica na dica. */
export const carimboCurto = (chaves) => semRepetir(chaves).map(([nome, texto, tudo]) => h('span', { class: 'ref', title: tudo }, `${nome} ${texto.replace(/,? ?lid[oa] em .*/, '')}`));
/** O mesmo em texto corrido, para a nota do Excel. */
export const carimboTexto = (chaves) => semRepetir(chaves).map((r) => r[2]).join(' ');

// ---------------------------------------------------------------- dados

export class ErroDados extends Error { constructor(m, status) { super(m); this.status = status; } }

async function pedir(url, opcoes) {
  let r;
  try { r = await fetch(url, opcoes); } catch { throw new ErroDados('A central não respondeu. Confira se ela continua aberta neste computador.', 0); }
  if (r.ok) return r;
  let m;
  try { const c = await r.json(); m = c.erro || c.detail; } catch { /* corpo não é JSON */ }
  throw new ErroDados(typeof m === 'string' ? m : `Não foi possível ler os dados (HTTP ${r.status}).`, r.status);
}

let guardados = new Map();
export function dados(caminho) {
  if (!guardados.has(caminho)) {
    // Na cópia de leitura, os conjuntos do catálogo vêm em um arquivo por fonte.
    const [rota, fonte, ...resto] = caminho.split('/');
    const p = estatico && rota === 'conjunto' && resto.length ? dados(`conjunto/${fonte}`).then((c) => c[resto.join('/')])
      : pedir(`dados/${caminho}.json`, { cache: 'no-cache' }).then((r) => r.json()); // confere sempre; o que não mudou volta sem corpo
    guardados.set(caminho, p);
    p.catch(() => guardados.delete(caminho));
  }
  return guardados.get(caminho);
}
export const esquecer = () => { guardados = new Map(); };
dados.esquecer = (caminho) => guardados.delete(caminho);
/** Série de um local. `periodo`: "90d" (últimos dias) ou "2026". A cópia de leitura guarda a série inteira e recorta aqui. */
export const serie = (id, dim, periodo) => (estatico ? dados(`serie/${id}/${fatia(dim)}`).then((d) => recortar(d, periodo)) : dados(`serie/${id}/${fatia(dim)}${periodo ? '/' + periodo : ''}`));
function recortar(d, periodo) {
  if (!periodo) return d;
  const lim = periodo.endsWith('d') ? iso(ms(d.datas.at(-1)) - (parseInt(periodo, 10) - 1) * 864e5) : periodo;
  const i = Math.max(0, d.datas.findIndex((x) => x >= lim)), f = periodo.endsWith('d') ? undefined : d.datas.findLastIndex((x) => x.startsWith(periodo)) + 1;
  return { ...d, datas: d.datas.slice(i, f), campos: Object.fromEntries(Object.entries(d.campos).map(([k, v]) => [k, v.slice(i, f)])) };
}
export const consulta = (caminho, params = {}) => {
  if (estatico) return import('./consultas.js').then((m) => m[caminho](params));
  const q = new URLSearchParams(Object.entries(params).filter(([, v]) => v !== '' && v != null && v !== false));
  return pedir(`consulta/${caminho}${q.size ? '?' + q : ''}`).then((r) => r.json());
};

/** Guarda a escolha da página no endereço, para o link abrir igual para outra pessoa. */
export function gravar(params) {
  if (!solta) return;
  const id = location.hash.slice(1).split('?')[0] || 'mesa';
  const q = new URLSearchParams(Object.entries(params).filter(([, v]) => v !== '' && v != null)).toString();
  history.replaceState(null, '', `#${id}${q ? '?' + q : ''}`);
}

// ---------------------------------------------------------------- exportar

export function entregar(blob, nome) {
  const a = h('a', { href: URL.createObjectURL(blob), download: nome });
  document.body.append(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 30000);
}
export function baixarCSV(nome, colunas, linhas) {
  const cel = (v, tipo) => {
    if (v == null) return '';
    if (tipo === 'numero') return String(v).replace('.', ',');
    const t = String(v);
    return /[;"\n]/.test(t) ? `"${t.replaceAll('"', '""')}"` : t;
  };
  const texto = [colunas.map((c) => cel(c[0])), ...linhas.map((l) => l.map((v, i) => cel(v, colunas[i][1])))].map((l) => l.join(';')).join('\r\n');
  entregar(new Blob(['\ufeff' + texto], { type: 'text/csv;charset=utf-8' }), `${fatia(nome)}.csv`);
}
export async function baixarExcel(nome, colunas, linhas, nota = '') {
  const r = await pedir('planilha', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ nome: fatia(nome), colunas, linhas, nota }) });
  entregar(await r.blob(), `${fatia(nome)}.xlsx`);
}
/** Botões CSV e Excel, este só com o servidor. `pegar` devolve [colunas, linhas], com colunas = [nome, tipo]. */
export function botoesExportar(nome, pegar, nota = '') {
  if (!solta) return [];
  return [
    h('button', { class: 'liga', type: 'button', onclick: () => baixarCSV(nome, ...pegar()) }, 'CSV'),
    estatico ? null : h('button', { class: 'liga', type: 'button', onclick: async (e) => {
      const b = e.currentTarget; b.disabled = true;
      try { await baixarExcel(nome, ...pegar(), nota); } catch (x) { alert(x.message); } finally { b.disabled = false; }
    } }, 'Excel'),
  ];
}

// ---------------------------------------------------------------- controles

export function segmentos({ rotulo, opcoes, valor, aoMudar, classe = 'segmentos' }) {
  const g = h('div', { class: classe, role: 'group', 'aria-label': rotulo }, opcoes.map(([v, nome]) =>
    h('button', { type: 'button', 'aria-pressed': String(v === valor), onclick: (e) => {
      if (e.currentTarget.getAttribute('aria-pressed') === 'true') return;
      for (const b of g.children) b.setAttribute('aria-pressed', String(b === e.currentTarget));
      aoMudar(v);
    } }, nome)));
  return h('div', { class: 'campo' }, h('span', {}, rotulo), g);
}
export function subabas({ rotulo, opcoes, valor, aoMudar }) {
  const g = h('div', { class: 'subabas', role: 'group', 'aria-label': rotulo }, opcoes.map(([v, nome]) =>
    h('button', { type: 'button', 'aria-pressed': String(v === valor), onclick: (e) => {
      for (const b of g.children) b.setAttribute('aria-pressed', String(b === e.currentTarget));
      aoMudar(v);
    } }, nome)));
  return g;
}
export function seletor({ rotulo, opcoes, valor, aoMudar }) {
  const opcao = ([v, nome]) => h('option', { value: v, selected: v === valor }, nome);
  return h('label', { class: 'campo' }, rotulo, h('select', { onchange: (e) => aoMudar(e.target.value) },
    opcoes.map((o) => (Array.isArray(o) ? opcao(o) : h('optgroup', { label: o.grupo }, o.itens.map(opcao))))));
}

/**
 * Botões que ligam e desligam cada um por si; um fica sempre ligado, e dois cliques deixam só ele. Com cor, o botão leva a chave da série e serve de legenda.
 * Com `todos`, o valor que quer dizer todos os outros, um clique troca, e Ctrl com clique soma mais um.
 */
export function alternar({ rotulo, opcoes, valor, aoMudar, classe = 'segmentos', todos }) {
  const lista = (c) => opcoes.map(([v]) => v).filter((v) => c.has(v));
  let ligados = lista(new Set(valor));
  const mostrar = () => opcoes.forEach(([v], i) => g.children[i].setAttribute('aria-pressed', String(ligados.includes(v))));
  const mudar = (c) => { const novos = lista(c); if (!novos.length || String(novos) === String(ligados)) return; ligados = novos; mostrar(); aoMudar(ligados); };
  const clicar = (v, e) => {
    const novos = new Set(todos == null || ((e.ctrlKey || e.metaKey || e.shiftKey) && v !== todos) ? ligados : []);
    if (!novos.delete(v)) novos.add(v);
    if (todos != null && v !== todos) novos.delete(todos);
    mudar(todos != null && novos.size === opcoes.length - 1 ? new Set([todos]) : novos);
  };
  const g = h('div', { class: classe, role: 'group', 'aria-label': rotulo }, opcoes.map(([v, nome, cor]) => h('button', { type: 'button', title: todos == null ? 'Dois cliques: só este' : 'Ctrl e clique: soma mais um',
    onclick: (e) => clicar(v, e), ondblclick: () => mudar(new Set([v])) }, cor ? h('i', { class: 'chave', style: { '--cor': cor } }) : null, nome)));
  mostrar();
  return g;
}
/** Lista de marcar que abre por cima da página. Nada marcado quer dizer todos. opcoes: [valor, nome, título do grupo que começa nela]. */
export function escolhas({ rotulo, todos, opcoes, valor, aoMudar }) {
  const marcados = new Set(valor), texto = () => (!marcados.size ? todos : marcados.size < 3 ? opcoes.filter(([v]) => marcados.has(v)).map(([, nome]) => nome).join(' + ') : `${marcados.size} de ${opcoes.length}`);
  const escolhido = h('span', {}, texto()), limpar = h('button', { type: 'button', class: 'liga', disabled: !marcados.size, onclick: () => { marcados.clear(); linhas.forEach((l) => { l.firstChild.checked = false; }); mudar(); } }, 'Desmarcar');
  const mudar = () => { escolhido.textContent = texto(); limpar.disabled = !marcados.size; aoMudar(opcoes.map(([v]) => v).filter((v) => marcados.has(v))); };
  const linhas = opcoes.map(([v, nome]) => h('label', {}, h('input', { type: 'checkbox', checked: marcados.has(v), onchange: (e) => { if (e.target.checked) marcados.add(v); else marcados.delete(v); mudar(); } }), nome));
  const grupos = opcoes.map(([, , grupo]) => (grupo ? h('b', {}, grupo) : null));
  const busca = opcoes.length > 12 ? h('input', { type: 'search', placeholder: 'Procurar', 'aria-label': `Procurar em ${rotulo}`, oninput: (e) => { const q = sem_acento(e.target.value); linhas.forEach((l, i) => { l.hidden = !sem_acento(opcoes[i][1]).includes(q); if (grupos[i]) grupos[i].hidden = Boolean(q); }); } }) : null;
  return h('div', { class: 'campo' }, h('span', {}, rotulo), h('details', { class: 'escolhas' }, h('summary', { title: `Escolher: ${rotulo}` }, escolhido), h('div', { class: 'abertas' }, busca, h('div', { class: 'linhas' }, linhas.flatMap((l, i) => [grupos[i], l])), limpar)));
}
const fecharEscolhas = (fora) => { for (const d of document.querySelectorAll('.escolhas[open]')) if (!fora || !d.contains(fora)) { d.open = false; if (!fora) d.firstChild.focus(); } };
addEventListener('pointerdown', (e) => fecharEscolhas(e.target));
addEventListener('keydown', (e) => { if (e.key === 'Escape') fecharEscolhas(); });

const ICONES = {
  bom: ['var(--bom)', 'M3 7.5l3 3 5-6.5'], atencao: ['var(--atencao)', null], critico: ['var(--critico)', 'M4 4l6 6M10 4l-6 6'],
  neutro: ['var(--tinta3)', 'M7 6.5v4M7 3.8v.2'],
};
/** Ícone de situação: sempre acompanhado de texto. */
export function icone(tipo) {
  const [cor, d] = ICONES[tipo];
  if (tipo === 'atencao') {
    return s('svg', { class: 'icone', viewBox: '0 0 14 14', 'aria-hidden': 'true' }, s('path', { d: 'M7 1l6.3 11.5H.7z', fill: cor }),
      s('path', { d: 'M7 5v3.6M7 10.4v.2', stroke: '#191919', 'stroke-width': 1.5, 'stroke-linecap': 'round' }));
  }
  return s('svg', { class: 'icone', viewBox: '0 0 14 14', 'aria-hidden': 'true' }, s('circle', { cx: 7, cy: 7, r: 7, fill: cor }),
    s('path', { d, stroke: '#fff', 'stroke-width': 1.6, fill: 'none', 'stroke-linecap': 'round', 'stroke-linejoin': 'round' }));
}
export const aviso = (tipo, ...conteudo) => h('div', { class: 'aviso' }, icone(tipo), h('div', {}, conteudo));
/** Título da página, para que serve e as referências do que ela mostra. */
export const cabeca = (nome, sub, chaves) => { const r = carimbo(chaves || []); return h('div', { class: 'cabeca' }, h('h1', {}, nome), sub ? h('p', { class: 'sub' }, sub) : null, r.length ? h('div', { class: 'refs' }, r) : null); };
export const secao = (nome, sub, ...filhos) => h('section', { class: 'secao' }, h('h2', {}, nome), sub ? h('p', { class: 'fino' }, sub) : null, filhos);
export const quadro = (nome, sub, ...filhos) => h('section', { class: 'quadro' }, h('div', { class: 'cab' }, h('h2', {}, nome), sub ? h('p', { class: 'fino' }, sub) : null), filhos);
/** Pé de um quadro: referência de data e hora, fonte e, se houver, botões. */
export const pe = (chaves, fonte, botoes) => { const r = carimbo(chaves || []), b = (botoes || []).filter(Boolean); return r.length || fonte || b.length ? h('div', { class: 'pe' }, r, fonte ? h('span', { class: 'fonte' }, fonte) : null, b.length ? h('span', { class: 'exportar' }, b) : null) : null; };

/** Troca o conteúdo mantendo o anterior esmaecido enquanto o novo carrega. */
export async function trocar(alvo, produzir) {
  const vez = (alvo._vez = (alvo._vez || 0) + 1);
  alvo.classList.add('espera');
  let novo;
  try { novo = await produzir(); } catch (e) {
    console.error(e);
    novo = aviso('atencao', e instanceof ErroDados ? e.message : 'Algo falhou ao montar esta parte da página. O detalhe está no console do navegador.');
  }
  if (alvo._vez !== vez) return; // o leitor já pediu outra coisa
  alvo.replaceChildren(...[novo].flat(Infinity).filter(Boolean));
  alvo.classList.remove('espera');
}

export const nivel = (pct, casas = 1) => h('span', { class: 'nivel' },
  h('span', { class: 'trilho', 'aria-hidden': 'true' }, h('i', { style: { width: `${Math.max(0, Math.min(100, pct))}%` } })), num(pct, casas) + '%');

// ---------------------------------------------------------------- tabela

/**
 * colunas: { id, nome, tipo: 'texto'|'numero'|'data', casas, sinal, ver(linha), valor(linha), grupo }
 * ordem: { id, desc }. Clique no título ordena.
 */
export function tabela({ colunas, linhas, ordem, max = 400, altura, aoClicar, escolhida, vazio = 'Nenhuma linha.', fixa = true, nome, nota, semOrdem, densa, ref }) {
  const valor = (c, l) => (c.valor ? c.valor(l) : l[c.id]);
  const mostrar = (c, l) => {
    if (c.ver) return c.ver(l);
    const v = valor(c, l);
    if (v == null || v === '') return '–';
    return c.tipo === 'numero' ? (c.sinal ? sinal(v, c.casas) : num(v, c.casas)) : c.tipo === 'data' ? data(v) : v;
  };
  let atual = ordem;
  const corpo = h('tbody');
  const resto = h('p', { class: 'fino', style: { 'margin-top': '8px' } });
  const ordenadas = () => {
    if (!atual) return linhas;
    const c = colunas.find((x) => x.id === atual.id);
    const k = atual.desc ? -1 : 1;
    return [...linhas].sort((a, b) => {
      const x = valor(c, a), y = valor(c, b);
      if (x == null || x === '') return y == null || y === '' ? 0 : 1; // vazio sempre no fim
      if (y == null || y === '') return -1;
      return k * (typeof x === 'number' && typeof y === 'number' ? x - y : String(x).localeCompare(String(y), 'pt-BR', { numeric: true }));
    });
  };
  const classe = (c, i) => [c.tipo === 'numero' ? 'n' : '', c.grupo && c.grupo !== colunas[i - 1]?.grupo ? 'inicio-grupo' : ''].join(' ').trim() || null;
  function preencher() {
    const todas = ordenadas();
    corpo.replaceChildren(...todas.slice(0, max).map((l) => {
      const abrir = aoClicar && (() => {
        corpo.querySelector('.escolhida')?.classList.remove('escolhida');
        tr.classList.add('escolhida');
        aoClicar(l);
      });
      const tr = h('tr', { class: [aoClicar && 'clica', escolhida?.(l) && 'escolhida'].filter(Boolean).join(' ') || null, onclick: abrir },
        colunas.map((c, i) => {
          const dentro = mostrar(c, l), texto = dentro?.textContent ?? dentro;
          return h(i || !fixa ? 'td' : 'th', { class: [classe(c, i), typeof texto === 'string' && texto.length < 26 && 'curto'].filter(Boolean).join(' ') || null, scope: !i && fixa ? 'row' : null },
            !i && aoClicar ? h('button', { type: 'button', class: 'liga', onclick: (e) => { e.stopPropagation(); abrir(); } }, dentro) : dentro);
        }));
      return tr;
    }));
    if (!todas.length) corpo.append(h('tr', {}, h('td', { colspan: colunas.length, class: 'vazio' }, vazio)));
    resto.hidden = todas.length <= max;
    resto.textContent = `Mostrando ${num(max)} de ${num(todas.length)} linhas.${solta && nome ? ' A exportação leva todas.' : ''}`;
    for (const th of titulos.children) {
      const c = th.dataset.id;
      if (atual?.id === c) th.setAttribute('aria-sort', atual.desc ? 'descending' : 'ascending'); else th.removeAttribute('aria-sort');
      th.querySelector('i')?.replaceChildren(atual?.id === c ? (atual.desc ? ' ↓' : ' ↑') : '');
    }
  }
  const titulos = h('tr', {}, colunas.map((c, i) => h('th', { class: classe(c, i), scope: 'col', 'data-id': c.id },
    semOrdem ? c.nome : h('button', { type: 'button', onclick: () => {
      atual = atual?.id === c.id ? { id: c.id, desc: !atual.desc } : { id: c.id, desc: c.tipo !== 'texto' && !!c.tipo };
      preencher();
    } }, c.nome, h('i', { style: { 'font-style': 'normal' }, 'aria-hidden': 'true' })))));
  const grupos = [];
  for (const c of colunas) {
    const u = grupos.at(-1);
    if (u && u.nome === (c.grupo || '')) u.n++; else grupos.push({ nome: c.grupo || '', n: 1 });
  }
  const tab = h('table', { class: [fixa && 'fixa', densa && 'densa'].filter(Boolean).join(' ') || null }, h('thead', {},
    grupos.some((g) => g.nome) ? h('tr', { class: 'grupos' }, grupos.map((g) => h(g.nome ? 'th' : 'td', { colspan: g.n, scope: g.nome ? 'colgroup' : null, class: g.nome ? 'inicio-grupo' : null }, g.nome))) : null,
    titulos), corpo);
  preencher();
  const saem = colunas.flatMap((c) => c.exporta || [c]);  // a coluna que mostra dois números em uma célula leva cada um na sua
  const rodape = pe(ref, nota, nome ? botoesExportar(nome,
    () => [saem.map((c) => [c.grupo ? `${c.grupo}: ${c.nome}` : c.nome, c.tipo || 'texto']), ordenadas().map((l) => saem.map((c) => valor(c, l) ?? null))], [nota, carimboTexto(ref || [])].filter(Boolean).join(' ')) : null);
  return h('div', {}, h('div', { class: 'rolagem', style: altura ? { 'max-height': altura } : null, tabindex: '0', role: 'region', 'aria-label': nome || 'Tabela' }, tab), resto, rodape);
}

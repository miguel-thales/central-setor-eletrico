// Catálogo: todos os conjuntos de ONS, CCEE e ANEEL, com abertura de arquivos na tela.
import { h, dados, consulta, num, data, sem_acento, estatico, segmentos, cabeca, tabela, trocar, gravar, aviso } from '../nucleo.js';

const FONTES = { ons: 'ONS', ccee: 'CCEE', aneel: 'ANEEL' };
const OPERACOES = { texto: [['contem', 'contém'], ['igual', 'igual a'], ['diferente', 'diferente de']], numero: [['igual', 'igual a'], ['minimo', 'a partir de'], ['maximo', 'até']], data: [['minimo', 'a partir de'], ['maximo', 'até'], ['igual', 'em']] };

/** Grade de um arquivo: busca, filtros, ordem, páginas e exportação. */
function grade(fonte, conj, rec, dicionario) {
  const q = { busca: '', filtros: [], ordem: '', desc: false, pagina: 0 }, base = `arquivo/${fonte}/${conj}/${rec.id}`;
  const alvo = h('div'), novo = h('div', { class: 'filtros', style: { margin: '12px 0' } }), pilulas = h('div', { class: 'opcoes', style: { 'margin-bottom': '10px' } });
  let colunas = null, espera;
  const params = () => ({ busca: q.busca, filtros: q.filtros.length ? JSON.stringify(q.filtros) : '' });
  const buscar = () => trocar(alvo, async () => {
    const r = await consulta(base, { ...params(), ordem: q.ordem, desc: q.desc, pagina: q.pagina });
    if (!colunas) { colunas = r.colunas; montarNovo(); }
    const ultima = Math.max(0, Math.ceil(r.total / r.por_pagina) - 1), ir = (p) => { q.pagina = p; buscar(); };
    const mostrar = (v, tipo) => (v == null || v === '' ? '–' : tipo === 'numero' && typeof v === 'number' ? new Intl.NumberFormat('pt-BR', { maximumFractionDigits: 6 }).format(v) : tipo === 'data' ? data(String(v)) + (String(v).slice(11, 16) && String(v).slice(11, 16) !== '00:00' ? ` ${String(v).slice(11, 16)}` : '') : String(v));
    const exp = (f) => `consulta/${base}/exportar.${f}?${new URLSearchParams(Object.entries(params()).filter(([, v]) => v))}`;
    return [
      h('div', { class: 'rolagem', style: { 'max-height': '60vh' }, tabindex: '0', role: 'region', 'aria-label': rec.nome }, h('table', {}, h('thead', {}, h('tr', {}, r.colunas.map((c) => h('th', { class: c.tipo === 'numero' ? 'n' : null, title: dicionario[c.nome] || null, 'aria-sort': q.ordem === c.nome ? (q.desc ? 'descending' : 'ascending') : null },
        h('button', { type: 'button', onclick: () => { q.desc = q.ordem === c.nome ? !q.desc : c.tipo !== 'texto'; q.ordem = c.nome; q.pagina = 0; buscar(); } }, c.nome, q.ordem === c.nome ? (q.desc ? ' ↓' : ' ↑') : ''))))),
      h('tbody', {}, r.linhas.length ? r.linhas.map((l) => h('tr', {}, l.map((v, i) => h('td', { class: r.colunas[i].tipo === 'numero' ? 'n' : null }, mostrar(v, r.colunas[i].tipo))))) : h('tr', {}, h('td', { class: 'vazio', colspan: r.colunas.length }, 'Nenhuma linha atende aos filtros.'))))),
      h('div', { class: 'paginas' }, h('span', { style: { 'margin-right': 'auto' } }, `${num(r.total)} linhas`),
        h('button', { class: 'botao', type: 'button', disabled: !q.pagina, onclick: () => ir(q.pagina - 1) }, 'Anterior'), `${num(q.pagina + 1)} de ${num(ultima + 1)}`, h('button', { class: 'botao', type: 'button', disabled: q.pagina >= ultima, onclick: () => ir(q.pagina + 1) }, 'Próxima'),
        h('a', { href: exp('csv'), download: '' }, 'CSV'), r.total <= 100000 ? h('a', { href: exp('xlsx'), download: '' }, 'Excel') : h('span', {}, 'Excel até 100 mil linhas')),
    ];
  });
  function montarNovo() {
    let col = colunas[0], op = OPERACOES[col.tipo][0][0];
    const valor = h('input', { type: 'text', 'aria-label': 'Valor do filtro', style: { width: '150px' }, onkeydown: (ev) => { if (ev.key === 'Enter') somar(); } });
    const ops = h('select', { 'aria-label': 'Condição', onchange: (ev) => { op = ev.target.value; } });
    const trocarOps = () => { ops.replaceChildren(...OPERACOES[col.tipo].map(([v, n]) => h('option', { value: v }, n))); op = OPERACOES[col.tipo][0][0]; valor.placeholder = col.tipo === 'data' ? 'dd/mm/aaaa' : ''; };
    const somar = () => { if (!valor.value.trim()) return; q.filtros.push([col.nome, op, valor.value.trim()]); valor.value = ''; q.pagina = 0; montarPilulas(); buscar(); };
    trocarOps();
    novo.replaceChildren(
      h('label', { class: 'campo' }, 'Buscar em todas as colunas', h('input', { type: 'search', oninput: (ev) => { clearTimeout(espera); espera = setTimeout(() => { q.busca = ev.target.value; q.pagina = 0; buscar(); }, 350); } })),
      h('div', { class: 'campo' }, h('span', {}, 'Filtrar por coluna'), h('div', { class: 'opcoes' }, h('select', { 'aria-label': 'Coluna', onchange: (ev) => { col = colunas.find((c) => c.nome === ev.target.value); trocarOps(); } }, colunas.map((c) => h('option', { value: c.nome }, c.nome))), ops, valor, h('button', { type: 'button', class: 'botao', onclick: somar }, 'Filtrar'))));
  }
  function montarPilulas() {
    pilulas.replaceChildren(...q.filtros.map((f, i) => h('span', { class: 'pilula' }, `${f[0]} ${Object.values(OPERACOES).flat().find(([v]) => v === f[1])[1]} ${f[2]}`, h('button', { type: 'button', 'aria-label': 'Tirar filtro', onclick: () => { q.filtros.splice(i, 1); q.pagina = 0; montarPilulas(); buscar(); } }, '×'))));
  }
  buscar();
  return h('div', {}, novo, pilulas, alvo);
}

async function detalhe(fonte, id, recurso, aoAbrir) {
  const c = await dados(`conjunto/${fonte}/${id}`);
  // O ONS publica cada período em três formatos: uma linha por arquivo, formatos lado a lado.
  const grupos = new Map();
  for (const r of c.recursos) { const k = r.nome; if (!grupos.has(k)) grupos.set(k, []); grupos.get(k).push(r); }
  const linhas = [...grupos].map(([nome, rs]) => ({ nome, modificado: rs.map((r) => r.modificado).sort().at(-1), rs, abre: ['PARQUET', 'CSV'].map((f) => rs.find((r) => r.formato === f)).find(Boolean) }));
  const painel = h('div');
  const abrir = (l) => {
    if (!l.abre || estatico) return;
    aoAbrir(l.abre.id);
    painel.replaceChildren(h('h2', { style: { 'margin-top': '24px' } }, l.nome), grade(fonte, id, l.abre, c.dicionario));
    painel.scrollIntoView({ block: 'start', behavior: 'smooth' });
  };
  const dic = Object.entries(c.dicionario);
  const direto = recurso && linhas.find((l) => l.abre?.id === recurso);
  if (direto) painel.replaceChildren(h('h2', { style: { 'margin-top': '24px' } }, direto.nome), grade(fonte, id, direto.abre, c.dicionario));
  return h('div', {},
    h('h2', {}, c.titulo), h('p', { class: 'fino', style: { margin: '2px 0 8px' } }, `${FONTES[fonte]} · ${id} · `, h('a', { href: c.pagina, target: '_blank', rel: 'noopener' }, 'página no portal'),
      c.licenca ? [' · licença ', c.licenca_url ? h('a', { href: c.licenca_url, target: '_blank', rel: 'noopener' }, c.licenca) : c.licenca] : null),
    c.descricao ? h('p', { style: { 'max-width': '90ch', 'margin-bottom': '12px' } }, c.descricao) : null,
    dic.length ? h('details', { style: { 'margin-bottom': '12px' } }, h('summary', {}, `Dicionário (${dic.length} colunas)`), h('dl', { class: 'ficha', style: { 'margin-top': '8px' } }, dic.flatMap(([k, v]) => [h('dt', {}, h('code', {}, k)), h('dd', {}, v)]))) : null,
    tabela({ linhas, max: 120, altura: '360px', ref: `catalogo.${fonte}`, ordem: { id: 'modificado', desc: true }, vazio: 'O portal não lista arquivos para este conjunto.',
      colunas: [{ id: 'nome', nome: 'Arquivo', tipo: 'texto', ver: (l) => (l.abre && !estatico ? h('button', { type: 'button', class: 'liga', onclick: () => abrir(l) }, l.nome) : l.nome) }, { id: 'modificado', nome: 'Modificado', tipo: 'data' },
        { id: 'formatos', nome: 'Baixar da fonte', tipo: 'texto', valor: (l) => l.rs.map((r) => r.formato).join(' '), ver: (l) => h('span', { class: 'opcoes' }, l.rs.map((r) => h('a', { href: r.url, target: '_blank', rel: 'noopener' }, r.formato || 'link'))) }] }),
    painel);
}

export default async function catalogo(params) {
  const lista = await dados('catalogo');
  const indice = lista.map((c) => ({ ...c, tudo: sem_acento([c.titulo, c.id, c.descricao, ...c.tags].join(' ')), nomeado: sem_acento(`${c.titulo} ${c.id}`) }));
  let fonte = FONTES[params.fonte] ? params.fonte : '', texto = params.busca || '', aberto = params.abrir || '';
  const itens = h('ul', { class: 'lista' }), conta = h('p', { class: 'fino', role: 'status', style: { margin: '0 0 8px' } });
  const lado = h('div', {}, aviso('neutro', 'Escolha um conjunto para ver a descrição, o dicionário e os arquivos.'));
  const guardar = (extra = {}) => gravar({ fonte, busca: texto, abrir: aberto, ...extra });
  const abrir = (c, recurso) => {
    aberto = `${c.fonte}/${c.id}`; guardar({ arquivo: recurso || '' });
    for (const b of itens.querySelectorAll('button')) b.setAttribute('aria-current', String(b.dataset.id === aberto));
    return trocar(lado, () => detalhe(c.fonte, c.id, recurso, (r) => guardar({ arquivo: r })));
  };
  const filtrar = () => {
    const termos = sem_acento(texto).split(/\s+/).filter(Boolean);
    // Quem tem os termos no nome vem antes de quem só os cita na descrição.
    const achados = indice.filter((c) => (!fonte || c.fonte === fonte) && termos.every((t) => c.tudo.includes(t))).map((c) => ({ c, p: termos.length && termos.every((t) => c.nomeado.includes(t)) ? 0 : 1 }))
      .sort((a, b) => a.p - b.p || a.c.titulo.localeCompare(b.c.titulo, 'pt-BR')).map((x) => x.c);
    conta.textContent = `${num(achados.length)} de ${num(lista.length)} conjuntos`;
    itens.replaceChildren(...achados.map((c) => h('li', {}, h('button', { type: 'button', 'data-id': `${c.fonte}/${c.id}`, 'aria-current': String(aberto === `${c.fonte}/${c.id}`), onclick: () => abrir(c) }, c.titulo,
      h('small', {}, `${FONTES[c.fonte]} · ${num(c.arquivos)} ${c.arquivos === 1 ? 'arquivo' : 'arquivos'}${c.modificado ? ` · ${data(c.modificado)}` : ''}`)))));
    if (!achados.length) itens.append(h('li', { class: 'vazio' }, 'Nenhum conjunto com essas palavras.'));
  };
  filtrar();
  const inicial = lista.find((c) => `${c.fonte}/${c.id}` === aberto);
  if (inicial) abrir(inicial, params.arquivo);
  let espera;
  return [
    cabeca('Catálogo', `${num(lista.length)} conjuntos de dados abertos: ${Object.entries(FONTES).map(([f, n]) => `${num(lista.filter((c) => c.fonte === f).length)} ${n}`).join(', ')}.`, Object.keys(FONTES).map((f) => `catalogo.${f}`)),
    h('div', { class: 'filtros', style: { 'margin-top': '0' } },
      h('label', { class: 'campo', style: { flex: '1 1 260px', 'max-width': '420px' } }, 'Buscar por nome, assunto ou descrição', h('input', { type: 'search', value: texto, placeholder: 'garantia física, restrição, tarifa', oninput: (ev) => { clearTimeout(espera); espera = setTimeout(() => { texto = ev.target.value; guardar(); filtrar(); }, 180); } })),
      segmentos({ rotulo: 'Fonte', valor: fonte, opcoes: [['', 'Todas'], ...Object.entries(FONTES)], aoMudar: (v) => { fonte = v; guardar(); filtrar(); } })),
    conta, h('div', { class: 'lado' }, itens, lado),
  ];
}

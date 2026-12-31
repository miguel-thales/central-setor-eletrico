// Séries: explorador livre, com agregação, comparação de anos, tabela e exportação.
import { h, dados, serie, num, data, mes, ms, iso, NOMES, SUBS, fatia, titulo, segmentos, seletor, cabeca, trocar, gravar, aviso, estatico, solta, ErroDados } from '../nucleo.js';
import { grafico } from '../graficos.js';
import { cartao, porAnoGrafico } from '../partes.js';

const FIXAS = { SIN: 'var(--tinta)', SE: 'var(--c1)', S: 'var(--c2)', NE: 'var(--c3)', N: 'var(--c4)' };
const SLOTS = Array.from({ length: 8 }, (_, i) => `var(--c${i + 1})`);
// Série que junta previsões: a referência é a rodada de cada modelo.
const RODADAS = { 'temperatura.prevista': ['temperatura.gefs', 'temperatura.ecmwf'], 'chuva.prevista': ['nmme', 'europeus'], 'clima.nino_previsto': ['nmme', 'europeus'] };
const FREQ = { D: 'diária', S: 'semanal', M: 'mensal', H: 'horária', T: 'a cada 30 minutos' };

/** Resume em semana operativa, mês ou ano. ENA em % sai da razão das somas, nunca da média de percentuais. */
export function agrupar(meta, d, como) {
  if (!como) return d;
  const chave = { semana: (x) => { const t = ms(x.slice(0, 10)); return iso(t + ((5 - new Date(t).getUTCDay() + 7) % 7) * 864e5); }, mes: (x) => `${x.slice(0, 7)}-01`, ano: (x) => `${x.slice(0, 4)}-01-01` }[como];
  const grupos = new Map();
  d.datas.forEach((x, i) => { const k = chave(x); if (!grupos.has(k)) grupos.set(k, []); grupos.get(k).push(i); });
  const idx = [...grupos.values()], ehENA = meta.id.startsWith('ena.');
  const soma = (campo, is, par) => is.reduce((a, i) => a + (d.campos[campo][i] != null && (!par || d.campos[par][i] != null) ? d.campos[campo][i] : 0), 0);
  const campos = {};
  for (const [k, c] of Object.entries(meta.campos)) {
    campos[k] = idx.map((is) => {
      if (ehENA && (k === 'pct' || k === 'arm_pct')) { const e = k === 'pct' ? 'mwmed' : 'arm_mwmed', m = soma('mlt', is, e); return m ? (100 * soma(e, is, 'mlt')) / m : null; }
      const v = is.map((i) => d.campos[k][i]).filter((x) => x != null);
      if (!v.length) return null;
      return c.agrega === 'ultimo' ? v.at(-1) : v.reduce((a, b) => a + b, 0) / (c.agrega === 'soma' ? 1 : v.length);
    });
  }
  return { ...d, datas: [...grupos.keys()], campos };
}

export default async function series(params) {
  const lista = await dados('series');
  if (!lista.length) throw new ErroDados('Ainda sem dados. Atualize a central para baixar.', 404);
  const grupos = [...new Set(lista.map((s) => s.grupo))].map((g) => ({ grupo: g, itens: lista.filter((s) => s.grupo === g).map((s) => [s.id, s.nome]) }));
  const achar = (id) => lista.find((s) => s.id === id);
  let meta = achar(params.id) || achar('ena.subsistema') || lista[0];
  const e = { dims: [], campos: [], periodo: params.periodo || '', agrupa: params.agrupa || '', modo: params.modo || 'tempo' };
  const fina = () => 'HT'.includes(meta.frequencia);
  const periodos = () => (fina() ? [['7d', '7 dias'], ['30d', '30 dias'], ['90d', '90 dias'], ['366d', '12 meses']] : [['90d', '90 dias'], ['366d', '12 meses'], ['1827d', '5 anos'], ['tudo', 'Tudo']]);
  const nomeDim = (d) => (meta.dimensao === 'Subsistema' || meta.dimensao === 'Submercado' ? NOMES[d] || d : ['NOAA', 'Monitor', 'UNIFEI'].includes(meta.fonte) && meta.dimensao !== 'Bacia' ? d : titulo(d)); // vêm em maiúsculas os nomes do ONS, da CCEE e da ANEEL, e as bacias são as do ONS
  const nomeFonte = () => (meta.fonte === 'Monitor' ? 'Monitor de teleconexões' : meta.fonte);
  function iniciar(p = {}) {
    e.dims = (p.dims || '').split(',').map((f) => meta.dims.find((d) => fatia(d) === f)).filter(Boolean).slice(0, 8);
    if (!e.dims.length) e.dims = [meta.dims[0]];
    e.campos = (p.campos || '').split(',').filter((c) => meta.campos[c]);
    if (!e.campos.length) e.campos = [Object.keys(meta.campos).includes('pct') ? 'pct' : Object.keys(meta.campos)[0]];
    if (!periodos().some(([v]) => v === e.periodo)) e.periodo = fina() ? '7d' : '366d';
  }
  iniciar(params);

  /** O mesmo arquivo que a página lê, para quem quer a série em um script. */
  const daqui = () => `import pandas as pd, requests\nd = requests.get("${new URL(`dados/serie/${meta.id}/${fatia(e.dims[0])}.json`, location.href)}").json()\ndf = pd.DataFrame(d["campos"], index=pd.to_datetime(d["datas"]))`;

  const controles = h('div'), alvo = h('div', { class: 'grade' }), nota = h('div', { style: { 'margin-top': '16px' } });
  const estado = () => ({ id: meta.id, dims: e.dims.map(fatia).join(','), campos: e.campos.join(','), periodo: e.periodo, agrupa: e.agrupa, modo: e.modo === 'tempo' ? '' : e.modo });
  // Subsistema tem cor fixa; os demais recebem a cor pela ordem de escolha.
  const cor = (d, i) => FIXAS[d] || SLOTS[i];

  const desenhar = () => {
    gravar(estado());
    return trocar(alvo, async () => {
      const anual = e.modo === 'anos' && !fina();
      const ds = await Promise.all(e.dims.map((d) => serie(meta.id, d, anual || e.periodo === 'tudo' ? '' : e.periodo)));
      const prontos = ds.map((d) => (anual ? d : agrupar(meta, d, e.agrupa)));
      const fonte = `${nomeFonte()}, ${meta.nome}`;
      // ENA bruta de um lugar só: o valor mais novo vai no alto do gráfico.
      const doAlto = (cs, k, quando) => {
        const c = cs.find((q) => q === 'mwmed' || q === 'pct'), v = c && meta.id.startsWith('ena.') ? prontos[k].campos[c] : null, i = v ? v.findLastIndex((q) => q != null) : -1;
        return i < 0 ? null : cartao({ nome: `${meta.campos[c].nome.replace(/ \(.*/, '')}, ${quando(ms(prontos[k].datas[i]))}`, valor: num(v[i], meta.campos[c].casas), unidade: meta.campos[c].unidade });
      };
      if (anual) {
        return e.dims.flatMap((dim, k) => e.campos.map((c) => { const f = meta.campos[c]; return porAnoGrafico({ d: prontos[k], ref: RODADAS[meta.id] || meta.id, campo: c, titulo: () => `${f.nome}, ${nomeDim(dim)}: ano contra ano`, sub: f.unidade, unidade: f.unidade, casas: f.casas, cor: 'var(--agua)', fonte, zero: false, antes: doAlto([c], k, data) }); }));
      }
      const formatoX = (t) => (e.agrupa === 'ano' ? String(new Date(t).getUTCFullYear()) : e.agrupa === 'mes' || (!e.agrupa && meta.frequencia === 'M') ? mes(t) : e.agrupa === 'semana' ? `Semana até ${data(t)}` : fina() && !e.agrupa ? `${data(t)} ${new Date(t).toISOString().slice(11, 16)}` : data(t));
      // Um painel por unidade: nunca dois eixos no mesmo gráfico.
      const unidades = [...new Set(e.campos.map((c) => meta.campos[c].unidade))];
      return unidades.map((u) => {
        const cs = e.campos.filter((c) => meta.campos[c].unidade === u);
        const datas = [...new Set(prontos.flatMap((d) => d.datas))].sort();
        const onde = prontos.map((d) => new Map(d.datas.map((x, i) => [x, i])));
        const combos = e.dims.flatMap((dim, k) => cs.map((c) => ({ dim, k, c }))).slice(0, 8), varios = e.dims.length > 1;
        const ss = combos.map(({ dim, k, c }, i) => ({
          nome: varios && cs.length > 1 ? `${nomeDim(dim)}: ${meta.campos[c].nome}` : varios ? nomeDim(dim) : meta.campos[c].nome,
          v: datas.map((x) => { const j = onde[k].get(x); return j == null ? null : prontos[k].campos[c][j]; }), cor: varios && cs.length === 1 ? cor(dim, i) : SLOTS[i], rotulo: combos.length <= 4,
        }));
        const g = grafico({ ref: RODADAS[meta.id] || meta.id, titulo: varios || cs.length > 1 ? `${meta.nome} (${u})` : `${meta.campos[cs[0]].nome}, ${nomeDim(e.dims[0])}`, sub: `${u}${e.agrupa ? { semana: ', por semana operativa (sábado a sexta)', mes: ', por mês', ano: ', por ano' }[e.agrupa] : `, ${FREQ[meta.frequencia]}`}`,
          unidade: u, casas: meta.campos[cs[0]].casas, altura: 340, antes: varios ? null : doAlto(cs, 0, formatoX), x: datas.map(ms), formatoX, series: ss, fonte, nome: `${meta.id} ${e.dims.join(' ')} ${e.agrupa}` });
        g.classList.add('largo');
        return g;
      });
    });
  };

  function montar() {
    const caixa = (nome, marcado, aoMudar) => h('label', {}, h('input', { type: 'checkbox', checked: marcado, onchange: (ev) => aoMudar(ev.target.checked, ev.target) }), nome);
    const alternar = (l, v, sim, alvoEl, ordem) => {
      const novo = sim ? [...l, v] : l.filter((x) => x !== v);
      if (!novo.length || novo.length > 8) { alvoEl.checked = !sim; return l; }
      return ordem ? ordem.filter((x) => novo.includes(x)) : novo;
    };
    const poucos = meta.dims.length <= 6;
    const locais = poucos
      ? h('div', { class: 'opcoes' }, meta.dims.map((d) => caixa(nomeDim(d), e.dims.includes(d), (sim, el) => { e.dims = alternar(e.dims, d, sim, el, meta.dims); desenhar(); })))
      : h('div', { class: 'opcoes' }, e.dims.map((d) => h('span', { class: 'pilula' }, nomeDim(d), e.dims.length > 1 ? h('button', { type: 'button', 'aria-label': `Tirar ${nomeDim(d)}`, onclick: () => { e.dims = e.dims.filter((x) => x !== d); montar(); desenhar(); } }, '×') : null)),
        h('select', { 'aria-label': `Escolher ${meta.dimensao}`, onchange: (ev) => { const d = ev.target.value; if (d && !e.dims.includes(d)) { e.dims = e.dims.length < 8 ? [...e.dims, d] : e.dims; montar(); desenhar(); } } }, h('option', { value: '' }, `Somar ${meta.dimensao.toLowerCase()}`), meta.dims.map((d) => h('option', { value: d }, nomeDim(d)))),
        h('select', { 'aria-label': `Trocar por ${meta.dimensao}`, onchange: (ev) => { if (ev.target.value) { e.dims = [ev.target.value]; montar(); desenhar(); } } }, h('option', { value: '' }, 'Ver só'), meta.dims.map((d) => h('option', { value: d }, nomeDim(d)))));
    controles.replaceChildren(
      h('div', { class: 'filtros', style: { 'margin-top': '0' } },
        seletor({ rotulo: 'Série', valor: meta.id, opcoes: grupos, aoMudar: (v) => { meta = achar(v); e.agrupa = ''; if (meta.frequencia !== 'D') e.modo = 'tempo'; iniciar(); montar(); desenhar(); } }),
        e.modo === 'anos' ? null : segmentos({ rotulo: 'Período', valor: e.periodo, opcoes: periodos(), aoMudar: (v) => { e.periodo = v; desenhar(); } }),
        e.modo === 'anos' || meta.frequencia === 'M' ? null : segmentos({ rotulo: 'Resumir por', valor: e.agrupa, opcoes: [['', 'Original'], ...(meta.frequencia === 'S' ? [] : [['semana', 'Semana']]), ['mes', 'Mês'], ['ano', 'Ano']], aoMudar: (v) => { e.agrupa = v; desenhar(); } }),
        meta.frequencia === 'D' ? segmentos({ rotulo: 'Ver', valor: e.modo, opcoes: [['tempo', 'No tempo'], ['anos', 'Ano contra ano']], aoMudar: (v) => { e.modo = v; montar(); desenhar(); } }) : null),
      h('div', { class: 'filtros', style: { 'margin-top': '0' } }, h('div', { class: 'campo' }, h('span', {}, meta.dimensao), locais),
        Object.keys(meta.campos).length > 1 ? h('div', { class: 'campo' }, h('span', {}, 'Medidas'), h('div', { class: 'opcoes' }, Object.entries(meta.campos).map(([k, c]) => caixa(`${c.nome} (${c.unidade})`, e.campos.includes(k), (sim, el) => { e.campos = alternar(e.campos, k, sim, el, Object.keys(meta.campos)); desenhar(); })))) : null));
    nota.replaceChildren(
      meta.nota ? aviso('neutro', meta.nota) : '',
      h('p', { class: 'fino' }, `${nomeFonte()}, conjunto ${meta.conjunto}. ${num(meta.linhas)} linhas, de ${data(meta.inicio)} a ${data(meta.fim)}, frequência ${FREQ[meta.frequencia]}.${estatico && fina() ? ' Aqui ficam só os últimos 12 meses.' : ''}`),
      solta ? h('details', { style: { 'margin-top': '8px' } }, h('summary', { class: 'fino' }, 'Usar em Python'), h('pre', { style: { 'margin-top': '8px' } }, estatico ? daqui() : `from central import serie\ndf = serie("${meta.id}", "${e.dims[0]}", de="2020-01-01")`)) : '');
  }
  montar();
  await desenhar();
  return [cabeca('Séries', `Escolha a série, o local e o período.${solta ? ' O endereço da página guarda a escolha.' : ''}`), controles, alvo, nota];
}

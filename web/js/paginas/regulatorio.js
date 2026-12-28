// Regulatório: decisões da Diretoria da ANEEL, expansão, leilões, tarifas, bandeiras e limites do PLD.
import { h, dados, serie, consulta, num, data, dia, mes, MESES, sem_acento, subabas, segmentos, seletor, cabeca, tabela, trocar, gravar, aviso, quadro } from '../nucleo.js';
import { grafico, matriz } from '../graficos.js';

// ---------------------------------------------------------------- decisões

/** Marca no texto os termos buscados, sem depender de acento. */
function destacar(texto, termos) {
  if (!termos.length || !texto) return texto;
  let plano = ''; const mapa = [];
  [...texto].forEach((c, i) => { for (const x of sem_acento(c) || ' ') { plano += x; mapa.push(i); } });
  const letras = [...texto], marcas = new Array(letras.length).fill(false);
  for (const t of termos) for (let i = plano.indexOf(t); i >= 0; i = plano.indexOf(t, i + 1)) for (let k = i; k < i + t.length; k++) marcas[mapa[k]] = true;
  const partes = [];
  letras.forEach((c, i) => { const u = partes.at(-1); if (u && u.m === marcas[i]) u.t += c; else partes.push({ m: marcas[i], t: c }); });
  return partes.map((p) => (p.m ? h('mark', {}, p.t) : p.t));
}

async function decisoes(params) {
  const f = await dados('decisoes-filtros');
  const q = { texto: params.busca || '', ano: params.ano || '', classe: params.classe || '', ato: params.ato || '', pagina: 0 };
  const lista = h('div');
  const buscar = () => {
    gravar({ aba: 'decisoes', busca: q.texto, ano: q.ano, classe: q.classe, ato: q.ato });
    return trocar(lista, async () => {
      const r = await consulta('decisoes', q);
      const termos = [...q.texto.matchAll(/"([^"]+)"|(\S+)/g)].map((m) => sem_acento(m[1] || m[2]));
      const ultima = Math.max(0, Math.ceil(r.total / r.por_pagina) - 1);
      const ir = (p) => { q.pagina = p; buscar(); lista.scrollIntoView({ block: 'start' }); };
      return [
        h('p', { class: 'fino', role: 'status' }, r.total ? `${num(r.total)} ${r.total === 1 ? 'item' : 'itens'}, do mais recente ao mais antigo` : 'Nada encontrado. Tente menos palavras: todas precisam aparecer no mesmo item.'),
        r.itens.map((i) => {
          const longo = (i.decisao || '').length > 520, p = h('p', {}, destacar(longo ? i.decisao.slice(0, 480) + '…' : i.decisao || 'Sem texto de decisão no arquivo da ANEEL.', termos));
          return h('article', { class: 'resultado' },
            h('div', { class: 'linha1' }, h('span', {}, data(i.data)), i.ato ? h('span', {}, `${i.ato}${i.numero ? ` nº ${i.numero}` : ''}`) : null, i.processo ? h('span', {}, `Processo ${i.processo}`) : null, i.relator ? h('span', {}, `Relatoria: ${i.relator}`) : null, i.classe ? h('span', {}, i.classe) : null),
            h('h3', {}, destacar(i.assunto || 'Sem assunto', termos)), p,
            longo ? h('button', { class: 'liga', type: 'button', onclick: (e) => { p.replaceChildren(...[destacar(i.decisao, termos)].flat()); e.currentTarget.remove(); } }, 'Ver texto completo') : null);
        }),
        r.total > r.por_pagina ? h('div', { class: 'paginas' },
          h('button', { class: 'botao', type: 'button', disabled: !q.pagina, onclick: () => ir(q.pagina - 1) }, 'Anteriores'), `Página ${num(q.pagina + 1)} de ${num(ultima + 1)}`,
          h('button', { class: 'botao', type: 'button', disabled: q.pagina >= ultima, onclick: () => ir(q.pagina + 1) }, 'Próximos')) : null,
      ];
    });
  };
  let espera;
  const mudar = (k) => (v) => { q[k] = v; q.pagina = 0; buscar(); };
  await buscar();
  return [
    h('p', { class: 'fino' }, `Pautas e atas das reuniões públicas da Diretoria, de set/2017 a ${data(f.ultima)}. Use aspas para buscar uma frase exata.`),
    h('div', { class: 'filtros', style: { 'margin-top': '12px' } },
      h('label', { class: 'campo', style: { flex: '1 1 280px', 'max-width': '460px' } }, 'Buscar', h('input', { type: 'search', value: q.texto, placeholder: 'constrained-off, "resposta da demanda"', oninput: (e) => { clearTimeout(espera); espera = setTimeout(() => mudar('texto')(e.target.value), 350); } })),
      seletor({ rotulo: 'Ano', valor: q.ano, opcoes: [['', 'Todos'], ...f.anos.map((a) => [String(a), String(a)])], aoMudar: mudar('ano') }),
      seletor({ rotulo: 'Assunto', valor: q.classe, opcoes: [['', 'Todos'], ...f.classes.map((c) => [c, c])], aoMudar: mudar('classe') }),
      seletor({ rotulo: 'Ato', valor: q.ato, opcoes: [['', 'Todos'], ...f.atos.map((c) => [c, c])], aoMudar: mudar('ato') })),
    lista,
  ];
}

// ---------------------------------------------------------------- expansão

const VIAB = [['Alta', 'var(--ordem3)'], ['Média', 'var(--ordem2)'], ['Baixa', 'var(--ordem1)'], ['Sem classificação', 'var(--neutro)']];
const FONTES = [['Hídrica', 'var(--agua)'], ['Fóssil', 'var(--termica)'], ['Eólica', 'var(--eolica)'], ['Solar', 'var(--solar)'], ['Biomassa', 'var(--c6)'], ['Nuclear', 'var(--c7)']];

function porCategoria(linhas, chaves, campo, categorias, extra) {
  const usadas = categorias.filter(([c]) => linhas.some((l) => l[campo] === c));
  return grafico({ ...extra, unidade: 'MW', tipoX: 'cat', x: chaves.map((_, i) => i), rotulos: chaves.map((c) => (c == null ? 'Sem data' : String(c))), nomeX: 'Ano', empilhar: true,
    series: usadas.map(([c, cor]) => ({ nome: c, cor, tipo: 'coluna', v: chaves.map((k) => linhas.filter((l) => (l.ano ?? null) === k && l[campo] === c).reduce((a, l) => a + (l.mw || 0), 0)) })) });
}

async function expansao() {
  const e = await dados('expansao'), anos = [...new Set(e.por_ano.map((l) => l.ano ?? null))].sort((a, b) => (a ?? 9999) - (b ?? 9999));
  const total = (v) => e.por_ano.filter((l) => l.viabilidade === v).reduce((a, l) => a + l.mw, 0);
  const maior = Math.max(...anos.filter(Boolean).map((a) => e.por_ano.filter((l) => l.ano === a && l.viabilidade === 'Média').reduce((s, l) => s + l.mw, 0)));
  const anoMaior = anos.find((a) => e.por_ano.filter((l) => l.ano === a && l.viabilidade === 'Média').reduce((s, l) => s + l.mw, 0) === maior);
  const anosLib = [...new Set(e.liberado_ano.map((l) => l.ano))].sort();
  return [
    h('p', { class: 'fino' }, `RALIE da ANEEL, referência de ${data(e.referencia)}. Viabilidade alta: ${num(total('Alta'))} MW; média: ${num(total('Média'))} MW; baixa: ${num(total('Baixa'))} MW.`),
    aviso('atencao', `${num(maior)} MW de viabilidade média estão concentrados em ${anoMaior}. Parece data-limite de outorga, e não previsão de obra: para a mesa, a leitura mais firme é a de viabilidade alta.`),
    h('div', { class: 'grade' },
      porCategoria(e.por_ano, anos, 'viabilidade', VIAB, { titulo: 'Expansão prevista por viabilidade', ref: 'aneel.expansao', sub: 'MW por ano previsto de operação comercial', fonte: 'ANEEL, RALIE' }),
      porCategoria(e.por_ano.filter((l) => l.viabilidade === 'Alta'), anos.filter((a) => a), 'fonte', FONTES, { titulo: 'Só viabilidade alta, por fonte', ref: 'aneel.expansao', sub: 'MW por ano previsto de operação comercial', fonte: 'ANEEL, RALIE' }),
      porCategoria(e.liberado_ano, anosLib, 'fonte', FONTES, { titulo: 'Potência liberada para operação comercial', ref: 'aneel.liberacoes', sub: `MW por ano. ${anosLib.at(-1)} até ${dia(e.liberadas[0]?.data || e.referencia)}.`, fonte: 'ANEEL, liberações para operação comercial' }),
      quadro('Últimas liberações', 'Operação comercial liberada nos últimos 90 dias', tabela({ linhas: e.liberadas, altura: '330px', nome: 'Liberações para operação comercial', ref: 'aneel.liberacoes', nota: 'Fonte: ANEEL',
        colunas: [{ id: 'usina', nome: 'Usina', tipo: 'texto', ver: (x) => h('div', { style: { 'min-width': '150px', 'white-space': 'normal' } }, x.usina) }, { id: 'data', nome: 'Data', tipo: 'data' }, { id: 'uf', nome: 'UF', tipo: 'texto' }, { id: 'fonte', nome: 'Fonte', tipo: 'texto' }, { id: 'mw', nome: 'MW', tipo: 'numero', casas: 1 }, { id: 'ambiente', nome: 'Ambiente', tipo: 'texto' }] })),
      h('div', { class: 'largo' }, quadro('Próximas entradas com viabilidade alta', 'Uma linha por usina e data prevista', tabela({ linhas: e.proximas, altura: '420px', nome: 'Próximas entradas', ref: 'aneel.expansao', nota: 'Fonte: ANEEL, RALIE',
        colunas: [{ id: 'usina', nome: 'Usina', tipo: 'texto' }, { id: 'previsao', nome: 'Previsão', tipo: 'data' }, { id: 'uf', nome: 'UF', tipo: 'texto' }, { id: 'fonte', nome: 'Fonte', tipo: 'texto' }, { id: 'mw', nome: 'MW', tipo: 'numero', casas: 1 }, { id: 'obra', nome: 'Obra', tipo: 'texto' }, { id: 'ceg', nome: 'CEG', tipo: 'texto' }] })))),
  ];
}

// ---------------------------------------------------------------- leilões

async function leiloes() {
  const l = await dados('leiloes');
  const bloco = (ref, nome, linhas, filtrar, colunas, chaves) => {
    const alvo = h('div');
    const ver = (t = '') => {
      const termos = sem_acento(t).split(/\s+/).filter(Boolean);
      alvo.replaceChildren(tabela({ colunas, max: 200, altura: '460px', nome, ref, nota: 'Fonte: ANEEL, resultado de leilões',
        linhas: linhas.filter((x) => { const tudo = sem_acento(chaves.map((k) => x[k] ?? '').join(' ')); return termos.every((p) => tudo.includes(p)); }) }));
    };
    ver();
    let espera;
    return h('div', { class: 'largo' }, quadro(nome, `${num(linhas.length)} resultados, até ${data(linhas[0].data)}`,
      h('label', { class: 'campo', style: { 'max-width': '360px', margin: '0 0 10px' } }, `Filtrar por ${filtrar}`, h('input', { type: 'search', oninput: (e) => { clearTimeout(espera); espera = setTimeout(() => ver(e.target.value), 200); } })), alvo));
  };
  return h('div', { class: 'grade' },
    bloco('aneel.leiloes_geracao', 'Leilões de geração', l.geracao, 'usina, vencedor, fonte, UF ou tipo', [
      { id: 'usina', nome: 'Usina', tipo: 'texto' }, { id: 'data', nome: 'Data', tipo: 'data' }, { id: 'tipo', nome: 'Tipo', tipo: 'texto' }, { id: 'fonte', nome: 'Fonte', tipo: 'texto' }, { id: 'uf', nome: 'UF', tipo: 'texto' },
      { id: 'mw', nome: 'Potência, MW', tipo: 'numero', casas: 1 }, { id: 'energia_mwmed', nome: 'Energia vendida, MWmed', tipo: 'numero', casas: 1 }, { id: 'preco', nome: 'Preço, R$/MWh', tipo: 'numero', casas: 2 }, { id: 'preco_teto', nome: 'Teto, R$/MWh', tipo: 'numero', casas: 2 },
      { id: 'anos', nome: 'Contrato, anos', tipo: 'numero' }, { id: 'vencedor', nome: 'Vencedor', tipo: 'texto' }], ['usina', 'vencedor', 'fonte', 'uf', 'tipo', 'leilao']),
    bloco('aneel.leiloes_transmissao', 'Leilões de transmissão', l.transmissao, 'empreendimento, vencedor, UF ou leilão', [
      { id: 'leilao', nome: 'Leilão', tipo: 'texto' }, { id: 'data', nome: 'Data', tipo: 'data' }, { id: 'lote', nome: 'Lote', tipo: 'numero' }, { id: 'uf', nome: 'UF', tipo: 'texto' },
      { id: 'empreendimento', nome: 'Empreendimento', tipo: 'texto', ver: (x) => h('div', { style: { 'min-width': '240px', 'max-width': '560px' } }, x.empreendimento) },
      { id: 'km', nome: 'Linhas, km', tipo: 'numero' }, { id: 'investimento_mi', nome: 'Investimento, R$ mi', tipo: 'numero', casas: 1 }, { id: 'rap_edital_mi', nome: 'RAP do edital, R$ mi', tipo: 'numero', casas: 1 }, { id: 'rap_mi', nome: 'RAP vencedora, R$ mi', tipo: 'numero', casas: 1 },
      { id: 'vencedor', nome: 'Vencedor', tipo: 'texto' }], ['empreendimento', 'vencedor', 'uf', 'leilao']));
}

// ---------------------------------------------------------------- tarifas

async function tarifas(params) {
  const f = await dados('tarifas-filtros');
  const q = { agente: f.agentes.includes(params.agente) ? params.agente : 'ELETROPAULO', subgrupo: params.subgrupo || 'A4', base: 'Tarifa de Aplicação' };
  if (!f.agentes.includes(q.agente)) q.agente = f.agentes[0];
  const alvo = h('div');
  const buscar = () => {
    gravar({ aba: 'tarifas', agente: q.agente, subgrupo: q.subgrupo });
    return trocar(alvo, async () => {
      const l = await consulta('tarifas', q);
      // Coluna em que nada se aplica não aparece; nas outras, “não se aplica” vira traço.
      const detalhes = [['classe', 'Classe'], ['subclasse', 'Subclasse'], ['detalhe', 'Detalhe'], ['acessante', 'Acessante']]
        .map(([id, nome]) => ({ id, nome, tipo: 'texto', valor: (x) => (x[id] === 'Não se aplica' ? '' : x[id]) })).filter((c) => l.some(c.valor));
      return [
        l.length ? h('p', { class: 'fino', style: { 'margin-bottom': '8px' } }, `${l[0].resolucao}. Vigência de ${data(l[0].inicio)} a ${data(l[0].fim)}. Sem tributos.`) : null,
        tabela({ linhas: l, altura: '600px', nome: `Tarifas ${q.agente} ${q.subgrupo}`, ref: 'aneel.tarifas', nota: 'Fonte: ANEEL, tarifas homologadas das distribuidoras', vazio: 'Sem tarifa vigente para esta combinação.',
          colunas: [{ id: 'modalidade', nome: 'Modalidade', tipo: 'texto' }, { id: 'subgrupo', nome: 'Subgrupo', tipo: 'texto' }, { id: 'posto', nome: 'Posto', tipo: 'texto', valor: (x) => (x.posto === 'Não se aplica' ? '' : x.posto) }, { id: 'unidade', nome: 'Unidade', tipo: 'texto', valor: (x) => `R$/${x.unidade}` }, { id: 'tusd', nome: 'TUSD', tipo: 'numero', casas: 2 }, { id: 'te', nome: 'TE', tipo: 'numero', casas: 2 }, ...detalhes] }),
      ];
    });
  };
  const mudar = (k) => (v) => { q[k] = v; buscar(); };
  await buscar();
  return [
    h('p', { class: 'fino' }, 'Tarifas vigentes hoje, pelo nome que a ANEEL usa. A Enel São Paulo aparece como ELETROPAULO.'),
    h('div', { class: 'filtros', style: { 'margin-top': '12px' } },
      seletor({ rotulo: 'Distribuidora', valor: q.agente, opcoes: f.agentes.map((a) => [a, a]), aoMudar: mudar('agente') }),
      seletor({ rotulo: 'Subgrupo', valor: q.subgrupo, opcoes: [['', 'Todos'], ...f.subgrupos.map((a) => [a, a])], aoMudar: mudar('subgrupo') }),
      segmentos({ rotulo: 'Base', valor: q.base, opcoes: [['Tarifa de Aplicação', 'Aplicação'], ['Base Econômica', 'Econômica']], aoMudar: mudar('base') })), alvo,
  ];
}

// ---------------------------------------------------------------- bandeiras e limites

const BANDEIRAS = [['Verde', 'var(--bom)', 'V'], ['Amarela', 'var(--atencao)', 'A'], ['Vermelha 1', 'var(--serio)', 'V1'], ['Vermelha 2', 'var(--critico)', 'V2'], ['Escassez hídrica', '#7a1f20', 'E']];
async function bandeiras() {
  const [d, lim] = await Promise.all([serie('bandeira.mensal', 'Brasil'), dados('limites')]);
  const por = new Map(d.datas.map((x, i) => [x.slice(0, 7), i])), anos = [...new Set(d.datas.map((x) => x.slice(0, 4)))].sort();
  return h('div', { class: 'grade' },
    matriz({ titulo: 'Bandeira tarifária acionada', ref: 'bandeira.mensal', sub: `Por mês de competência, até ${mes(d.datas.at(-1))}`, fonte: 'ANEEL, bandeiras tarifárias', linhas: anos, colunas: MESES, classes: BANDEIRAS.map(([n, cor]) => ({ nome: n, cor })), tipo: 'texto',
      celula: (i, j) => {
        const k = por.get(`${anos[i]}-${String(j + 1).padStart(2, '0')}`);
        if (k == null) return null;
        const [n, cor, letra] = BANDEIRAS[d.campos.nivel[k]], a = d.campos.adicional[k];
        return { cor, valor: n, texto: letra, tinta: d.campos.nivel[k] >= 3 ? '#fff' : '#191919', dica: [[n, 'bandeira'], [num(a, 2), 'R$/MWh de adicional']] };
      } }),
    quadro('Limites do PLD', 'R$/MWh, por ano de vigência', tabela({ linhas: [...lim].reverse(), semOrdem: true, nome: 'Limites do PLD', ref: 'limites',
      nota: 'Tabela mantida à mão em referencias/limites_pld.csv: a ANEEL não publica estes valores em dados abertos. Cada ano leva à notícia ou ao documento de onde veio; confirme no ato da ANEEL antes de usar em contrato.',
      colunas: [{ id: 'ano', nome: 'Ano', tipo: 'texto' }, { id: 'minimo', nome: 'Piso', tipo: 'numero', casas: 2 }, { id: 'maximo_estrutural', nome: 'Teto estrutural', tipo: 'numero', casas: 2 }, { id: 'maximo_horario', nome: 'Teto horário', tipo: 'numero', casas: 2 }, { id: 'ato', nome: 'Ato', tipo: 'texto', ver: (l) => h('a', { href: l.fonte, target: '_blank', rel: 'noopener' }, l.ato) }] })));
}

const ABAS = { decisoes: ['Decisões da Diretoria', decisoes], expansao: ['Expansão da oferta', expansao], leiloes: ['Leilões', leiloes], tarifas: ['Tarifas', tarifas], bandeiras: ['Bandeiras e limites do PLD', bandeiras] };
export default async function regulatorio(params) {
  let aba = ABAS[params.aba] ? params.aba : 'decisoes';
  const alvo = h('div');
  const abrir = (p = {}) => trocar(alvo, () => ABAS[aba][1](p));
  await abrir(params);
  return [cabeca('Regulatório', 'Decisões da ANEEL, expansão da oferta, leilões, tarifas, bandeiras e limites do PLD.', ['aneel.decisoes', 'aneel.expansao', 'aneel.tarifas']), subabas({ rotulo: 'Assunto', valor: aba, opcoes: Object.entries(ABAS).map(([k, [n]]) => [k, n]), aoMudar: (v) => { aba = v; gravar({ aba }); abrir(); } }), alvo];
}

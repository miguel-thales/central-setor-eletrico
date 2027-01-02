// Gráficos e avisos usados em mais de uma página.
import { h, serie, dados, num, data, dia, mes, ms, aviso, faltantes, secao, NOMES, SUBS } from './nucleo.js';
import { grafico, pequenos, porAno, porMes, razaoMLT } from './graficos.js';

const DIAS = Array.from({ length: 366 }, (_, i) => i);
const BISSEXTO = 59; // 29/02: a média só dos anos que têm esse dia faria um dente na linha, que passa direto
/** Os outros lugares onde o assunto continua: veja(['forma', 'Forma do preço'], …). */
export const veja = (...paginas) => secao('Veja também', null, h('p', {}, paginas.flatMap(([rota, nome], i) => [i ? ' · ' : null, h('a', { href: `#${rota}` }, nome)])));
/** Quadro que ocupa a linha inteira da grade. */
export const largo = (el) => { el.classList.add('largo'); return el; };
const media = (v) => { const n = v.filter((x) => x != null); return n.length ? n.reduce((a, b) => a + b, 0) / n.length : null; };

/** O endereço do Acervo da CCEE, onde sai o deck do DESSEM. */
export const acervo = () => h('a', { href: 'https://www.ccee.org.br/web/guest/acervo-ccee', target: '_blank', rel: 'noopener' }, 'Acervo da CCEE');
/** Uma tabela com título próprio, quando ela vem logo depois de outra. */
export const comTitulo = (titulo, tab) => h('div', {}, h('h3', { style: { 'margin-bottom': '8px' } }, titulo), tab);
/** A coluna da antecedência no teste com o deck. Quando ele só tem sábados, cada antecedência é sempre o mesmo dia da semana. */
export const antecedencia = (e, nome = 'Antecedência') => ({ id: 'k', nome, tipo: 'texto', valor: (l) => `${l.k === 1 ? '1 dia' : `${l.k} dias`}${e.so_sabado ? `, ${['sáb', 'dom', 'seg', 'ter', 'qua', 'qui', 'sex'][l.k % 7]}` : ''}` });

/** Ano corrente contra o passado, por dia do ano, com média e extremos. */
export function porAnoGrafico({ d, ref = d.id, campo, titulo, sub, unidade, casas = 1, cor = 'var(--agua)', fonte, desde, zero = true, nota, suavizar, altura, antes, valorNaPonta }) {
  let v = d.campos[campo];
  if (suavizar) v = v.map((x, i) => (i >= suavizar - 1 && x != null ? media(v.slice(i - suavizar + 1, i + 1)) : null));
  const anos = porAno(d.datas, v);
  const lista = [...anos.keys()].filter((a) => !desde || a >= desde).sort((a, b) => a - b);
  const atual = lista.at(-1), passados = lista.slice(0, -1);
  const pct = unidade.startsWith('%') ? '%' : '', fim = v.findLastIndex((x) => x != null);
  const series = [{ nome: String(atual), v: anos.get(atual), cor, rotulo: valorNaPonta && fim >= 0 ? [num(v[fim], casas) + pct, data(d.datas[fim])] : true, largura: 2.5 }]; // a data diz também o ano da linha
  if (passados.length) series.push({ nome: String(passados.at(-1)), v: anos.get(passados.at(-1)), cor: 'var(--contexto)' });
  if (passados.length > 4) series.push({ nome: `Média ${passados[0]}–${passados.at(-1)}`, v: DIAS.map((i) => (i === BISSEXTO ? null : media(passados.map((a) => anos.get(a)[i])))), cor: 'var(--tinta2)', traco: true, largura: 1.5 });
  const antigos = passados.slice(0, -1);
  return grafico({
    titulo: titulo(atual), sub, altura, antes, unidade, casas, fonte, ref, nota, zero, tipoX: 'ano', x: DIAS, series,
    fundo: antigos.map((a) => ({ nome: String(a), v: anos.get(a) })), nomeFundo: antigos.length > 1 ? `${antigos[0]} a ${antigos.at(-1)}` : String(antigos[0]),
    extra: passados.length > 4 ? (i) => {
      const p = passados.map((a) => [anos.get(a)[i], a]).filter(([x]) => x != null).sort((a, b) => a[0] - b[0]);
      return p.length ? [[num(p.at(-1)[0], casas) + pct, `maior, em ${p.at(-1)[1]}`], [num(p[0][0], casas) + pct, `menor, em ${p[0][1]}`]] : [];
    } : null,
  });
}

export async function ear(id, dim, nome) {
  return porAnoGrafico({ d: await serie(id, dim), campo: 'pct', altura: 292, valorNaPonta: true, titulo: (a) => `EAR ${nome}: ${a} contra os anos anteriores`, sub: '% da energia armazenável máxima, por dia do ano', unidade: '% do máximo', fonte: 'ONS, EAR diário' });
}

/** O valor mais novo de um gráfico, no alto dele, à esquerda. `ao`: o que fica à direita, como a legenda. */
export const cartao = ({ nome, valor, unidade, contra }, ao) => h('div', { class: 'topo-do-grafico' }, h('div', { class: 'cartao' }, h('span', { class: 'nome' }, nome), h('span', { class: 'valor' }, valor, ' ', h('small', {}, unidade)), contra ? h('span', { class: 'contra' }, contra) : null), ao);

export async function enaMensal(id, dim, nome, { meses = 24, altura } = {}) {
  const d = await serie(id, dim);
  const m = [...porMes(d.datas, null, razaoMLT(d.campos))].filter(([, v]) => v != null).slice(-meses);
  const fim = d.datas.at(-1);
  return grafico({
    titulo: `ENA ${nome} por mês`, ref: id, sub: `% da MLT. O último mês vai até ${dia(fim)}.`, unidade: '% da MLT', casas: 0, altura, fonte: 'ONS, ENA diária', nomeX: 'Mês',
    antes: m.length ? cartao({ nome: `ENA bruta em ${mes(m.at(-1)[0])}, até ${dia(fim)}`, valor: num(m.at(-1)[1]), unidade: '% da MLT', contra: m.length > 1 ? `Mês anterior: ${num(m.at(-2)[1])}%` : null }) : null,
    x: m.map(([k]) => ms(`${k}-01`)), series: [{ nome: 'ENA bruta', v: m.map(([, v]) => v), cor: 'var(--agua)', tipo: 'coluna' }],
    refs: [{ nome: 'MLT', valor: 100 }], formatoX: (t) => (mes(t) === mes(fim) ? `${mes(t)}, até ${dia(fim)}` : mes(t)),
  });
}

export const FONTES_GERACAO = [['hidraulica', 'Hidráulica', 'var(--agua)'], ['termica', 'Térmica', 'var(--termica)'], ['eolica', 'Eólica', 'var(--eolica)'], ['solar', 'Solar', 'var(--solar)']];

/** Geração empilhada por fonte e carga. Períodos longos viram médias por semana. */
export async function geracao(dim, nome, dias = 30) {
  const d = await serie('balanco.diario', dim, `${dias}d`);
  const campos = [...FONTES_GERACAO, ['carga', 'Carga', 'var(--tinta)']];
  const falta = faltantes(d.datas), semanal = dias > 100, calendario = [...d.datas, ...falta].sort(), linha = calendario.map((q) => d.datas.indexOf(q));
  let x = calendario.map(ms), v = Object.fromEntries(campos.map(([k]) => [k, linha.map((i) => (i < 0 ? null : d.campos[k][i]))]));
  // Dia em que a soma das fontes não fecha com a carga: o arquivo do ONS veio sem parte da geração.
  const soma = (i) => FONTES_GERACAO.reduce((a, [k]) => a + (d.campos[k][i] || 0), 0) - (d.campos.intercambio[i] || 0);
  const abertos = d.datas.filter((_, i) => d.campos.carga[i] && Math.abs(soma(i) - d.campos.carga[i]) > 0.02 * d.campos.carga[i]);
  const nota = [abertos.length ? `Geração incompleta no arquivo do ONS em ${abertos.map(data).join(', ')}: a soma das fontes não fecha com a carga.` : '',
    falta.length ? `Sem dia completo no arquivo do ONS: ${falta.length > 6 ? `${falta.length} dias` : falta.map(dia).join(', ')}. ${semanal ? 'A média da semana usa os outros dias.' : 'O espaço vazio não é geração zero.'}` : ''].filter(Boolean).join(' ') || null;
  if (semanal) {
    const n = Math.floor(x.length / 7), ini = x.length - n * 7, faixa = (a, i) => a.slice(ini + i * 7, ini + i * 7 + 7);
    v = Object.fromEntries(campos.map(([k]) => [k, Array.from({ length: n }, (_, i) => media(faixa(v[k], i)))]));
    x = Array.from({ length: n }, (_, i) => faixa(x, i)[0]);
  }
  return grafico({
    titulo: `Geração por fonte e carga, ${nome}`, ref: 'balanco.diario', sub: `MWmed por ${semanal ? 'semana' : 'dia'}, até ${data(d.datas.at(-1))}. A diferença entre a pilha e a carga é o intercâmbio.`,
    unidade: 'MWmed', fonte: 'ONS, balanço de energia', nota, x, empilhar: true, formatoX: semanal ? (t) => `Semana de ${data(t)}` : null,
    series: campos.map(([k, n, cor]) => ({ nome: n, v: v[k], cor, tipo: k === 'carga' ? 'linha' : 'coluna' })),
  });
}

/** Um painel por subsistema, na mesma escala: linhas quase iguais não se escondem. */
export async function porSubsistema({ id, campo, medida, periodo, titulo, sub, fonte, nota, unidade = 'R$/MWh', casas = 2, cor = 'var(--tinta)', degrau, refs, corte, semanal }) {
  const ds = await Promise.all(SUBS.map((q) => serie(id, q, periodo)));
  const formato = (t) => (semanal ? `Semana até ${data(t)}` : t % 864e5 || id.includes('horario') ? `${dia(t)} ${new Date(t).toISOString().slice(11, 16)}` : data(t));
  return pequenos({
    titulo, sub, fonte, nota, ref: id, itens: SUBS.map((q, k) => {
      const n = corte ? Math.max(0, ds[k].datas.length - corte) : 0;
      return { titulo: NOMES[q], x: ds[k].datas.slice(n).map(ms), unidade, casas, refs, zero: true, formatoX: formato, series: [{ nome: medida, v: ds[k].campos[campo].slice(n), cor, degrau }] };
    }),
  });
}

export async function avisoPLD() {
  const [st, lista] = await Promise.all([dados('situacao'), dados('series')]);
  if (lista.some((x) => x.id === 'pld.diario')) return null;
  const c = st.fontes.find((f) => f.id === 'ccee'), p = c?.pausa;
  return aviso('atencao', h('strong', {}, 'Sem PLD por enquanto. '),
    p ? `A CCEE bloqueou o acesso desta rede em ${dia(p.desde)} às ${p.desde.slice(11, 16)}. ` : 'Os arquivos da CCEE ainda não foram baixados. ',
    'Os preços mostrados são CMO, publicados pelo ONS, que não têm piso nem teto. ', p ? h('a', { href: '#fontes' }, 'Ver o bloqueio e o que pedir à TI') : null);
}

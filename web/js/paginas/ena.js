// ENA por ano hidrológico: cada ano sobre os mesmos dias, com filtro de submercado, bacia, usina, mês e ano.
// A série inteira de cada local vem pronta (central/ena.py). A conta do que a pessoa escolhe é feita aqui.
import { h, dados, num, sinal, ms, data, dia, hora, MESES, CURTOS, SUBS, titulo, segmentos, alternar, escolhas, cabeca, secao, tabela, aviso, trocar, gravar } from '../nucleo.js';
import { grafico, matriz } from '../graficos.js';
import { cartao, largo, veja } from '../partes.js';
import { de, fatos, notas, opcional } from '../clima/comum.js';

const DIA = 864e5, TODOS = ['SIN', ...SUBS];
// Os meses (0 = janeiro) na ordem do ano hidrológico. Fevereiro tem sempre 29 lugares: a mesma data cai no mesmo lugar em todos os anos.
const ORDEM = [9, 10, 11, 0, 1, 2, 3, 4, 5, 6, 7, 8], TAMANHO = [31, 29, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31], INICIO = [];
ORDEM.reduce((soma, m) => { INICIO[m] = soma; return soma + TAMANHO[m]; }, 0);
// A cor é do ano: a primeira do ano corrente, as outras dali para trás. Desligar um não muda a cor dos demais.
const CORES = ['var(--agua)', 'var(--c2)', 'var(--c3)', 'var(--c4)', 'var(--c5)', 'var(--c6)', 'var(--c7)'], OUTRO = 'var(--c8)';

const dois = (n) => String(n % 100).padStart(2, '0'), nomeAno = (a) => `${dois(a)}-${dois(a + 1)}`;
const anoDe = (t) => { const d = new Date(t); return d.getUTCFullYear() - (d.getUTCMonth() < 9 ? 1 : 0); };
const lugarDe = (t) => { const d = new Date(t); return INICIO[d.getUTCMonth()] + d.getUTCDate() - 1; };
const mesDe = (p) => ORDEM.findLast((m) => INICIO[m] <= p), diaDe = (p) => `${dois(p - INICIO[mesDe(p)] + 1)}/${dois(mesDe(p) + 1)}`;
const lugaresDo = (m) => Array.from({ length: TAMANHO[m] }, (_, i) => INICIO[m] + i);
const bissexto = (a) => new Date(Date.UTC(a, 1, 29)).getUTCMonth() === 1, FEV29 = INICIO[1] + 28;
/** Os meses escolhidos em blocos de meses seguidos. */
const blocos = (meses) => ORDEM.reduce((b, m, k) => { if (meses.includes(m)) { if (k && meses.includes(ORDEM[k - 1])) b.at(-1).push(m); else b.push([m]); } return b; }, []);
/** "out a dez", "jan, fev e mai". */
function descrever(meses) {
  const partes = blocos(meses).flatMap((b) => (b.length > 2 ? `${MESES[b[0]]} a ${MESES[b.at(-1)]}` : b.map((m) => MESES[m]))), fim = partes.pop();
  return meses.length === 12 ? 'ano inteiro' : partes.length ? `${partes.join(', ')} e ${fim}` : fim;
}
// O arquivo escreve "S.DO FACÃO" e "ITÁ": o ponto ganha espaço, e nome de três letras não é sigla.
const nomeDo = (l) => (l.nivel === 'submercado' ? CURTOS[l.nome] : `${l.nome.length > 3 ? titulo(l.nome.replace(/\.(?=\S)/g, '. ')) : l.nome[0] + l.nome.slice(1).toLowerCase()}${l.parte ? ` (${CURTOS[l.sub]})` : ''}`);
const emOrdem = (lista) => [...lista].sort((a, b) => nomeDo(a).localeCompare(nomeDo(b), 'pt-BR', { numeric: true }));

// ---------------------------------------------------------------- contas

const parte = (v, mlt) => (v != null && mlt ? (100 * v) / mlt : null);
/** A soma dos locais escolhidos, dia a dia. A MLT conta só quem tem ENA no dia. */
async function somar(ids) {
  const partes = await Promise.all(ids.map((id) => dados(`ena-local/${id}`))), n = Math.max(...partes.map((p) => p.v.length));
  const v = Array(n).fill(null), mlt = Array(n).fill(null);
  for (const p of partes) {
    let k = 0;
    p.v.forEach((x, i) => {
      while (p.mlt[k + 1]?.[0] <= i) k++;
      if (x == null) return;
      v[i] = (v[i] ?? 0) + x; mlt[i] = (mlt[i] ?? 0) + (p.mlt[k][1] ?? 0);
    });
  }
  return { v, mlt, de: ms(partes[0].desde), ate: ms(partes[0].desde) + (n - 1) * DIA };
}
/** A média de cada dia com os seis anteriores; sem os sete, fica vazio. */
const movel = (v) => v.map((_, i) => { let s = 0; for (let k = i - 6; k <= i; k++) { if (v[k] == null) return null; s += v[k]; } return s / 7; });
/** ano hidrológico -> { v, mlt }, com um lugar para cada dia desde 1º de outubro. */
function porAnos({ v, mlt, de }) {
  const anos = new Map();
  v.forEach((x, i) => {
    if (x == null) return;
    const t = de + i * DIA, a = anoDe(t), p = lugarDe(t);
    if (!anos.has(a)) anos.set(a, { v: Array(366).fill(null), mlt: Array(366).fill(null) });
    anos.get(a).v[p] = x; anos.get(a).mlt[p] = mlt[i];
  });
  return anos;
}
/** A média, o % da MLT e o maior dia de um ano, nos lugares dados. */
function medir(q, lugares) {
  let v = 0, m = 0, n = 0, maior = null;
  for (const p of lugares) if (q?.v[p] != null) { v += q.v[p]; m += q.mlt[p]; n++; if (maior == null || q.v[p] > q.v[maior]) maior = p; }
  return n ? { mwmed: v / n, pct: parte(v, m), n, maior } : null;
}
/** A MLT de cada mês com as usinas de hoje: a do último ano que tem o mês. */
function mltDeHoje(anos) {
  const saida = {};
  for (const q of anos.values()) for (const m of ORDEM) { const v = lugaresDo(m).map((p) => q.mlt[p]).filter((x) => x != null); if (v.length) saida[m] = Math.max(...v); }
  return saida;
}

/** Tudo o que as partes da página usam da escolha feita: a série, os anos, e até que dia comparar uns com os outros. */
async function preparar(ids, meses, suave) {
  const s = await somar(ids), anos = porAnos(s), lugares = blocos(meses).flat().flatMap(lugaresDo);
  const base = [...anos.keys()].filter((a) => lugares.some((p) => anos.get(a).v[p] != null)).at(-1);
  if (base == null) return { s, anos };
  const ate = lugares.findLast((p) => anos.get(base).v[p] != null), iguais = lugares.filter((p) => p <= ate);
  const linhas = [...anos].map(([a, q]) => ({ a, q, igual: medir(q, iguais), inteiro: medir(q, lugares) })).filter((l) => l.igual && (l.a === base || l.igual.n >= 0.9 * medir(anos.get(base), iguais).n)).reverse();
  const ordem = [...linhas].sort((x, y) => y.igual.pct - x.igual.pct);
  for (const l of linhas) l.posicao = ordem.indexOf(l) + 1;
  const seguidos = blocos(meses).length === 1, aberto = ate < lugares.findLast((p) => p !== FEV29 || bissexto(base + 1)); // o ano corrente ainda não terminou os meses escolhidos
  return { s, anos, meses, lugares, base, ate, linhas, ordem, aberto, periodo: seguidos ? [...new Set([diaDe(lugares[0]), diaDe(ate)])].join(' a ') : `${descrever(meses)}${aberto ? `, até ${diaDe(ate)}` : ''}`,
    curvas: suave ? porAnos({ ...s, v: movel(s.v), mlt: movel(s.mlt) }) : anos, suave };
}

// ---------------------------------------------------------------- partes da página

/** O último dia da série, no alto do gráfico, na medida que a pessoa escolheu. Fica no dia, mesmo com a linha em média de sete. */
function maisRecente({ s, anos, suave }, { casas, pct }, ao) {
  const i = s.v.length - 1, v = s.v[i], umAno = anos.get(anoDe(s.ate) - 1)?.v[lugarDe(s.ate)], mw = `${num(v, casas)} MWmed`, daMLT = parte(v, s.mlt[i]);
  return cartao({ nome: `${suave ? 'Só o dia mais recente' : 'Mais recente'}, ${data(s.ate)}`, valor: pct ? num(daMLT) : num(v, casas), unidade: pct ? '% da MLT' : 'MWmed', contra: `${pct ? mw : `${num(daMLT)}% da MLT`}${umAno ? `. Um ano antes: ${num(umAno, casas)}${pct ? ' MWmed' : ''} (${sinal(100 * (v / umAno - 1))}%)` : ''}` }, ao);
}

function placas({ s, base, linhas, ordem, periodo }, { casas, falta }) {
  const placa = (nome, valor, unidade, contra) => h('div', { class: 'placa' }, h('span', { class: 'nome' }, nome), h('span', { class: 'valor' }, valor, ' ', h('small', {}, unidade)), h('span', { class: 'contra' }, contra));
  const i = s.v.length - 1, v = s.v[i], antes = s.v[i - 7], agora = linhas?.find((l) => l.a === base), outro = linhas?.find((l) => l.a === base - 1);
  // A posição se conta da ponta mais perto: a 24ª de 26 é a 3ª menor.
  const deCima = agora?.posicao <= (linhas?.length + 1) / 2, fila = deCima ? ordem : [...(ordem || [])].reverse(), n = fila.indexOf(agora) + 1, ponta = deCima ? 'maior' : 'menor', rival = fila[n === 1 ? 1 : 0];
  return h('div', { class: 'placas' },
    antes ? placa('Mudança em sete dias', sinal(v - antes, casas), 'MWmed', `Eram ${num(antes, casas)} em ${dia(s.ate - 7 * DIA)}: ${sinal(100 * (v / antes - 1))}%${falta ? `. Em ${dia(s.ate)} ainda faltavam usinas no arquivo: ${falta}` : ''}`) : null,
    agora ? placa(`Média de ${periodo}`, num(agora.igual.mwmed, casas), 'MWmed', `${num(agora.igual.pct)}% da MLT em ${nomeAno(base)}.${outro ? ` Em ${nomeAno(base - 1)}: ${num(outro.igual.mwmed, casas)}, ${num(outro.igual.pct)}%` : ''}`) : null,
    agora && linhas.length > 4 ? placa(`Posição de ${nomeAno(base)}, em % da MLT`, `${n}ª`, `${ponta} em ${linhas.length} anos`, `Nos mesmos dias. A ${n === 1 ? 'segunda' : ponta} é a de ${nomeAno(rival.a)}, com ${num(rival.igual.pct)}%`) : null);
}

/** Os anos escolhidos sobre os mesmos dias. Meses que não são seguidos ficam lado a lado, com um vão entre eles. */
function principal({ s, curvas, anos, meses, suave }, { nome, ref, fonte, legenda, visiveis, corDe, atual, pct, casas }) {
  const lugar = [], x = [], quebras = [], inicios = [], vao = Math.max(2, Math.round(meses.length * 0.8));
  let onde = 0;
  for (const b of blocos(meses)) {
    if (x.length) { quebras.push(x.length); onde += vao; }
    for (const m of b) { inicios.push([onde, m]); for (const p of lugaresDo(m)) { lugar.push(p); x.push(onde++); } }
  }
  const valores = (q) => lugar.map((p) => (pct ? parte(q?.v[p], q?.mlt[p]) : q?.v[p] ?? null)), daMLT = mltDeHoje(anos);
  const series = visiveis.map((a) => ({ nome: nomeAno(a), v: valores(curvas.get(a)), cor: corDe(a), largura: a === atual ? 3 : 1.75, frente: a === atual, area: a === atual && !pct, rotulo: true, rotuloAcima: a === atual })).filter((c) => c.v.some((q) => q != null));
  if (!pct) series.push({ nome: 'MLT', v: lugar.map((p) => daMLT[mesDe(p)] ?? null), cor: 'var(--tinta2)', traco: true, largura: 1.5, degrau: true, rotulo: true });
  const passados = [...curvas.keys()].filter((a) => a < atual), todos = pct && passados.length > 4 ? passados.map((a) => valores(curvas.get(a))) : null;
  const ponta = (qual) => x.map((_, i) => { const v = todos.map((t) => t[i]).filter((q) => q != null); return v.length > 4 ? qual(...v) : null; });
  return largo(grafico({
    titulo: `ENA bruta por ano hidrológico: ${nome}`, sub: `${pct ? '% da MLT' : 'MWmed'}, ${suave ? 'média de sete dias' : 'dia a dia'}, ${descrever(meses)}. Cada linha é um ano, de outubro a setembro.`, unidade: pct ? '% da MLT' : 'MWmed', casas: pct ? 0 : casas, ref, fonte, antes: maisRecente({ s, anos, suave }, { casas, pct }, legenda),
    altura: 380, zero: true, x, tipoX: 'lugar', nomeX: 'Dia', formatoX: (_, i) => diaDe(lugar[i]), emenda: true, quebras, semLegenda: true, series, refs: pct ? [{ valor: 100, nome: 'MLT', casas: 0 }] : [],
    faixa: todos ? { nome: `Entre a menor e a maior de ${nomeAno(passados[0])} a ${nomeAno(passados.at(-1))}`, min: ponta(Math.min), max: ponta(Math.max) } : null,
    marcasX: (larg) => {
      const cabem = (larg * 30) / (x.at(-1) + 1) / 50, dias = cabem >= 6 ? [1, 6, 11, 16, 21, 26] : cabem >= 3 ? [1, 11, 21] : cabem >= 2 ? [1, 16] : null; // quantas datas cabem em um mês
      return inicios.flatMap(([o, m]) => (dias ? dias.map((d) => [o + d - 1, `${dois(d)}/${dois(m + 1)}`]) : [[o + TAMANHO[m] / 2, MESES[m]]]));
    },
    extra: (i) => { const q = curvas.get(atual), p = lugar[i]; return q?.v[p] == null || !visiveis.includes(atual) ? [] : [pct ? [num(q.v[p], casas), `MWmed em ${nomeAno(atual)}`] : [`${num(parte(q.v[p], q.mlt[p]))}%`, `da MLT em ${nomeAno(atual)}`]]; },
    nota: pct ? (todos ? `Faixa cinza: entre a menor e a maior de cada dia de ${nomeAno(passados[0])} a ${nomeAno(passados.at(-1))}.` : null) : 'MLT de cada mês, com as usinas de hoje.',
  }));
}

/** Os últimos dias de cada submercado, com a escolha por cima quando ela é outra coisa. */
function ultimosDias(r, { s }, { nome, nivel, umSub, pct, casas }) {
  const { datas } = r.dias, daEscolha = { nome, mwmed: datas.map((d) => s.v[(ms(d) - s.de) / DIA] ?? null), mlt: datas.map((d) => s.mlt[(ms(d) - s.de) / DIA] ?? null), casas };
  const linhas = [...(umSub ? [] : [daEscolha]), ...TODOS.map((q) => ({ nome: CURTOS[q], ...r.dias[q], casas: 0 }))], falta = Object.entries(r.incompleto).map(([q, f]) => `${num(f, 1)}% da MLT em ${CURTOS[q]}`);
  const valor = (l, i) => (pct ? parte(l.mwmed[i], l.mlt[i]) : l.mwmed[i]);
  const quadro = tabela({
    linhas, semOrdem: true, nome: `ENA bruta de ${datas[0]} a ${datas.at(-1)}`, ref: nivel === 'submercado' ? 'ena.subsistema' : ['ena.subsistema', 'ena.usina'], escolhida: (l) => l.nome === nome,
    nota: `Em ${pct ? '% da MLT' : 'MWmed'}. O ONS ainda revê os últimos dias.${falta.length ? ` Em ${dia(datas.at(-1))} o arquivo dele ainda não tinha todas as usinas: faltava ${falta.join(' e ')}.` : ''} Fonte: ONS, ENA diária.`,
    colunas: [{ id: 'nome', nome: 'Submercado', tipo: 'texto' }, ...datas.map((d, i) => ({ id: d, nome: dia(d), tipo: 'numero', casas: pct ? 0 : 1, valor: (l) => valor(l, i), ver: (l) => num(valor(l, i), pct ? 0 : l.casas) }))],
  }), rolagem = quadro.querySelector('.rolagem');
  new ResizeObserver((_, o) => { o.disconnect(); rolagem.scrollLeft = rolagem.scrollWidth; }).observe(rolagem); // em tela estreita, abre no dia mais recente
  return quadro;
}

/** De onde vem a água da escolha: as bacias do submercado ou, com bacia escolhida, as usinas dela. A que ainda não tem o último dia fica em branco nele. */
function origem(todas, nome, aoClicar, escolhidas) {
  const ate = todas.map((l) => l.ate).sort().at(-1), linhas = todas.map((l) => (l.ate === ate ? l : { ...l, mwmed: null, mlt: null, antes: null }));
  const total = linhas.reduce((t, l) => t + (l.mwmed || 0), 0), agora = `Em ${dia(ate)}`, semana = 'Sete dias antes', temporada = 'Desde 01/10';
  const n = (id, titulo_, grupo, valor, extra) => ({ id, nome: titulo_, tipo: 'numero', grupo, valor, ...extra }), casas = total >= 1000 ? 0 : 1;
  return tabela({
    linhas, ordem: { id: 'mwmed', desc: true }, altura: '460px', nome: `ENA por ${nome.toLowerCase()} em ${ate}`, ref: 'ena.usina', aoClicar, escolhida: (l) => escolhidas.includes(l.id), nota: 'Posição: 1ª é a maior em % da MLT desde 2000, nos mesmos dias. Fonte: ONS, ENA diária por reservatório.',
    colunas: [{ id: 'nome', nome, tipo: 'texto', valor: nomeDo }, n('mwmed', 'MWmed', agora, (l) => l.mwmed, { casas }), n('pct', '% da MLT', agora, (l) => parte(l.mwmed, l.mlt)), n('parte', '% do total', agora, (l) => parte(l.mwmed, total), { casas: 1 }),
      n('antes', 'MWmed', semana, (l) => l.antes, { casas }), n('muda', 'Mudança', semana, (l) => (l.antes == null ? null : l.mwmed - l.antes), { casas, sinal: true }),
      n('temporada', '% da MLT', temporada, (l) => l.temporada), n('posicao', 'Posição', temporada, (l) => l.posicao, { ver: (l) => (l.posicao ? `${l.posicao}ª de ${l.anos}` : '–') })],
  });
}

function contraOsAnos({ linhas, base, periodo }, { nome, ref, fonte, corDe }) {
  const l = [...linhas].reverse(), agora = l.find((q) => q.a === base);
  return grafico({
    titulo: `Cada ano nos mesmos dias: ${nome}`, sub: `ENA bruta de ${periodo}, % da MLT`, unidade: '% da MLT', ref, fonte, altura: 260, antes: agora && cartao({ nome: `${nomeAno(base)}, ${periodo}`, valor: num(agora.igual.pct), unidade: '% da MLT', contra: `${num(agora.igual.mwmed)} MWmed na média. ${agora.posicao}ª maior em ${l.length} anos` }), tipoX: 'cat', nomeX: 'Ano hidrológico', x: l.map((q) => q.a), rotulos: l.map((q) => nomeAno(q.a)), empilhar: true,
    series: [{ nome: 'Anos anteriores', v: l.map((q) => (q.a === base ? null : q.igual.pct)), cor: 'var(--neutro)', tipo: 'coluna' }, { nome: nomeAno(base), v: l.map((q) => (q.a === base ? q.igual.pct : null)), cor: corDe(base), tipo: 'coluna' }],
    refs: [{ valor: 100, nome: 'MLT', casas: 0 }], extra: (i) => [[num(l[i].igual.mwmed), 'MWmed'], [`${l[i].posicao}ª`, `maior em ${l.length} anos`]],
    nota: 'Em % da MLT porque os anos antigos têm menos usinas: em MWmed eles saem menores do que foram.',
  });
}

/** Cada ano, mês a mês, com a média até o mesmo dia do ano corrente e, nos anteriores, o período inteiro. */
function anoAAno({ linhas, base, ate, aberto, meses, periodo }, { nome, ref, pct, casas }) {
  const mostra = (m) => (m ? (pct ? m.pct : m.mwmed) : null), c = pct ? 0 : casas, doMes = blocos(meses).flat(), mesAberto = mesDe(ate), igual = `De ${periodo}`;
  return tabela({
    linhas, ordem: { id: 'ano', desc: true }, altura: '460px', nome: `ENA por ano hidrológico: ${nome}`, ref, escolhida: (l) => l.a === base,
    nota: `Meses em ${pct ? '% da MLT' : 'MWmed'}.${aberto ? ` A média de ${MESES[mesAberto]} de ${nomeAno(base)} vai até ${diaDe(ate)}; nos outros anos, o mês é inteiro.` : ''} Fonte: ONS, ENA diária.`,
    colunas: [{ id: 'ano', nome: 'Ano', tipo: 'texto', valor: (l) => l.a, ver: (l) => nomeAno(l.a) }, ...doMes.map((m) => ({ id: `m${m}`, nome: MESES[m], tipo: 'numero', casas: c, grupo: 'Média do mês', valor: (l) => mostra(medir(l.q, lugaresDo(m))) })),
      { id: 'mw', nome: 'MWmed', tipo: 'numero', casas, grupo: igual, valor: (l) => l.igual.mwmed }, { id: 'pct', nome: '% da MLT', tipo: 'numero', grupo: igual, valor: (l) => l.igual.pct }, { id: 'pos', nome: 'Posição', tipo: 'numero', grupo: igual, valor: (l) => l.posicao, ver: (l) => `${l.posicao}ª` },
      { id: 'maior', nome: 'Maior dia', tipo: 'numero', casas, grupo: igual, valor: (l) => l.q.v[l.igual.maior], ver: (l) => `${num(l.q.v[l.igual.maior], casas)} em ${diaDe(l.igual.maior)}` },
      ...(aberto ? [{ id: 'fmw', nome: 'MWmed', tipo: 'numero', casas, grupo: 'Período inteiro', valor: (l) => (l.a === base ? null : l.inteiro.mwmed) }, { id: 'fpct', nome: '% da MLT', tipo: 'numero', grupo: 'Período inteiro', valor: (l) => (l.a === base ? null : l.inteiro.pct) }] : [])],
  });
}

// ---------------------------------------------------------------- bacias, de um dia para o outro

// A ENA fica em cinza, mais escuro onde há mais energia: azul e vermelho só dizem que subiu ou caiu, mais fortes a partir de 250 e de 1.000 MWmed.
const QUANTO = [500, 1000, 2500, 5000, 10000], MUDOU = [50, 250, 1000], degrau = (limites, v) => limites.filter((q) => v >= q).length;
const tomDaENA = (v) => { const k = degrau(QUANTO, v); return { cor: `var(--nivel${k})`, tinta: k === 5 ? 'var(--tinta-inv)' : 'var(--tinta)' }; };
const tomDaMudanca = (v) => { const k = degrau(MUDOU, Math.abs(v)); return k ? { cor: `var(--div-${v < 0 ? 'neg' : 'pos'}${k})`, tinta: k === 3 ? 'var(--tinta-inv)' : 'var(--tinta)' } : { cor: 'var(--div-0)' }; };
const comHora = (t) => `${dia(t)} às ${hora(t).replace(':', 'h')}`;

/** As dez bacias em que o último valor mais difere do anterior a ele. A tabela e o CSV levam todas. `dica(b, j)`: o que dizer de cada coluna; a partir de n, da mudança. */
function dezMaiores({ nome, sub, nota, antes, bacias, colunas, completas, valores, mudanca, dica }) {
  const n = colunas.length, todas = bacias.map((b) => { const [era, e] = b.v.slice(-2), tem = era != null && e != null; return { ...b, muda: tem ? e - era : null, pct: tem ? parte(e - era, era) : null }; }).sort((a, b) => Math.abs(b.muda ?? 0) - Math.abs(a.muda ?? 0));
  const dez = todas.filter((b) => Math.abs(b.muda ?? 0) >= 0.5).slice(0, 10);
  if (!dez.length) return h('div', { class: 'quadro' }, h('div', { class: 'cab' }, h('h2', {}, nome), h('p', { class: 'fino' }, sub)), antes, h('p', { class: 'fino' }, todas.some((b) => b.muda != null) ? 'Nenhuma bacia mudou.' : 'O arquivo não tem os dois valores para comparar.'));
  return matriz({
    titulo: nome, sub, antes, ref: 'ena.bacia', fonte: 'ONS, ENA diária por bacia', nomeLinhas: 'Bacia', alt: 26, folga: 2, recolhe: n - 2, classes: [{ nome: 'Subiu', cor: 'var(--div-pos2)' }, { nome: 'Caiu', cor: 'var(--div-neg2)' }],
    nota: [nota, todas.length > dez.length ? `As outras ${todas.length - dez.length} bacias estão na tabela e no CSV.` : null].filter(Boolean).join(' ') || null,
    linhas: dez.map((b) => b.nome), colunas: [...colunas, 'MWmed', '%'], curtas: [...colunas, 'MWmed', '%'], grupos: [{ nome: valores, n }, { nome: mudanca, n: 2 }], tituloCelula: (i, j) => [dez[i].nome, completas[j]].filter(Boolean).join(', '),
    celula: (i, j) => {
      const b = dez[i], comum = { dica: dica(b, j) };
      if (j < n) return b.v[j] == null ? null : { ...comum, ...tomDaENA(b.v[j]), valor: b.v[j], texto: num(b.v[j]) };
      return j === n ? { ...comum, ...tomDaMudanca(b.muda), valor: b.muda, texto: sinal(b.muda) } : { ...comum, cor: 'none', valor: b.pct, texto: sinal(b.pct, 1) };
    },
    pegar: () => [[['Bacia', 'texto'], ...completas.map((c) => [`${c} (MWmed)`, 'numero']), [`${mudanca} (MWmed)`, 'numero'], [`${mudanca} (%)`, 'numero', 1]], todas.map((b) => [b.nome, ...b.v, b.muda, b.pct])],
  });
}

/** Quanto cada bacia mudou no último dia e quanto o ONS corrigiu do dia de antes, de um arquivo para o outro. */
function deUmDiaParaOOutro(r) {
  const [vespera, fim] = r.datas.slice(-2), n = r.datas.length, c = r.correcao, semUsina = r.bacias.filter((b) => b.falta).sort((a, b) => a.falta - b.falta);
  const incrementos = dezMaiores({
    nome: `Top 10 incrementos de ENA em ${dia(fim)}`, sub: `MWmed. As bacias que mais mudaram desde ${dia(vespera)}, da maior mudança para a menor.`, valores: 'ENA bruta', mudanca: 'Incremento', bacias: r.bacias, colunas: r.datas.map(dia), completas: r.datas.map(data),
    nota: semUsina.length ? `Em ${dia(fim)} ainda faltavam usinas no arquivo: ${new Intl.ListFormat('pt-BR').format(semUsina.map((b) => (b.falta < 99.9 ? `${num(b.falta, 1)}% da MLT de ${b.nome}` : `toda a bacia ${b.nome}`)))}.` : null,
    dica: (b, j) => (j < n ? [[`${num(b.v[j])} MWmed`, 'de ENA bruta']] : [[`${sinal(b.muda)} MWmed`, `de ${dia(vespera)} para ${dia(fim)}`], [`${sinal(b.pct, 1)}%`, `da ENA de ${dia(vespera)}`], ...(b.falta ? [[`${num(b.falta, 1)}%`, 'da MLT ainda sem dado']] : [])]),
  });
  let k = c ? c.dias.length - 1 : 0, correcoes = aviso('neutro', 'A correção compara duas versões do arquivo do ONS, e a central só leu uma até agora. O quadro aparece na próxima publicação dele.');
  const quais = c?.dias.length > 1 ? h('div', { class: 'so-na-pagina' }, segmentos({ rotulo: 'Dia corrigido', valor: k, opcoes: c.dias.map((d, i) => [i, dia(d)]), aoMudar: (v) => { k = v; corrigir(); } })) : null;
  const corrigir = () => {
    const foco = document.activeElement, d = c.dias[k], [era, e] = [c.gravado, r.gravado].map(comHora), novo = dezMaiores({
      nome: `Top 10 correções da ENA de ${dia(d)}`, sub: `MWmed. O arquivo anterior do ONS é de ${era}; o atual, de ${e}.`, antes: quais && h('div', { class: 'topo-do-grafico seletor-a-direita' }, quais), valores: `ENA de ${dia(d)}`, mudanca: 'Correção', colunas: ['Anterior', 'Atual'], completas: [`${data(d)}, arquivo de ${era}`, `${data(d)}, arquivo de ${e}`],
      bacias: r.bacias.filter((b) => b.antes).map((b) => ({ nome: b.nome, v: [b.antes[k], b.depois[k]] })),
      dica: (b, j) => (j < 2 ? [[`${num(b.v[j])} MWmed`, 'de ENA bruta']] : [[`${sinal(b.muda)} MWmed`, `em ${dia(d)}, de um arquivo para o outro`], [`${sinal(b.pct, 1)}%`, 'do que estava publicado']]),
    });
    correcoes.replaceWith(novo); correcoes = novo;
    if (quais?.contains(foco)) foco.focus({ preventScroll: true }); // o seletor muda de quadro junto com a escolha
  };
  if (c) corrigir();
  return secao('Bacias, de um dia para o outro', 'O SIN inteiro, qualquer que seja o filtro do alto da página.', fatos(r.fatos), h('div', { class: 'grade alinhada', style: { '--partes': 5 } }, incrementos, correcoes));
}

// ---------------------------------------------------------------- página

export default async function ena(params) {
  const [r, doDia] = await Promise.all([dados('ena'), opcional('ena-bacias')]), locais = new Map(r.locais.map((l) => [l.id, l])), fim = ms(r.dias.datas.at(-1)), atual = anoDe(fim), recentes = CORES.map((_, i) => atual - i);
  const doNivel = (n) => r.locais.filter((l) => l.nivel === n), doEndereco = (t, nivel) => (t || '').split(',').map((x) => `${nivel}-${x}`).filter((id) => locais.has(id));
  // De outubro até o mês de hoje, com três meses no mínimo.
  const padrao = ORDEM.slice(0, Math.max(3, ORDEM.indexOf(new Date(fim).getUTCMonth()) + 1)), dosParams = (params.mes || '').split(',').map((m) => m - 1).filter((m) => ORDEM.includes(m));
  const anosDosParams = (params.ano || '').split(',').map((a) => recentes.find((q) => nomeAno(q) === a)).filter((a) => a != null);
  const subsDosParams = TODOS.filter((q) => (params.sub || '').toUpperCase().split(',').includes(q));
  let subs = !subsDosParams.length ? ['SE'] : subsDosParams[0] === 'SIN' || subsDosParams.length === SUBS.length ? ['SIN'] : subsDosParams, bacias = doEndereco(params.bacia, 'bacia'), usinas = doEndereco(params.usina, 'usina'), meses = dosParams.length ? dosParams : padrao;
  let anos = anosDosParams.length ? anosDosParams : recentes, pct = params.un === 'pct', suave = params.linha === '7d', outro = null;

  const noSIN = () => subs[0] === 'SIN', baciasDe = () => emOrdem(doNivel('bacia').filter((l) => (noSIN() ? !l.parte : subs.includes(l.sub))));
  const usinasDe = () => { const b = bacias.map((id) => locais.get(id)); return emOrdem(doNivel('usina').filter((l) => (noSIN() || subs.includes(l.sub)) && (!b.length || b.some((q) => l.bacia === (q.toda || q.id) && (!q.parte || l.sub === q.sub))))); };
  const arrumar = () => { const b = new Set(baciasDe().map((l) => l.id)); bacias = bacias.filter((id) => b.has(id)); const u = new Set(usinasDe().map((l) => l.id)); usinas = usinas.filter((id) => u.has(id)); };
  arrumar();
  const antigos = Array.from({ length: atual - recentes.length - 1999 }, (_, i) => atual - recentes.length - i);
  outro = antigos.find((a) => nomeAno(a) === params.outro) ?? null;
  const guardar = () => gravar({ sub: String(subs) === 'SE' ? '' : subs.join().toLowerCase(), bacia: bacias.map((id) => id.slice(6)).join(), usina: usinas.map((id) => id.slice(6)).join(), mes: String(meses) === String(padrao) ? '' : meses.map((m) => m + 1).join(),
    ano: anos.length === recentes.length ? '' : anos.map(nomeAno).join(), outro: outro == null ? '' : nomeAno(outro), un: pct ? 'pct' : '', linha: suave ? '7d' : '' });

  const alvo = h('div'), ondeFica = h('div', { class: 'filtros' }), corDe = (a) => CORES[atual - a] || OUTRO;
  const chaveDoOutro = h('i', { class: 'chave', style: { '--cor': OUTRO }, hidden: outro == null });
  const legenda = h('div', { class: 'legenda-anos' }, alternar({ rotulo: 'Ano hidrológico', classe: 'liga-series', opcoes: recentes.map((a) => [a, nomeAno(a), corDe(a)]), valor: anos, aoMudar: (v) => { anos = v; mudou(); } }),
    h('label', {}, chaveDoOutro, 'Mais um ano', h('select', { onchange: (e) => { outro = e.target.value ? +e.target.value : null; chaveDoOutro.hidden = outro == null; mudou(); } },
      h('option', { value: '' }, 'nenhum'), antigos.map((a) => h('option', { value: a, selected: a === outro }, nomeAno(a))))));
  // A legenda vai de um gráfico para o seguinte. O foco do teclado volta para o botão que a pessoa usou.
  const desenhar = () => { const foco = document.activeElement; return montarPartes().then(() => { if (legenda.contains(foco)) foco.focus({ preventScroll: true }); }); };
  let vez = 0;
  const noSistema = secao('No sistema inteiro', null, fatos(r.fatos)), bacias24h = doDia ? deUmDiaParaOOutro(doDia) : null; // os dois não dependem da escolha
  const montarPartes = () => trocar(alvo, async () => {
    const minha = ++vez;
    const ids = usinas.length ? usinas : bacias.length ? bacias : subs.map((q) => q.toLowerCase()), quais = ids.map((id) => locais.get(id)), { nivel } = quais[0];
    const p = await preparar(ids, meses, suave), nome = ids.length > 3 ? `${ids.length} ${nivel}s` : quais.map(nomeDo).join(' + ');
    if (minha !== vez) return null; // o leitor já pediu outra coisa, e a legenda está no gráfico dela
    if (p.base == null) return [aviso('neutro', `O ONS não publica ENA de ${nome} em ${descrever(meses)}.`), noSistema, bacias24h];
    const casas = Math.max(...p.s.v.filter((v) => v != null)) >= 1000 ? 0 : 1, ref = nivel === 'submercado' ? 'ena.subsistema' : 'ena.usina', fonte = `ONS, ENA diária por ${nivel === 'submercado' ? 'subsistema' : 'reservatório'}`;
    const falta = nivel === 'submercado' ? subs.filter((q) => r.incompleto[q]).map((q) => `${num(r.incompleto[q], 1)}% da MLT em ${CURTOS[q]}`).join(' e ') : '';
    const op = { nome, nivel, falta, umSub: nivel === 'submercado' && ids.length === 1, ref, fonte, legenda, pct, casas, atual, corDe, visiveis: [...anos, ...(outro == null ? [] : [outro])] };
    const deUsinas = bacias.length || usinas.length, mostradas = bacias.length ? usinasDe() : usinas.length ? quais : baciasDe();
    const escolher = (l) => { if (l.nivel === 'bacia') { bacias = [l.id]; usinas = []; } else usinas = [l.id]; listar(); mudou(); ondeFica.scrollIntoView({ block: 'start', behavior: 'smooth' }); };
    return [h('div', { class: 'grade' }, principal(p, op)), placas(p, op), noSistema,
      secao('Últimos dias', null, ultimosDias(r, p, op)), bacias24h,
      secao('De onde vem', `${bacias.length ? `As usinas de ${bacias.map((id) => nomeDo(locais.get(id))).join(' + ')}` : usinas.length ? 'As usinas escolhidas' : `As bacias ${subs.length === 1 ? de(subs[0]) : `de ${nome}`}`} e quanto cada uma mudou em sete dias. Clique para ver os anos de uma delas.`, origem(mostradas, deUsinas ? 'Usina' : 'Bacia', escolher, usinas)),
      secao('Contra os outros anos', null, p.linhas.length > 1 ? h('div', { class: 'grade' }, largo(contraOsAnos(p, op))) : null, h('div', { style: { 'margin-top': '36px' } }, anoAAno(p, op)))];
  });
  const mudou = () => { guardar(); desenhar(); };

  // Os filtros do que muda junto: o submercado diz quais bacias, e a bacia, quais usinas.
  const alvoBacias = h('div'), alvoUsinas = h('div');
  const listarUsinas = () => alvoUsinas.replaceChildren(escolhas({ rotulo: 'Usina', todos: 'Todas', opcoes: usinasDe().map((l) => [l.id, nomeDo(l)]), valor: usinas, aoMudar: (v) => { usinas = v; mudou(); } }));
  function listar() {
    alvoBacias.replaceChildren(escolhas({ rotulo: 'Bacia', todos: 'Todas', opcoes: baciasDe().map((l) => [l.id, nomeDo(l)]), valor: bacias, aoMudar: (v) => { bacias = v; arrumar(); listarUsinas(); mudou(); } }));
    listarUsinas();
  }
  listar();
  ondeFica.append(
    h('div', { class: 'campo' }, h('span', {}, 'Submercado'), alternar({ rotulo: 'Submercado', todos: 'SIN', opcoes: TODOS.map((q) => [q, CURTOS[q]]), valor: subs, aoMudar: (v) => { subs = v; bacias = []; usinas = []; listar(); mudou(); } })), alvoBacias, alvoUsinas,
    segmentos({ rotulo: 'Medida', valor: pct, opcoes: [[false, 'MWmed'], [true, '% da MLT']], aoMudar: (v) => { pct = v; mudou(); } }),
    segmentos({ rotulo: 'Linha', valor: suave, opcoes: [[false, 'Dia a dia'], [true, 'Média de 7 dias']], aoMudar: (v) => { suave = v; mudou(); } }));
  const botoesDeMes = h('div', { class: 'campo' });
  const montarMeses = () => {
    const todos = meses.length === 12, atalho = h('button', { type: 'button', class: 'liga', onclick: () => { meses = todos ? padrao : [...ORDEM]; montarMeses(); mudou(); } }, todos ? `Só ${descrever(padrao)}` : 'Ano inteiro');
    botoesDeMes.replaceChildren(h('span', {}, 'Mês'), h('div', { class: 'com-atalho' }, alternar({ rotulo: 'Mês', opcoes: ORDEM.map((m) => [m, MESES[m]]), valor: meses, aoMudar: (v) => { meses = v; mudou(); } }), todos && padrao.length === 12 ? null : atalho));
  };
  montarMeses();
  ondeFica.append(botoesDeMes);
  await desenhar();
  return [
    cabeca('ENA', 'Energia natural afluente bruta, por submercado, bacia e usina: cada ano hidrológico sobre os mesmos dias.', ['ena.subsistema', 'ena.usina']),
    ondeFica, alvo,
    secao('Como ler', null, notas([
      'ENA bruta é a energia que a água que chega a cada usina pode gerar: a vazão natural vezes a produtividade com o reservatório a 65% do volume útil. A mesma água conta em cada usina por onde passa. Por isso o tronco do Paraná, com Itaipu, soma mais do que qualquer bacia acima dele.',
      'No filtro de submercado, um clique troca, e Ctrl com clique soma mais um. Nos meses e nos anos, cada botão liga e desliga, e dois cliques deixam só ele. O endereço da página guarda a escolha.',
      'O ano hidrológico vai de outubro a setembro: 26-27 começa em 01/10/2026. Em fevereiro, 29/02 só aparece nos anos bissextos.',
      'O submercado vem do arquivo por subsistema; bacia e usina, do arquivo por reservatório, que costuma chegar um dia depois. A bacia é a soma das usinas dela. Quatro bacias ficam em dois submercados: com um deles escolhido, entra só a parte dele.',
      'No SE/CO, as usinas somam um pouco menos do que o submercado, porque o ONS não abre por usina uma parte pequena da bacia do Teles Pires. Nos outros três a soma é exata.',
      'O % da MLT de um período é a soma da ENA dividida pela soma da MLT. A MLT muda de patamar no dia 1º de cada mês, e o percentual muda junto, mesmo com a água estável.',
      'Para comparar com anos antigos, use % da MLT: o arquivo tinha 76 usinas em 2000 e tem 154 em 2026.',
      'Nos quadros das bacias, incremento é a ENA do último dia menos a da véspera, e correção é o que o ONS mudou em um mesmo dia de um arquivo para o outro. Os dois vêm do arquivo por bacia, que chega junto com o de submercado e traz o Paraná inteiro, sem separar o Alto do Baixo, e inteiras também as bacias de dois submercados. O ONS grava cada arquivo por cima do anterior, e a central anota o que cada um dizia desde 01/01/2027.',
      'O ONS revê os últimos dias. Entre os arquivos de 27 e de 28/12/2026, a ENA do SE/CO em 24/12 baixou 2,1%.',
    ])),
    veja(['hidrologia', 'ENA por mês, REE e reservatórios'], ['radar', 'Bacias fora do comum'], ['clima-ena', 'Clima e ENA'], ['similares', 'Anos de similaridade'], ['chuva', 'Chuva em 15 dias']),
  ];
}

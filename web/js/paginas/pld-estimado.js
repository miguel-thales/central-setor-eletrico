// PLD estimado: o preço dos próximos dias, por hora e na média do dia, tirado da carga líquida e do custo marginal do DESSEM, com a faixa, a chance de sair do piso e o quanto a conta costuma errar.
import { h, dados, num, sinal, ms, data, dia, iso, NOMES, CURTOS, SUBS, doDeck, segmentos, cabeca, secao, tabela, trocar, gravar, aviso, estatico } from '../nucleo.js';
import { grafico, dispersao } from '../graficos.js';
import { calor, sequencial } from '../calor.js';
import { acervo, antecedencia, comTitulo, largo, veja } from '../partes.js';
import { fatos, notas, opcional } from '../clima/comum.js';

const HORA = 36e5, DIA = 864e5, SEMANA = ['dom', 'seg', 'ter', 'qua', 'qui', 'sex', 'sáb'], HORAS = Array.from({ length: 24 }, (_, i) => i);
const refDe = (r) => ['pld.horario', doDeck(r?.deck), 'programa.diario', 'carga.programada', 'vento.gefs', 'vento.ecmwf', 'temperatura.gefs', 'temperatura.ecmwf'], fonteDe = (r) => `cálculo da central com PLD da CCEE, ${r.deck ? 'deck e CMO do DESSEM (CCEE), ' : ''}programa do ONS e carga líquida prevista`;
const diaDa = (d) => `${SEMANA[new Date(typeof d === 'string' ? ms(d) : d).getUTCDay()]}, ${dia(d)}`, reais = (v, casas = 0) => `R$ ${num(v, casas)}`, faixaDaHora = (k) => `das ${k}h às ${k + 1}h`;
const FAIXAS = ['menos de 5%', '5% a 25%', '25% a 50%', '50% a 75%', '75% a 95%', 'mais de 95%'];

/** A média de cada dia nos quatro submercados: a última semana, como saiu, e os dias à frente, como a central estima. `emPe`: um dia por linha, para tela estreita. */
const PASSADOS = 7;
function mapaDosDias(r, oque, emPe) {
  const n = Math.min(PASSADOS, r.real.dias.length), desde = r.real.dias.length - n, campo = oque === 'mediana' ? 'media' : 'esperado';
  const dias = [...r.real.dias.slice(-n).map((d, k) => ({ dia: d, piso: r.real.pisos[desde + k], real: desde + k })), ...r.dias.map((d, i) => ({ dia: d.dia, piso: d.piso, i }))];
  const valor = (d, s, c = campo) => (d.i == null ? r.real.medias[s][d.real] : r.submercados[s].tabela[d.i][c]);
  const celula = (d, s) => {
    const v = valor(d, s), l = r.submercados[s].tabela[d.i], horas = r.real.submercados[s][d.real], piso = [reais(d.piso, 2), 'piso do dia'];
    return { valor: v, texto: num(v), titulo: `${CURTOS[s]}, ${diaDa(d.dia)}`, dica: d.i == null ? [[reais(v, 2), 'PLD médio publicado, por MWh'], [`${num(Math.min(...horas))} a ${num(Math.max(...horas))}`, 'da hora mais barata à mais cara'], piso]
      : [[reais(l.esperado, 1), 'valor esperado, por MWh'], [reais(l.media, 1), 'mediana, por MWh'], [`${num(l.p10)} a ${num(l.p90)}`, 'oito em cada dez casos'], piso, [`${num(l.chance)}%`, `maior chance de sair do piso, às ${l.hora_chance}h`], [`${num(l.liquida / 1000, 1)} GW`, 'carga líquida média do SIN']] };
  };
  const tudo = dias.flatMap((d) => SUBS.flatMap((s) => [valor(d, s, 'media'), valor(d, s, 'esperado')])), base = Math.floor(Math.min(...tudo) / 10) * 10;
  const escala = sequencial(base, Math.max(Math.ceil(Math.max(...tudo) / 10) * 10, base + 50)); // a mesma para mediana e valor esperado
  const iguais = dias.every((d) => SUBS.every((s) => Math.abs(valor(d, s) - valor(d, 'SE')) < .05)), v = dias.findIndex((d, k) => k && d.piso !== dias[k - 1].piso);
  return largo(calor({
    titulo: 'PLD médio de cada dia', sub: `Média das 24 horas, em R$/MWh. Publicado pela CCEE até ${data(r.ultimo)}${r.deck?.pld ? ', o último dia pelo resultado do DESSEM' : ''}; daí em diante, ${oque === 'mediana' ? 'pela mediana' : 'pelo valor esperado'} que a central estima para cada hora.`, ref: refDe(r), fonte: fonteDe(r), unidade: 'R$/MWh',
    nota: [iguais && 'Os quatro submercados estão com o mesmo preço nesses dias.', v > 0 && `Em ${dia(dias[v].dia)} o piso ${(dias[v].piso < dias[v - 1].piso ? ['cai', 'caiu'] : ['sobe', 'subiu'])[+(dias[v].i == null)]} de ${reais(dias[v - 1].piso, 2)} para ${reais(dias[v].piso, 2)}.`].filter(Boolean).join(' ') || null,
    escala, pontas: [reais(escala.min), `${reais(escala.max)} ou mais`],
    ...(emPe ? { nomeLinhas: 'Dia', linhas: dias.map((d) => ({ nome: diaDa(d.dia), secao: d.i == null ? 'Publicado pela CCEE' : 'Estimativa da central' })), colunas: SUBS.map((s) => ({ nome: CURTOS[s], completo: NOMES[s] })), celula: (i, j) => celula(dias[i], SUBS[j]) }
      : { nomeLinhas: 'Submercado', linhas: SUBS.map((s) => ({ nome: CURTOS[s] })), faixas: [{ nome: 'Publicado pela CCEE', n }, { nome: 'Estimativa da central', n: r.dias.length }], divisa: n, celula: (i, j) => celula(dias[j], SUBS[i]),
        colunas: dias.map((d) => { const semana = new Date(ms(d.dia)).getUTCDay(); return { nome: [SEMANA[semana], h('br'), dia(d.dia)], completo: diaDa(d.dia), leve: semana % 6 === 0 }; }) }),
  }));
}

/** Os últimos dias com preço e os `quantos` próximos, hora a hora. Dia que falte abre um buraco na linha. */
function horaAHora(r, s, quantos) {
  const q = r.submercados[s], real = new Map(r.real.dias.slice(-4).map((d) => [d, r.real.dias.indexOf(d)])), depois = new Map(r.dias.slice(0, quantos).map((d, i) => [d.dia, i]));
  const todos = [...real.keys(), ...depois.keys()], dias = Array.from({ length: Math.round((ms(todos.at(-1)) - ms(todos[0])) / DIA) + 1 }, (_, i) => iso(ms(todos[0]) + i * DIA));
  const linha = (tem, de) => dias.flatMap((d) => (tem.has(d) ? de(tem.get(d)) : Array(24).fill(null))), est = (c) => linha(depois, (i) => q[c][i]), fim = r.dias.slice(0, quantos).findLast((d) => d.do_deck), piso = linha(depois, (i) => Array(24).fill(r.dias[i].piso));
  const p10 = est('p10'), p50 = est('p50'), p90 = est('p90'), esperado = est('esperado'), chance = est('chance'), liquida = linha(depois, (i) => r.liquida[i]), virada = r.dias.findIndex((d, i) => i && i < quantos && d.piso !== r.dias[i - 1].piso);
  return largo(grafico({
    titulo: `PLD hora a hora, ${NOMES[s]}`, sub: `R$/MWh. Publicado pela CCEE até ${data(r.ultimo)}${r.deck?.pld ? ', o último dia pelo resultado do DESSEM' : ''}; daí em diante, estimativa da central.`, ref: refDe(r), fonte: fonteDe(r), unidade: 'R$/MWh', casas: 0, altura: 320, x: dias.flatMap((d) => HORAS.map((k) => ms(d) + k * HORA)), formatoX: (t) => `${diaDa(t)}, ${faixaDaHora(new Date(t).getUTCHours())}`,
    faixa: { nome: 'Oito em cada dez casos', min: p10, max: p90, cor: 'var(--destaque)' },
    series: [{ nome: 'Piso', v: piso, cor: 'var(--fundo-linha)', largura: 7 }, { nome: 'PLD publicado', v: linha(real, (i) => r.real.submercados[s][i]), cor: 'var(--tinta)' }, { nome: 'Estimativa, mediana', v: p50, cor: 'var(--destaque)', largura: 2.5 }, { nome: 'Estimativa, valor esperado', v: esperado, cor: 'var(--destaque)', traco: true, largura: 1.5 }],
    marcas: [{ x: ms(r.dias[0].dia), nome: 'estimativa', lado: 'dir' }, ...(virada > 0 ? [{ x: ms(r.dias[virada].dia), nome: `piso de ${reais(r.dias[virada].piso, 2)}`, lado: 'dir' }] : []), ...(fim ? [{ x: ms(fim.dia) + DIA, nome: 'fim do deck', lado: 'dir' }] : [])],
    extra: (i) => (p50[i] == null ? [] : [[`${num(p10[i])} a ${num(p90[i])}`, 'oito em cada dez casos'], [`${num(chance[i])}%`, 'chance de sair do piso'], [`${num(liquida[i] / 1000, 1)} GW`, 'carga líquida do SIN']]),
  }));
}

/** Longe, o que a conta dá como quase certo no piso saiu dele mais do que ela prometia: o preço pode mudar de patamar no caminho. */
function cauda(r, s) {
  const v = r.erro.antecedencias.flatMap((k, a) => (k >= 9 ? [r.erro.chances[s][a][0][2]] : []));
  return `De nove dias em diante, chance baixa não é chance nula: nos testes, as horas com menos de 5% saíram do piso em ${num(Math.min(...v))}% a ${num(Math.max(...v))}% das vezes.`;
}

/** Um quadradinho por hora de cada dia estimado: a chance de sair do piso, a mediana ou o valor esperado do preço. */
function mapa(r, s, oque) {
  const q = r.submercados[s], chance = oque === 'chance', campo = chance ? 'chance' : oque === 'mediana' ? 'p50' : 'esperado', alto = Math.max(...q[campo].flat()), piso = Math.min(...r.dias.map((d) => d.piso));
  const base = (d) => (d.do_ons ? `Com a carga líquida do programa do ONS${d.do_deck ? ' e o CMO do DESSEM' : ''}` : d.do_deck ? 'Com o CMO do DESSEM' : 'Com a carga líquida que a central estima'), varias = new Set(r.dias.map(base)).size > 1;
  return largo(calor({
    titulo: chance ? `Chance de cada hora sair do piso, ${NOMES[s]}` : `PLD estimado em cada hora, ${NOMES[s]}`, sub: chance ? '% de chance de o PLD passar do piso' : `${oque === 'mediana' ? 'Mediana' : 'Valor esperado: a média de tudo o que pode acontecer na hora'}, em R$/MWh`, pontas: chance ? ['0%', '100%'] : null, nota: chance && r.dias.length >= 9 ? cauda(r, s) : null, ref: refDe(r), fonte: fonteDe(r), unidade: chance ? '%' : 'R$/MWh', casas: 0,
    escala: chance ? sequencial(0, 100) : sequencial(Math.floor(piso / 10) * 10, Math.max(Math.ceil(alto / 50) * 50, Math.floor(piso / 10) * 10 + 100)), nomeLinhas: 'Dia', linhas: r.dias.map((d) => ({ nome: diaDa(d.dia), secao: varias ? base(d) : null })), colunas: HORAS.map((k) => ({ nome: `${k}h`, completo: faixaDaHora(k) })),
    celula: (i, j) => { const v = q[campo][i][j]; return { valor: v, texto: num(v), titulo: `${diaDa(r.dias[i].dia)}, ${faixaDaHora(j)}`, dica: [[`${q.chance[i][j]}%`, 'chance de sair do piso'], [reais(q.p50[i][j]), 'mediana, por MWh'], [reais(q.esperado[i][j]), 'valor esperado, por MWh'], [`${num(q.p10[i][j])} a ${num(q.p90[i][j])}`, 'oito em cada dez casos'], [`${num(r.liquida[i][j] / 1000, 1)} GW`, 'carga líquida do SIN']] }; },
  }));
}

const porDia = (r, s) => tabela({
  linhas: r.submercados[s].tabela, semOrdem: true, nome: `PLD estimado por dia ${CURTOS[s]} ${r.dias[0].dia}`, ref: refDe(r), nota: `A faixa da média do dia é a média das faixas das horas: por isso sai mais larga do que uma feita para o dia.${r.submercados[s].tabela[0].sem_deck == null ? '' : ` Sem o deck: o que a conta daria sem o DESSEM. As horas dele pesam um pouco também nos dias que ele não cobre.`} Fonte: ${fonteDe(r)}.`,
  colunas: [{ id: 'dia', nome: `Dia, ${CURTOS[s]}`, tipo: 'texto', ver: (l) => diaDa(l.dia) }, { id: 'media', nome: 'Mediana', tipo: 'numero', grupo: 'PLD médio do dia, R$/MWh', ver: (l) => h('strong', {}, num(l.media)) }, { id: 'esperado', nome: 'Esperado', tipo: 'numero', grupo: 'PLD médio do dia, R$/MWh', ver: (l) => h('strong', {}, num(l.esperado)) },
    { id: 'p90', nome: 'Oito em cada dez casos', tipo: 'numero', grupo: 'PLD médio do dia, R$/MWh', ver: (l) => `${num(l.p10)} a ${num(l.p90)}` }, ...(r.submercados[s].tabela[0].sem_deck == null ? [] : [{ id: 'sem_deck', nome: 'Mediana', tipo: 'numero', grupo: 'Sem o deck' }, { id: 'sem_deck_esperado', nome: 'Esperado', tipo: 'numero', grupo: 'Sem o deck' }]), { id: 'caras', nome: 'Mediana', tipo: 'numero', grupo: '4 horas mais caras' }, { id: 'caras_esperado', nome: 'Esperado', tipo: 'numero', grupo: '4 horas mais caras' }, { id: 'fora', nome: 'Horas fora', tipo: 'numero', casas: 1, grupo: 'Piso' }, { id: 'chance', nome: 'Maior chance', tipo: 'numero', grupo: 'Piso', ver: (l) => `${num(l.chance)}%, ${l.hora_chance}h` },
    { id: 'liquida', nome: 'Média do dia', tipo: 'numero', casas: 1, grupo: 'Carga líquida, GW', valor: (l) => l.liquida / 1000 }, { id: 'pico', nome: 'Pico', tipo: 'numero', casas: 1, grupo: 'Carga líquida, GW', valor: (l) => l.pico / 1000 }],
});

/** Os quatro submercados, hora a hora: para levar à planilha. */
const todas = (r) => tabela({
  linhas: r.dias.flatMap((d, i) => HORAS.map((k) => ({ dia: d.dia, i, k }))), semOrdem: true, max: 24, densa: true, nome: `PLD estimado hora a hora ${r.dias[0].dia}`, ref: refDe(r), nota: `PLD em R$/MWh. De, até: a faixa de oito em cada dez casos. Chance: de a hora sair do piso. Fonte: ${fonteDe(r)}.`,
  colunas: [{ id: 'dia', nome: 'Dia', tipo: 'data' }, { id: 'k', nome: 'Hora', tipo: 'numero' }, { id: 'liquida', nome: 'carga líquida, MW', tipo: 'numero', grupo: 'SIN', valor: (l) => r.liquida[l.i][l.k] },
    ...SUBS.flatMap((s) => [['p50', 'mediana'], ['esperado', 'valor esperado'], ['p10', 'de'], ['p90', 'até'], ['chance', 'chance, %']].map(([c, nome]) => ({ id: s + c, nome, tipo: 'numero', casas: c === 'chance' ? 0 : 1, grupo: CURTOS[s], valor: (l) => r.submercados[s][c][l.i][l.k] })))],
});

// ---------------------------------------------------------------- de onde sai a estimativa

function curva(r, s) {
  const p = r.passado, c = r.submercados[s].curva, corte = iso(ms(p.dias.at(-1)) - 6 * DIA), pontos = (quais) => p.dias.flatMap((d, i) => (quais(d) ? HORAS.map((k) => ({ x: p.liquida[i][k], y: p.submercados[s][i][k], titulo: `${diaDa(d)}, ${faixaDaHora(k)}` })) : []));
  return dispersao({
    titulo: `A curva de agora: PLD contra a carga líquida, ${NOMES[s]}`, sub: `Cada ponto é uma hora dos ${p.dias.length} dias até ${data(p.dias.at(-1))}. As horas recentes pesam mais: um dia com três dias de idade conta metade.${r.dias.some((d) => d.do_deck) ? ' A curva usa também as horas do deck do DESSEM, que não estão desenhadas.' : ''}`, ref: ['pld.horario', doDeck(r.deck), 'programa.diario', 'carga.programada'], fonte: fonteDe(r), altura: 320, nomePonto: 'Hora',
    nomeX: 'Carga líquida do SIN', unidadeX: 'GW', nomeY: 'PLD', unidadeY: 'R$/MWh', grupos: [{ nome: 'Dias mais antigos', cor: 'var(--neutro)', pontos: pontos((d) => d < corte) }, { nome: 'Últimos sete dias', cor: 'var(--destaque)', pontos: pontos((d) => d >= corte) }], curvas: [{ nome: 'Mediana, para o dia seguinte', x: c.gw, y: c.p50 }, { nome: 'Valor esperado', x: c.gw, y: c.esperado, traco: true }],
  });
}

/** O pico da carga líquida de cada dia contra o ponto em que o preço costuma sair do piso. */
function ponto(r, s) {
  const f = r.conferencia, lim = f.submercados[s].limiar, pico = f.dias.map((d) => Math.max(...r.passado.liquida[r.passado.dias.indexOf(d)])), frente = r.dias.map((d, i) => Math.max(...r.liquida[i]) / 1000), n = f.dias.length, vazio = Array(n - 1).fill(null);
  return grafico({
    titulo: `Onde o preço sai do piso, ${NOMES[s]}`, sub: 'GW no SIN. Quando o pico do dia passa da linha tracejada, a hora mais pesada tem mais chance de sair do piso do que de ficar nele.', ref: refDe(r), fonte: fonteDe(r), unidade: 'GW', casas: 1, altura: 320, x: [...f.dias, ...r.dias.map((d) => d.dia)].map(ms), formatoX: diaDa,
    series: [{ nome: 'Pico da carga líquida', v: [...pico, ...frente.map(() => null)], cor: 'var(--tinta)', largura: 2.5 }, { nome: 'Pico estimado', v: [...vazio, pico.at(-1), ...frente], cor: 'var(--destaque)', largura: 2.5 }, { nome: 'Ponto em que sai do piso', v: [...lim, ...frente.map(() => lim.at(-1))], cor: 'var(--tinta2)', traco: true }],
    marcas: [{ x: ms(r.dias[0].dia) - DIA / 2, nome: 'estimativa', lado: 'dir' }],
    nota: lim.some((v) => v == null) ? 'Onde a tracejada falta, nem as horas mais pesadas saíam do piso na maioria das vezes.' : 'Daqui para a frente, a tracejada repete o último valor: a central não prevê para onde esse ponto vai.',
  });
}

// ---------------------------------------------------------------- quanto confiar

function acerto(r, s) {
  const e = r.erro, v = e.submercados[s], col = (id, nome, grupo, extra) => ({ id: grupo + id, nome, grupo, tipo: 'numero', valor: (l) => v[id][l.i], ...extra });
  return tabela({
    linhas: e.antecedencias.map((k, i) => ({ k, i })), semOrdem: true, nome: `Erro do PLD estimado ${CURTOS[s]}`, ref: 'pld.horario', nota: `Em R$/MWh; o erro é o da mediana. Estimativas refeitas de ${data(e.de)} a ${data(e.ate)}, cada uma só com o que se sabia no dia: ${e.casos[0]} dias com um dia de antecedência e uns ${num(Math.min(...e.casos.slice(1)))} em cada uma das outras. O PLD médio deles foi de ${reais(v.real[0])}. Fonte: cálculo da central.`,
    colunas: [{ id: 'k', nome: `Antecedência, ${CURTOS[s]}`, tipo: 'texto', valor: (l) => (l.k === 1 ? '1 dia' : `${l.k} dias`) }, col('hora', 'Esta estimativa', 'Erro em cada hora'), col('repetir_hora', 'Repetir o último', 'Erro em cada hora'), col('semana_hora', 'Repetir 7 dias antes', 'Erro em cada hora'),
      col('dia', 'Esta estimativa', 'Erro na média do dia'), col('repetir_dia', 'Repetir o último', 'Erro na média do dia'), col('vies', 'Mediana', 'Viés', { sinal: true }), col('vies_esperado', 'Valor esperado', 'Viés', { sinal: true }), col('piso', 'Piso ou não', 'Acerto, % das horas'), col('cobre', 'Faixa', 'Acerto, % das horas')],
  });
}

/** O teste refeito nos dias em que há deck guardado. */
function acertoDoDeck(r, s) {
  const e = r.erro_deck, v = e.submercados[s], col = (quem, id, grupo, extra) => ({ id: quem + id, nome: quem === 'com' ? 'Com o deck' : 'Sem o deck', grupo, tipo: 'numero', valor: (l) => v[quem][id][l.i], ...extra }), par = (...x) => [col('sem', ...x), col('com', ...x)];
  return tabela({
    linhas: e.antecedencias.map((k, i) => ({ k, i })), semOrdem: true, nome: `Erro do PLD estimado com o deck do DESSEM ${CURTOS[s]}`, ref: 'pld.horario',
    nota: `Em R$/MWh; o erro é o da mediana, com o deck do próprio dia e sem ele, em ${e.testados} de ${data(e.de)} a ${data(e.ate)}. Os pesos do deck saíram dos mesmos dias. Com ele a mediana erra menos, mas o valor esperado fica mais abaixo do preço que saiu. Fonte: cálculo da central.`,
    colunas: [antecedencia(e, `Antecedência, ${CURTOS[s]}`), ...par('hora', 'Erro em cada hora'), ...par('dia', 'Erro na média do dia'), ...par('vies_esperado', 'Viés do valor esperado', { sinal: true }), ...par('cobre', 'Horas dentro da faixa, %'), { id: 'casos', nome: 'Dias testados', tipo: 'numero', grupo: ' ', valor: (l) => e.casos[l.i] }],
  });
}

function calibragem(r, s) {
  const e = r.erro, c = e.chances[s];
  return tabela({
    linhas: FAIXAS.map((nome, i) => ({ nome, i })), semOrdem: true, nome: `Chance de sair do piso, conferida ${CURTOS[s]}`, ref: 'pld.horario', nota: 'Fonte: cálculo da central, nos mesmos dias do teste.',
    colunas: [{ id: 'nome', nome: `Quando a conta deu, ${CURTOS[s]}`, tipo: 'texto' }, ...e.antecedencias.map((k, a) => ({ id: `a${k}`, nome: k === 1 ? '1 dia antes' : `${k} dias antes`, tipo: 'numero', grupo: 'Saíram do piso, % das horas', valor: (l) => c[a][l.i][2] })), { id: 'n', nome: '1 dia antes', tipo: 'numero', grupo: 'Horas testadas', valor: (l) => c[0][l.i][0] }],
  });
}

/** O que a central estimou antes de o preço sair, e a conta refeita com a carga líquida do ONS. */
function conferido(r, s) {
  const p = r.placar, q = p.submercados[s], f = r.conferencia, g = f.submercados[s], comum = { ref: 'pld.horario', fonte: fonteDe({}), unidade: 'R$/MWh', casas: 0, altura: 260, formatoX: diaDa };
  const refeita = grafico({ ...comum, titulo: `A curva sozinha nos últimos 30 dias, ${NOMES[s]}`, sub: 'PLD médio do dia, em R$/MWh. A conta refeita com a carga líquida que o ONS programou: mostra só o erro da curva, sem o de prever carga, vento e sol.', x: f.dias.map(ms),
    series: [{ nome: 'PLD publicado', v: g.real, cor: 'var(--tinta)', largura: 2.5 }, { nome: 'Curva, mediana', v: g.p50, cor: 'var(--destaque)', largura: 2.5 }], extra: (i) => [[num(g.erro[i], 1), 'erro médio por hora'], [num(g.repetir[i], 1), 'erro de repetir a véspera']] });
  if (p.dias.length < 2) return [largo(refeita)];
  return [grafico({ ...comum, titulo: `O que a central estimou na véspera, ${NOMES[s]}`, sub: 'PLD médio do dia, em R$/MWh. Estimativas anotadas antes de a CCEE publicar o preço.', x: p.dias.map(ms), faixa: { nome: 'Faixa estimada', min: q.p10, max: q.p90, cor: 'var(--destaque)' },
    series: [{ nome: 'PLD publicado', v: q.real, cor: 'var(--tinta)', largura: 2.5 }, { nome: 'Estimativa, mediana', v: q.p50, cor: 'var(--destaque)', largura: 2.5 }], extra: (i) => [[num(q.erro[i], 1), 'erro médio por hora'], [num(q.repetir[i], 1), 'erro de repetir a véspera'], [`${diaDa(p.feita[i])} às ${p.feita[i].slice(11, 13)}h${p.feita[i].slice(14, 16)}`, 'anotada em'], ...(p.deck[i] ? [[dia(p.deck[i]), 'deck do DESSEM usado']] : [])] }), refeita];
}

// ---------------------------------------------------------------- a página

export default async function pldEstimado(params) {
  const r = await (estatico ? opcional : dados)('pld-estimado'); // no computador, o erro já diz o que falta baixar
  const comCMO = r?.dias.some((d) => d.do_deck); // o deck pode faltar, ou não cobrir nenhum dos dias à frente
  const topo = cabeca('PLD estimado', `O PLD dos próximos dias, por hora e na média do dia, estimado pela central a partir da carga líquida do SIN${comCMO ? ' e do custo marginal que o DESSEM já calculou' : ''}. Não é o preço oficial, que a CCEE publica na véspera.`, refDe(r));
  if (!r) return [topo, aviso('neutro', 'A estimativa volta quando houver PLD recente da CCEE e a carga líquida dos próximos dias.'), veja(['preco', 'PLD e CMO'], ['carga-liquida', 'Carga líquida'])];
  let s = SUBS.includes(params.sub) ? params.sub : 'SE', quantos = params.dias === '7' ? 7 : r.dias.length, oque = ['mediana', 'esperado'].includes(params.mapa) ? params.mapa : 'chance', doDia = params.media === 'mediana' ? 'mediana' : 'esperado';
  const guardar = () => gravar({ sub: s === 'SE' ? null : s, dias: quantos === 7 ? 7 : null, mapa: oque === 'chance' ? null : oque, media: doDia === 'esperado' ? null : doDia });
  const alvos = Object.fromEntries(['diario', 'horas', 'mapa', 'dias', 'curva', 'erro', 'chance', 'placar'].map((k) => [k, h('div')]));
  alvos.curva.className = alvos.placar.className = 'grade';
  const asHoras = () => trocar(alvos.horas, async () => horaAHora(r, s, quantos)), oMapa = () => trocar(alvos.mapa, async () => mapa(r, s, oque)), oDiario = () => trocar(alvos.diario, async () => mapaDosDias(r, doDia, emPe));
  // O mapa por dia fica em pé quando os dias não cabem lado a lado. A largura livre muda com a janela e com o menu.
  const folha = document.querySelector('main'), cabem = (PASSADOS + r.dias.length) * 36 + 130;
  let emPe = folha.clientWidth - 2 * parseFloat(getComputedStyle(folha).paddingLeft) < cabem;
  new ResizeObserver(([e]) => { const l = e.contentRect.width; if (l && l < cabem !== emPe) { emPe = !emPe; requestAnimationFrame(oDiario); } }).observe(alvos.diario);
  const desenhar = () => Promise.all([asHoras(), oMapa(), trocar(alvos.dias, async () => porDia(r, s)), trocar(alvos.curva, async () => [curva(r, s), ponto(r, s)]), trocar(alvos.erro, async () => [acerto(r, s), r.deck && r.erro_deck ? h('div', { style: { 'margin-top': '20px' } }, comTitulo('O mesmo teste com o deck do DESSEM', acertoDoDeck(r, s))) : null]), trocar(alvos.chance, async () => calibragem(r, s)), trocar(alvos.placar, async () => conferido(r, s))]);
  await Promise.all([oDiario(), desenhar()]);
  return [
    topo,
    fatos(r.fatos),
    h('div', { class: 'filtros', style: { 'margin-top': '0' } }, segmentos({ rotulo: 'No mapa por dia', valor: doDia, opcoes: [['esperado', 'Valor esperado'], ['mediana', 'Mediana']], aoMudar: (v) => { doDia = v; guardar(); oDiario(); } })),
    alvos.diario,
    h('div', { class: 'filtros' }, segmentos({ rotulo: 'Submercado', valor: s, opcoes: SUBS.map((q) => [q, CURTOS[q]]), aoMudar: (v) => { s = v; guardar(); desenhar(); } }),
      r.dias.length > 7 ? segmentos({ rotulo: 'Dias à frente', valor: quantos, opcoes: [[r.dias.length, `${r.dias.length} dias`], [7, '7 dias']], aoMudar: (v) => { quantos = v; guardar(); asHoras(); } }) : null),
    alvos.horas,
    h('div', { class: 'filtros' }, segmentos({ rotulo: 'No mapa por hora', valor: oque, opcoes: [['chance', 'Chance de sair do piso'], ['mediana', 'Mediana'], ['esperado', 'Valor esperado']], aoMudar: (v) => { oque = v; guardar(); oMapa(); } })),
    alvos.mapa,
    secao('Dia a dia', 'Mediana é o palpite que menos erra; esperado, a média de tudo o que pode acontecer. Horas fora do piso: a soma das chances de cada hora.', alvos.dias),
    secao('De onde sai a estimativa', 'Com pouca carga líquida o preço fica no piso; de certo ponto em diante, sobe depressa. Esse ponto anda com a chuva, os reservatórios e as térmicas.', alvos.curva),
    secao('Quanto confiar', 'Viés é o quanto a estimativa saiu acima (+) ou abaixo (−) do preço, em média. A faixa promete 80% das horas.', h('div', { class: 'pilha' }, alvos.erro, alvos.chance, alvos.placar)),
    secao('Todas as horas', 'Os quatro submercados, para levar à planilha.', todas(r)),
    secao('Como a conta é feita', null, notas([
      ['A ', h('a', { href: '#carga-liquida' }, 'carga líquida'), ' de cada hora vem do programa do ONS, até onde ele vai, e da estimativa da central nos dias seguintes.'],
      'Para cada hora à frente, a conta procura nos últimos 45 dias as horas com carga líquida parecida, dando mais peso às mais recentes, e lê nelas o preço. Quanto mais longe o dia, mais ela olha também cargas líquidas acima e abaixo da estimada, porque a própria carga líquida pode errar.',
      r.usa_deck ? ['Até a sexta-feira, o DESSEM já calculou o custo marginal (CMO) de cada hora com a rede, as usinas em manutenção e o valor da água. As horas do deck, que sai no ', acervo(), ' na véspera de cada dia, entram na mesma procura: as do próprio dia estimado valem quatro vezes uma hora de hoje; as dos outros dias, metade. Conforme o deck envelhece, elas pesam menos. O resultado dele já traz o PLD do primeiro dia.', r.deck ? '' : ' Agora a central não tem um deck recente, e a conta saiu sem ele.'] : null,
      'A mediana é o palpite que menos erra uma hora. O valor esperado é a média de tudo o que pode acontecer: fica acima da mediana quando a hora pode sair do piso e o preço, disparar.',
      'A média do dia é a das 24 horas. O valor esperado dela já conta a chance de uma hora disparar; a mediana, não.',
      'O último dia com preço acerta o nível da curva. O piso e o teto são os do ano de cada dia: na virada, as horas que ficaram no piso passam a valer o piso novo.',
      `${comCMO ? 'Depois da sexta-feira, a' : 'A'} conta não enxerga restrição de transmissão, manutenção de usinas nem o valor da água que uma revisão do PMO ainda vai trazer. Quando ele muda, a curva só acompanha depois que o preço novo aparece.`,
      'Cada submercado tem a própria curva, sempre contra a carga líquida do SIN.',
      'É uma estimativa para apoiar a análise da mesa. Não é recomendação de compra ou venda de energia.',
    ])),
    veja(['carga-liquida', 'Carga líquida'], ['preco', 'PLD e CMO'], ['forma', 'Forma do preço'], ['programa', 'Programa do dia'], ['pmo', 'Projeção do PMO']),
  ];
}

// Sobra de energia: a água vertida com máquina disponível e os cortes de eólicas e solares, com hora, motivo, lugar e efeito no preço.
import { h, dados, num, mes, ms, data, dia, titulo, CURTOS, segmentos, cabeca, secao, tabela } from '../nucleo.js';
import { grafico, pequenos } from '../graficos.js';
import { largo } from '../partes.js';
import { fatos, notas } from '../clima/comum.js';

const REF = ['sobra.vertida', 'sobra.cortes'], FONTE = 'ONS, energia vertida turbinável e restrição de operação por constrained-off';
const PARCELAS = [['vertida', 'Água vertida com máquina disponível', 'var(--agua)'], ['eolica', 'Corte de eólicas', 'var(--eolica)'], ['solar', 'Corte de solares', 'var(--solar)']];
const TIPOS = { eolica: 'Eólica', solar: 'Solar' }, t = (m) => ms(`${m}-01`);

const mensal = (r) => largo(grafico({
  titulo: 'O que o sistema deixou de gerar, mês a mês', sub: `MWmed.${r.ate.startsWith(r.meses.at(-1)) ? ` ${mes(t(r.meses.at(-1)))} vai até ${data(r.ate)}.` : ` As três medidas vão até ${data(r.ate)}.`}`, ref: REF, fonte: FONTE, unidade: 'MWmed', altura: 280, x: r.meses.map(t), nomeX: 'Mês', formatoX: mes, empilhar: true,
  series: PARCELAS.map(([k, nome, cor]) => ({ nome, v: r.mensal[k], cor, tipo: 'coluna' })), extra: (i) => [[num(PARCELAS.reduce((a, [k]) => a + (r.mensal[k][i] || 0), 0)), 'soma']],
}));

const porHora = (r) => grafico({
  titulo: 'Em que horas sobra', sub: `MWmed em cada hora do dia, média de ${dia(r.janela.de)} a ${data(r.janela.ate)}`, ref: REF, fonte: FONTE, unidade: 'MWmed', x: r.horas.vertida.map((_, i) => i), tipoX: 'hora', formatoX: (k) => `das ${k}h às ${k + 1}h`, empilhar: true,
  series: PARCELAS.map(([k, nome, cor]) => ({ nome, v: r.horas[k], cor, tipo: 'coluna' })), extra: (i) => [[num(PARCELAS.reduce((a, [k]) => a + (r.horas[k][i] || 0), 0)), 'soma']],
});

const noPreco = (r) => grafico({
  titulo: 'Quanto mais sobra, mais o PLD fica no piso', sub: '% das horas com o PLD de SE/CO no piso, conforme a sobra da hora, em GW. Últimos 12 meses.', ref: [...REF, 'pld.horario', 'limites'], fonte: `${FONTE}; CCEE; ANEEL`, unidade: '%', limites: [0, 100],
  x: r.preco.map((_, i) => i), tipoX: 'cat', rotulos: r.preco.map((p) => p.faixa.replace(' GW', '').replace('Menos de ', '< ').replace(' a ', '–').replace(' ou mais', ' ou +')), formatoX: (i) => `${r.preco[i].faixa} de sobra`, nomeX: 'Sobra na hora',
  series: [{ nome: 'Horas no piso', v: r.preco.map((p) => p.no_piso), cor: 'var(--destaque)', tipo: 'coluna' }], extra: (i) => [[`R$ ${num(r.preco[i].mediana)}`, 'PLD do meio (mediana)'], [num(r.preco[i].horas), 'horas nessa faixa']],
});

const percentual = (r) => largo(grafico({
  titulo: 'Quanto do que podiam gerar foi cortado', sub: '% do potencial do mês, usinas que o ONS programa e supervisiona', ref: 'sobra.cortes', fonte: 'ONS, restrição de operação por constrained-off', unidade: '%', casas: 1, zero: true, x: r.meses.map(t), nomeX: 'Mês', formatoX: mes,
  series: [{ nome: 'Eólicas', v: r.mensal.eolica_pct, cor: 'var(--eolica)', rotulo: true }, { nome: 'Solares', v: r.mensal.solar_pct, cor: 'var(--solar)', rotulo: true }],
}));

function porque(r) {
  // Cores que não são as das fontes: aqui a cor é o motivo.
  const cores = ['var(--c7)', 'var(--c5)', 'var(--c6)', 'var(--neutro)'], usadas = Object.entries(r.razoes.nomes).map(([k, nome], i) => ({ k, nome, cor: cores[i] })).filter(({ k }) => Object.values(r.razoes.valores).some((v) => v[k].some((x) => x >= 0.5)));
  return pequenos({
    titulo: 'Por que o ONS cortou', sub: 'MWmed por mês, na mesma escala, pelo motivo que o ONS registra', ref: 'sobra.cortes', fonte: 'ONS, restrição de operação por constrained-off',
    itens: Object.entries(r.razoes.valores).map(([f, v]) => ({ titulo: TIPOS[f], x: r.razoes.meses.map(t), nomeX: 'Mês', formatoX: mes, unidade: 'MWmed', empilhar: true, altura: 190, limites: [0, Math.max(...Object.values(r.razoes.valores).flatMap((q) => r.razoes.meses.map((_, i) => usadas.reduce((a, { k }) => a + (q[k][i] || 0), 0))))],
      series: usadas.map(({ k, nome, cor }) => ({ nome, v: v[k], cor, tipo: 'coluna' })), extra: (i) => [[num(usadas.reduce((a, { k }) => a + (v[k][i] || 0), 0)), 'soma']] })),
    series: usadas.map(({ nome, cor }) => ({ nome, cor, tipo: 'coluna' })),
  });
}

const colunas = [{ id: 'fonte', nome: 'Fonte', tipo: 'texto', valor: (l) => TIPOS[l.fonte] }, { id: 'corte', nome: 'Corte, MWmed', tipo: 'numero' }, { id: 'pct', nome: '% do potencial', tipo: 'numero', casas: 1 }, { id: 'geracao', nome: 'Geração, MWmed', tipo: 'numero' }];

export default async function sobra() {
  const r = await dados('sobra'), periodo = `De ${dia(r.janela.de)} a ${data(r.janela.ate)}.`;
  const onde = h('div'), comum = { ref: 'sobra.cortes', nota: `${periodo} Fonte: ONS.`, altura: '440px', ordem: { id: 'corte', desc: true } };
  const mostrar = (v) => onde.replaceChildren(v === 'estados'
    ? tabela({ ...comum, linhas: r.estados, nome: 'Cortes por estado', colunas: [{ id: 'uf', nome: 'Estado', tipo: 'texto' }, { id: 'dim', nome: 'Subsistema', tipo: 'texto', valor: (l) => CURTOS[l.dim] }, ...colunas] })
    : v === 'usinas' ? tabela({ ...comum, linhas: r.usinas, nome: 'Usinas com maior corte', colunas: [{ id: 'usina', nome: 'Usina ou conjunto', tipo: 'texto', valor: (l) => titulo(l.usina) }, { id: 'uf', nome: 'Estado', tipo: 'texto' }, ...colunas] })
      : tabela({ ...comum, ref: 'sobra.vertida', ordem: { id: 'turbinavel', desc: true }, linhas: r.vertedouros, nome: 'Hidrelétricas com maior vertimento turbinável', // os espaços fazem "ITÁ", de três letras, virar "Itá"
        colunas: [{ id: 'usina', nome: 'Hidrelétrica', tipo: 'texto', valor: (l) => titulo(`${l.usina}  `).trim() }, { id: 'dim', nome: 'Subsistema', tipo: 'texto', valor: (l) => CURTOS[l.dim] }, { id: 'turbinavel', nome: 'Vertido turbinável, MWmed', tipo: 'numero' }, { id: 'geracao', nome: 'Geração, MWmed', tipo: 'numero' }] }));
  mostrar('estados');
  return [
    cabeca('Sobra de energia', 'A energia que o sistema podia gerar e não gerou: água que passou pelo vertedouro com máquina disponível e corte de eólicas e solares.', REF),
    fatos(r.fatos),
    h('div', { class: 'grade' }, mensal(r), porHora(r), r.preco.length ? noPreco(r) : null, percentual(r), porque(r)),
    secao('Onde sobra', `Média dos últimos ${r.janela.dias} dias com as três medidas. ${periodo}`, h('div', { class: 'filtros', style: { 'margin-top': '0' } }, segmentos({ rotulo: 'Ver', valor: 'estados', opcoes: [['estados', 'Cortes por estado'], ['usinas', 'Cortes por usina'], ['agua', 'Água vertida']], aoMudar: mostrar })), onde),
    secao('Como ler', null, notas([
      'Água vertida turbinável é a que passou pelo vertedouro enquanto havia máquina disponível para usá-la. Sem essa sobra, a mesma água teria virado energia.',
      'A sobra de água é um piso. Em dezembro de 2026, o ONS deixava em zero a energia vertida de usinas que vertiam, como Capivara, Jupiá, Taquaruçu e Rosana.',
      'O corte é a geração que o ONS estima que a usina teria, menos a que ela teve sob restrição. Entram as usinas que o ONS programa e supervisiona; a geração distribuída fica de fora.',
      '“Sobra de energia no sistema” é o corte que mais conversa com o PLD: não havia para quem gerar. Os outros motivos são de rede e podem ocorrer com o preço alto.',
      'O ONS revisa os cortes nos meses seguintes, na apuração. Os números do mês corrente são os primeiros publicados.',
    ])),
  ];
}

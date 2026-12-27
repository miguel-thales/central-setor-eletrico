// Preço e térmicas: PLD, CMO, ordem de mérito, motivo do despacho e CVU.
import { h, dados, serie, num, data, dia, ms, faltantes, NOMES, SUBS, titulo, segmentos, cabeca, tabela, trocar, gravar, secao } from '../nucleo.js';
import { porSubsistema, avisoPLD } from '../partes.js';
import { grafico, pilha } from '../graficos.js';

const MOTIVOS = [['inflexibilidade', 'Inflexibilidade'], ['merito', 'Ordem de mérito'], ['eletrica', 'Razão elétrica'], ['unit', 'Unit commitment'], ['exportacao', 'Exportação'], ['energetica', 'Garantia energética']];

async function motivos(dim, nome) {
  const d = await serie('despacho.diario', dim, '60d'), c = d.campos;
  const usados = MOTIVOS.map(([k, n], i) => ({ nome: n, v: c[k], cor: `var(--c${i + 1})`, tipo: 'coluna' })).filter((q) => q.v.some((v) => v >= 0.5));
  const outros = d.datas.map((_, i) => ['reserva', 'gfom', 'perdas', 'gsub'].reduce((a, k) => a + (c[k][i] || 0), 0));
  if (outros.some((v) => v >= 0.5)) usados.push({ nome: 'Outros', v: outros, cor: 'var(--neutro)', tipo: 'coluna' });
  const falta = faltantes(d.datas).map(dia);
  const nota = falta.length ? `Sem dado no arquivo do ONS: ${falta.length > 6 ? `${falta.length} dias` : falta.join(', ')}. O espaço vazio não é geração zero.` : null;
  const g = grafico({ nota, titulo: `Geração térmica por motivo de despacho, ${nome}`, sub: `MWmed por dia, últimos 60 dias, até ${data(d.datas.at(-1))}`, unidade: 'MWmed', fonte: 'ONS, geração térmica por motivo de despacho', x: d.datas.map(ms), empilhar: true, series: usados,
    extra: (i) => [[num(c.total[i]), 'total']] });
  g.classList.add('largo');
  return g;
}

export default async function preco(params) {
  const [lista, m, limites, semPLD] = await Promise.all([dados('series'), dados('merito'), dados('limites'), avisoPLD()]);
  let dim = NOMES[params.sub] ? params.sub : 'SIN';
  const ano = +m.semana.slice(0, 4), lim = limites.find((l) => l.ano === ano);
  const alvo = h('div', { class: 'grade' });
  const itens = m.itens.map((i) => ({ ...i, nome: titulo(i.usina), sub: i.subsistema }));
  const desenhar = () => trocar(alvo, async () => {
    const da = itens.filter((i) => dim === 'SIN' || i.subsistema === dim);
    const p = pilha({ titulo: `Ordem de mérito das térmicas, ${NOMES[dim]}`, sub: `CVU da semana até ${data(m.semana)}, em R$/MWh, e disponibilidade programada de ${data(m.dia)}. Só usinas com disponibilidade.`, itens: da, fonte: 'ONS, CVU e geração térmica', refs: lim ? [{ nome: `Teto estrutural do PLD ${ano}:`, valor: lim.maximo_estrutural }] : [] });
    p.classList.add('largo');
    return [p, await motivos(dim, NOMES[dim])];
  });
  const doPLD = lista.find((x) => x.id === 'pld.diario'), piso = lim ? [{ nome: 'Piso', valor: lim.minimo, casas: 2 }] : [];
  const [pld, porHora, semihorario, semanal] = await Promise.all([
    doPLD && porSubsistema({ id: 'pld.diario', campo: 'medio', medida: 'PLD médio', periodo: '90d', titulo: 'PLD médio diário, últimos 90 dias', sub: 'R$/MWh, mesma escala nos quatro submercados', fonte: 'CCEE, PLD horário', refs: piso }),
    doPLD && porSubsistema({ id: 'pld.horario', campo: 'pld', medida: 'PLD', periodo: '14d', titulo: 'PLD hora a hora, últimos 14 dias', sub: 'R$/MWh, mesma escala nos quatro submercados', fonte: 'CCEE, PLD horário', refs: piso }),
    porSubsistema({ id: 'cmo.semihorario', campo: 'cmo', medida: 'CMO', periodo: '14d', titulo: 'CMO a cada meia hora, últimos 14 dias', sub: 'R$/MWh, modelo DESSEM, mesma escala nos quatro subsistemas', fonte: 'ONS, CMO semi-horário' }),
    porSubsistema({ id: 'cmo.semanal', campo: 'medio', medida: 'CMO médio', corte: 104, semanal: true, titulo: 'CMO semanal, últimas 104 semanas', sub: 'R$/MWh, modelo DECOMP, média da semana, mesma escala', fonte: 'ONS, CMO semanal', degrau: true }), desenhar()]);
  const tab = tabela({ linhas: itens, nome: `CVU das térmicas ${m.semana}`, altura: '460px', ordem: { id: 'cvu', desc: false }, nota: 'Fonte: ONS. Usinas sem disponibilidade casada pelo código aparecem com traço.',
    colunas: [{ id: 'nome', nome: 'Usina', tipo: 'texto' }, { id: 'subsistema', nome: 'Subsistema', tipo: 'texto' }, { id: 'combustivel', nome: 'Combustível', tipo: 'texto' }, { id: 'cvu', nome: 'CVU, R$/MWh', tipo: 'numero', casas: 2 },
      { id: 'disponivel', nome: 'Disponível, MW', tipo: 'numero' }, { id: 'geracao', nome: 'Geração, MWmed', tipo: 'numero' }, { id: 'inflexivel', nome: 'Inflexível, MWmed', tipo: 'numero' }] });
  const junto = (g) => h('div', { style: { 'margin-bottom': '16px' } }, g);
  return [
    cabeca('Preço e térmicas', `${doPLD ? `PLD até ${dia(doPLD.fim)}; ` : ''}CMO semanal até ${dia(m.semana)}; CMO semi-horário até ${dia(lista.find((x) => x.id === 'cmo.diario').fim)}`), semPLD, pld && junto(pld), porHora && junto(porHora), junto(semihorario), junto(semanal),
    h('div', { class: 'filtros' }, segmentos({ rotulo: 'Subsistema', valor: dim, opcoes: ['SIN', ...SUBS].map((q) => [q, q === 'SE' ? 'SE/CO' : q]), aoMudar: (v) => { dim = v; gravar({ sub: v }); desenhar(); } })), alvo,
    secao('CVU por usina', `Semana até ${data(m.semana)}. Disponibilidade e geração de ${data(m.dia)}.`, tab),
  ];
}

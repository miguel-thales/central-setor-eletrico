// Clima: a casca com quatro partes. Cada uma carrega só o que usa, e a falta do monitor não derruba a de índices.
import { h, dados, mes, cabeca, subabas, trocar, gravar } from '../nucleo.js';

const PARTES = [['situacao', 'Situação'], ['quinzena', 'Próximos 15 dias'], ['chuva', 'Próximos meses'], ['relacao', 'Relação com a ENA']];

export default async function clima(params) {
  let parte = PARTES.some(([p]) => p === params.parte) ? params.parte : 'situacao';
  const alvo = h('div'), fim = (await dados('clima')).indices.map((i) => i.mes).sort().at(-1);
  const abrir = () => trocar(alvo, async () => (await import(`../clima/${parte}.js`)).default(params, (novo) => { Object.assign(params, novo); gravar({ parte: parte === 'situacao' ? '' : parte, ...novo }); }));
  await abrir();
  return [
    cabeca('Clima', `Índices até ${mes(fim)}, chuva prevista e o que eles dizem sobre a ENA`),
    subabas({ rotulo: 'Partes da página', opcoes: PARTES, valor: parte, aoMudar: (v) => { parte = v; gravar({ parte: v === 'situacao' ? '' : v }); abrir(); } }), alvo,
  ];
}

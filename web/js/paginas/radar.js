// Fora do comum: o que está entre os extremos já vistos nesta época do ano e os recordes dos últimos dias.
import { h, dados, num, dia, data, mes, titulo, CURTOS, segmentos, cabeca, secao, tabela } from '../nucleo.js';
import { fatos, notas } from '../clima/comum.js';

const CASAS = { '% da MLT': 0, '% do máximo': 1, '% do volume útil': 1, mm: 0 }, GRUPOS = { ENA: 'Afluência', Armazenamento: 'Armazenamento', Chuva: 'Chuva' };
const valor = (v, i) => `${num(v, i.casas ?? CASAS[i.unidade] ?? 1)}${i.unidade.startsWith('%') ? i.unidade : ` ${i.unidade}`}`;
const quando = (t) => (t.length > 10 ? `${data(t)} às ${+t.slice(11, 13)}h` : data(t));
const REF = ['ena.longa', 'ear.subsistema', 'chuva.bacia', 'carga.diaria', 'balanco.horario'];

function extremos(r) {
  const alvo = h('div'), tem = Object.keys(GRUPOS).filter((g) => r.itens.some((i) => i.grupo === g));
  const mostrar = (g) => alvo.replaceChildren(tabela({
    linhas: r.itens.filter((i) => g === 'tudo' || i.grupo === g), nome: 'Fora do comum para a época', altura: '560px', ref: ['ena.longa', 'ear.bacia', 'reservatorio.diario', 'chuva.bacia'], vazio: 'Nada fora do comum nesta medida.', nota: 'Fonte: ONS (ENA e EAR) e CHIRPS v3 (chuva); cálculo da central.',
    colunas: [{ id: 'local', nome: 'Onde', tipo: 'texto', valor: (i) => (CURTOS[i.dim] && i.local === i.dim ? CURTOS[i.dim] : i.serie === 'reservatorio.diario' ? `Reservatório ${titulo(i.local)}` : i.local) }, { id: 'medida', nome: 'Medida', tipo: 'texto' },
      { id: 'valor', nome: 'Agora', tipo: 'numero', ver: (i) => valor(i.valor, i) }, { id: 'mediana', nome: 'Normal da época', tipo: 'numero', ver: (i) => valor(i.mediana, i) },
      { id: 'posicao', nome: 'Posição para a data', tipo: 'numero', valor: (i) => i.posicao / i.anos, ver: (i) => `${i.posicao === 1 ? '' : `${i.posicao}º `}${i.lado === 'alto' ? 'maior' : 'menor'} em ${i.anos} anos` },
      { id: 'dias', nome: 'Assim há', tipo: 'numero', ver: (i) => (i.dias == null ? '–' : `${i.dias >= 120 ? '120 dias ou mais' : i.dias === 1 ? '1 dia' : `${i.dias} dias`}`) }, { id: 'data', nome: 'Até', tipo: 'texto', ver: (i) => (i.grupo === 'Chuva' ? mes(i.data) : dia(i.data)) }],
  }));
  mostrar('tudo');
  return [h('div', { class: 'filtros', style: { 'margin-top': '0' } }, segmentos({ rotulo: 'Medida', valor: 'tudo', opcoes: [['tudo', 'Todas'], ...tem.map((g) => [g, GRUPOS[g]])], aoMudar: mostrar })), alvo];
}

const recordes = (r) => tabela({
  linhas: r.recordes, nome: 'Recordes recentes', semOrdem: true, ref: ['carga.diaria', 'balanco.horario', 'sobra.cortes', 'sobra.vertida', 'temperatura.aeroportos'], vazio: `Nenhum recorde nos últimos ${r.recente} dias.`, nota: 'Fonte: ONS e aeroportos (METAR); cálculo da central.',
  colunas: [{ id: 'nome', nome: 'Recorde', tipo: 'texto' }, { id: 'local', nome: 'Onde', tipo: 'texto', valor: (i) => CURTOS[i.dim] || i.local }, { id: 'valor', nome: 'Valor', tipo: 'numero', ver: (i) => valor(i.valor, i) }, { id: 'quando', nome: 'Quando', tipo: 'texto', ver: (i) => quando(i.quando) },
    { id: 'antes', nome: 'Recorde anterior', tipo: 'numero', ver: (i) => valor(i.antes, i) }, { id: 'quando_antes', nome: 'Em', tipo: 'texto', ver: (i) => quando(i.quando_antes) }, { id: 'desde', nome: 'Comparado desde', tipo: 'texto' }],
});

export default async function radar() {
  const r = await dados('radar');
  return [
    cabeca('Fora do comum', 'Uma varredura de todas as bacias, reservatórios e séries: o que está nos extremos já vistos nesta época do ano e o que bateu recorde.', REF),
    r.fatos.length ? fatos(r.fatos) : null,
    secao('Para esta época do ano', `Entre os ${r.extremo}% mais altos ou mais baixos já medidos na mesma data, com ao menos ${r.minimo_de_anos} anos de história.`, extremos(r)),
    secao(`Recordes dos últimos ${r.recente} dias`, 'O maior valor de toda a série, em qualquer época do ano.', recordes(r)),
    secao('Como ler', null, notas([
      'A posição compara o mesmo dia do ano. A afluência é a média de sete dias; a chuva, a soma de três meses.',
      'Entram as bacias com armazenamento, os reservatórios grandes e os quatro subsistemas. Quem parou de publicar há mais de 15 dias sai da lista.',
      'Os recordes de carga e de solar contam desde 29/04/2023, quando o ONS passou a somar a geração distribuída; antes disso a medida era outra. A solar do dia e da hora inclui os telhados.',
      'Um extremo não é previsão: diz que a situação é rara, não para onde ela vai.',
    ])),
  ];
}

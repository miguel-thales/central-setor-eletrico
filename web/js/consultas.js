// As consultas que, no computador, o servidor faz em consulta/. No site elas rodam aqui, sobre os arquivos de dados/.
import { dados, fatia, sem_acento } from './nucleo.js';

const POR_PAGINA = 30, ONDE = ['assunto', 'decisao', 'processo', 'relator', 'classe', 'ato', 'numero'];
const textoDe = (i) => (i.texto ??= sem_acento(ONDE.map((c) => i[c] || '').join(' ')));

/** Decisões da Diretoria: todas as palavras precisam aparecer no item; trecho entre aspas vale como frase. */
export async function decisoes({ texto = '', ano = '', classe = '', ato = '', pagina = 0 }) {
  const f = await dados('decisoes-filtros'), anos = ano ? [+ano] : f.anos, inicio = pagina * POR_PAGINA;
  const termos = [...texto.matchAll(/"([^"]+)"|(\S+)/g)].map((m) => sem_acento(m[1] || m[2]));
  const itens = [];
  let total = anos.reduce((a, x) => a + (f.por_ano[x] || 0), 0);
  if (termos.length || classe || ato) {
    for (const l of await Promise.all(anos.map((a) => dados(`decisoes/${a}`)))) itens.push(...l.filter((i) => (!classe || i.classe === classe) && (!ato || i.ato === ato) && termos.every((t) => textoDe(i).includes(t))));
    total = itens.length;
  } else { // sem filtro, bastam os anos que a página mostra
    for (const a of anos) if (itens.length < inicio + POR_PAGINA) itens.push(...await dados(`decisoes/${a}`));
  }
  return { total, pagina, por_pagina: POR_PAGINA, itens: itens.slice(inicio, inicio + POR_PAGINA) };
}

export const tarifas = ({ agente, subgrupo = '', base = 'Tarifa de Aplicação' }) => dados(`tarifas/${fatia(agente)}`).then((l) => l.filter((x) => (!subgrupo || x.subgrupo === subgrupo) && (!base || x.base === base)));

export const similares = ({ meses, receita }) => dados(`similares/${receita}-${meses}`);

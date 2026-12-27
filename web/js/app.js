// Navegação, situação das fontes no topo e atualização.
import { h, dados, data, dia, esquecer, estatico, aviso, icone, ErroDados } from './nucleo.js';
import { esconderDica } from './graficos.js';

const PAGINAS = [
  ['mesa', 'Mesa'], ['hidrologia', 'Hidrologia'], ['carga', 'Carga e geração'], ['preco', 'Preço e térmicas'],
  ['regulatorio', 'Regulatório'], ['clima', 'Clima'], ['similares', 'Anos parecidos'], ['series', 'Séries'], ['catalogo', 'Catálogo'], ['fontes', 'Fontes'],
];
const conteudo = document.getElementById('conteudo'), estado = document.getElementById('estado');
const abas = document.getElementById('abas'), acoes = document.getElementById('acoes');

for (const [id, nome] of PAGINAS) abas.append(h('a', { href: `#${id}` }, nome));

// ---------------------------------------------------------------- páginas

function endereco() {
  const [id, q] = location.hash.slice(1).split('?');
  return { id: PAGINAS.some(([p]) => p === id) ? id : 'mesa', params: Object.fromEntries(new URLSearchParams(q || '')) };
}

let vez = 0;
async function abrir({ rolar = true } = {}) {
  const { id, params } = endereco(), v = ++vez;
  esconderDica();
  for (const a of abas.children) {
    const aqui = a.hash === `#${id}`;
    if (aqui) { a.setAttribute('aria-current', 'page'); a.scrollIntoView({ block: 'nearest', inline: 'nearest' }); } else a.removeAttribute('aria-current');
  }
  document.title = `${PAGINAS.find(([p]) => p === id)[1]} · Central do Setor Elétrico`;
  conteudo.classList.add('espera');
  let filhos;
  try {
    filhos = await (await import(`./paginas/${id}.js`)).default(params);
  } catch (e) {
    console.error(e);
    const semDados = e instanceof ErroDados && e.status === 404 && !estatico;
    filhos = semDados && ultima?.progresso.rodando
      ? aviso('neutro', h('strong', {}, 'Baixando os dados pela primeira vez.'), ' São cerca de 150 MB. A página abre sozinha quando terminar.')
      : semDados && ultima && !ultima.series.length
        ? aviso('neutro', h('strong', {}, 'Ainda não há dados neste computador.'), ' Clique em Atualizar, no alto da página. A primeira carga baixa cerca de 150 MB, e a página abre sozinha quando terminar.')
        : aviso('atencao', e instanceof ErroDados ? e.message : 'A página não abriu por um erro interno. O detalhe está no console do navegador (F12).');
  }
  if (v !== vez) return;
  conteudo.replaceChildren(...[filhos].flat(Infinity).filter(Boolean));
  conteudo.classList.remove('espera');
  if (rolar) scrollTo(0, 0);
}
addEventListener('hashchange', () => abrir());

// ---------------------------------------------------------------- tema

function tema() {
  const raiz = document.documentElement;
  const escuro = () => (raiz.dataset.tema ? raiz.dataset.tema === 'escuro' : matchMedia('(prefers-color-scheme: dark)').matches);
  // A cópia pode abrir dentro de outra página, que avisa o tema dela por data-theme. A escolha da pessoa vem antes.
  const daMoldura = { dark: 'escuro', light: 'claro' }[raiz.dataset.theme];
  if (daMoldura) raiz.dataset.tema = daMoldura;
  try { const t = localStorage.getItem('tema'); if (t) raiz.dataset.tema = t; } catch { /* sem armazenamento */ }
  const b = h('button', { type: 'button', class: 'botao', onclick: () => {
    raiz.dataset.tema = escuro() ? 'claro' : 'escuro';
    try { localStorage.setItem('tema', raiz.dataset.tema); } catch { /* idem */ }
    b.textContent = escuro() ? 'Tema claro' : 'Tema escuro';
  } }, escuro() ? 'Tema claro' : 'Tema escuro');
  return b;
}

// ---------------------------------------------------------------- situação das fontes

const PARADO = 7;       // horas sem site novo até avisar: ele se refaz a cada duas
const CONFERE = 600000; // no site aberto, de quanto em quanto tempo procurar versão nova
let ultima = null, relogio;
const botao = h('button', { type: 'button', class: 'botao', onclick: () => atualizar() }, 'Atualizar');

/** Quando a cópia foi feita. No site, que se refaz sozinho, avisa também se ele parou. */
function feitaEm(st) {
  const hora = `${data(st.agora)} às ${st.agora.slice(11, 16)}`;
  if (!st.codigo) return h('span', {}, `Cópia de leitura de ${hora}`);
  return Date.now() / 1000 - st.segundos > PARADO * 3600 ? h('a', { href: '#fontes' }, icone('atencao'), `Site parado desde ${hora}`) : h('span', {}, `Atualizado em ${hora}`);
}

function mostrarEstado(st) {
  if (st.progresso.rodando) {
    estado.replaceChildren(h('span', {}, `Atualizando. ${st.progresso.mensagem}`));
    botao.disabled = true;
    return;
  }
  botao.disabled = false;
  const ate = st.series.find((x) => x.id === 'ena.subsistema')?.fim; // a data que vale para a mesa: o ONS solta parte dos reservatórios um dia antes
  // Os três portais do setor aparecem sempre; as fontes de clima, só quando há problema.
  estado.replaceChildren(...(estatico ? [feitaEm(st)] : []), ...st.fontes.filter((f) => ['ons', 'ccee', 'aneel'].includes(f.id) || f.pausa || f.bloqueio || f.falhas?.length).map((f) => {
    const bloqueada = f.pausa || f.bloqueio, falhou = f.falhas?.length;
    const [tipo, texto] = bloqueada ? ['critico', `${f.nome} ${f.id === 'ons' ? 'bloqueado' : 'bloqueada'}`] : falhou ? ['atencao', `${f.nome} com falha`]
      : f.conferido ? ['bom', f.id === 'ons' && ate ? `ONS até ${dia(ate)}` : `${f.nome} em dia`] : ['neutro', `${f.nome} ainda sem conferência`];
    return h('a', { href: '#fontes' }, icone(tipo), texto);
  }));
}

async function conferir() {
  clearTimeout(relogio);
  try {
    esquecerSituacao();
    const st = await dados('situacao');
    const mudou = ultima && (ultima.montado !== st.montado || (ultima.progresso.rodando && !st.progresso.rodando));
    if (ultima && ultima.tela !== st.tela) { location.reload(); return; } // a tela mudou de versão: os dados novos podem precisar dela
    ultima = st;
    mostrarEstado(st);
    if (mudou) { esquecer(); abrir({ rolar: false }); }
    if (!estatico || st.codigo) relogio = setTimeout(conferir, estatico ? CONFERE : st.progresso.rodando ? 2500 : 120000);
  } catch (e) {
    if (estatico && ultima) { relogio = setTimeout(conferir, CONFERE); return; } // queda de rede de quem lê: a página continua valendo
    estado.replaceChildren(icone('critico'), h('span', {}, 'Central fora do ar'));
    if (!estatico) relogio = setTimeout(conferir, 10000);
  }
}
// A situação muda sozinha: nunca fica guardada entre consultas.
function esquecerSituacao() { dados.esquecer('situacao'); }

async function atualizar() {
  botao.disabled = true;
  try { await fetch('atualizar', { method: 'POST', headers: { 'X-Central': '1' } }); } catch { /* conferir() mostra que a central saiu do ar */ }
  setTimeout(async () => {
    await conferir();
    if (ultima && !ultima.series.length) abrir({ rolar: false }); // primeira carga: a página passa a dizer que está baixando
  }, 400);
}

if (!estatico) acoes.append(botao);
acoes.append(tema());
await conferir();
abrir();

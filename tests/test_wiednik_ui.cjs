const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const html = fs.readFileSync(path.join(__dirname, '../runtime/wiednik/web/wiednik.html'), 'utf8');
const script = html.match(/<script nonce="\{\{NONCE}}">([\s\S]*?)<\/script>/)[1];
const bilingualVersion = {
  indexes: { pl: 'pl-index', en: 'en-index' },
  document_language: 'pl',
  answer_language: 'pl',
};

class Element {
  constructor(tagName = '') {
    this.tagName = tagName;
    this.value = '';
    this.lang = '';
    this.textContent = '';
    this.children = [];
    this.events = Object.create(null);
  }
  addEventListener(name, listener) { this.events[name] = listener; }
  replaceChildren(...children) { this.children = children; }
  append(...children) { this.children.push(...children); }
  focus() {}
  dispatch(name) { return this.events[name]({ preventDefault() {} }); }
}

async function setup({ version = bilingualVersion, reply = { ok: true, data: {} } } = {}) {
  const elements = new Map([...html.matchAll(/\bid="([^"]+)"/g)]
    .map(([, id]) => [id, new Element()]));
  const element = id => elements.get(id);
  const documents = { documentElement: new Element('html'), getElementById: element,
    createElement: tag => new Element(tag) };
  for (const id of ['interface-language', 'document-language', 'answer-language']) element(id).value = 'pl';
  const calls = [];
  await vm.runInNewContext(script, {
    document: documents, AbortController, setTimeout, clearTimeout,
    fetch: async (target, options) => {
      calls.push({ target, options });
      if (target === '/version') return { ok: true, json: async () => version };
      assert.equal(target, '/api/ask');
      if (reply instanceof Error) throw reply;
      return { ok: reply.ok, json: async () => reply.data };
    }
  });
  const choose = (id, value) => {
    element(id).value = value;
    if (element(id).events.change) element(id).dispatch('change');
  };
  return { element, documents, calls, choose };
}

test('localized interface changes labels and examples but keeps the two request choices', async () => {
  const { element, documents, choose } = await setup();
  assert.equal(element('document-label').textContent, 'Wydanie raportu');
  assert.match(element('examples').children[1].textContent, /nie przekraczał 20%/);
  choose('answer-language', 'en');
  choose('document-language', 'en');
  assert.match(element('examples').children[1].textContent, /poniżej 20%/);
  choose('interface-language', 'en');
  assert.equal(documents.documentElement.lang, 'en');
  assert.equal(documents.title, 'Wiednik — public procurement demo');
  assert.equal(element('document-label').textContent, 'Report edition');
  assert.equal(element('question').placeholder, 'Enter a question about the report…');
  assert.match(element('privacy').textContent, /sent to OpenAI/);
  assert.equal(element('document-language').value, 'en');
  assert.equal(element('answer-language').value, 'en');
  assert.equal(element('examples').children.length, 3);
  assert.match(element('examples').children[1].textContent, /below 20%/);
  choose('document-language', 'pl');
  assert.match(element('examples').children[1].textContent, /at most 20%/);
  element('examples').children[1].dispatch('click');
  assert.match(element('question').value, /at most 20%/);
});

test('sends independent edition and answer language; marks structured literal quotes', async () => {
  const literal = 'Evidence as text <em>not markup</em>';
  const { element, calls, choose } = await setup({reply: {ok: true, data: {
    rendered_answer: 'Polska odpowiedź z cytatem', answer_language: 'pl', elapsed_seconds: 1.5,
    sources: [{publisher: 'ECA', title: 'Special report', pdf_pages: [18],
      quote_language: 'en', quotes: [literal]}]
  }}});
  choose('interface-language', 'en');
  choose('document-language', 'en');
  element('question').value = '  Question  ';
  await element('form').dispatch('submit');
  assert.deepEqual(JSON.parse(calls[1].options.body), {
    question: 'Question', document_language: 'en', answer_language: 'pl'
  });
  assert.equal(element('answer').lang, 'pl');
  assert.equal(element('answer').textContent, 'Polska odpowiedź z cytatem');
  assert.equal(element('source-list').children[2].tagName, 'blockquote');
  assert.equal(element('source-list').children[2].lang, 'en');
  assert.equal(element('source-list').children[2].textContent, literal);
  assert.equal(element('status').textContent, 'Answer ready in 1.5 s.');
});

test('localizes a backend error code instead of rendering the backend message', async () => {
  const { element, choose } = await setup({reply: {
    ok: false, data: {error_code: 'request_limit', message: 'Backend text'}
  }});
  choose('interface-language', 'en');
  element('question').value = 'Question';
  await element('form').dispatch('submit');
  assert.match(element('status').textContent, /query limit has been reached/);
  choose('interface-language', 'pl');
  assert.match(element('status').textContent, /limit zapytań/);
  assert.equal(element('answer').hidden, true);
});

test('localizes transport timeouts and leaves the form usable', async () => {
  const error = new Error('test timeout');
  error.name = 'AbortError';
  const { element, choose } = await setup({reply: error});
  choose('interface-language', 'en');
  element('question').value = 'Question';
  await element('form').dispatch('submit');
  assert.match(element('status').textContent, /timed out/);
  assert.equal(element('submit').disabled, false);
});

test('legacy PL runtime retains its original payload with an English interface', async () => {
  const { element, calls, choose } = await setup({version: {index_sha256: 'pl-index'},reply: {
    ok: true, data: {rendered_answer: 'Polska odpowiedź', elapsed_seconds: 1,
      sources: [{publisher: 'ETO',title: 'Raport',pdf_pages: [21],quotes: ['Dosłowny cytat']} ]}
  }});
  choose('interface-language', 'en');
  assert.equal(element('answer-language').disabled, true);
  assert.equal(element('document-language').disabled, true);
  assert.equal(element('document-label').textContent, 'Report edition');
  element('question').value = 'Question';
  await element('form').dispatch('submit');
  assert.deepEqual(JSON.parse(calls[1].options.body), {question: 'Question'});
  assert.equal(element('source-list').children[2].lang, 'pl');
});

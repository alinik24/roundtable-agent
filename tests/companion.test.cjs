'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

test('companion releases pending camera and queues only pinned speech before review', async () => {
  function element() {
    return {value: '', open: true, addEventListener(name, fn) { this[name] = fn; },
      replaceChildren(...children) { this.children = children; }, add() {}};
  }
  const elements = new Map();
  const $ = id => {
    if (!elements.has(id)) elements.set(id, element());
    return elements.get(id);
  };
  let grant;
  let stopped = 0;
  const calls = [];
  const state = {
    meeting: {capture_consent_confirmed: true, processing_consent_confirmed: true},
    transcript: [{id: 'turn', text: 'Can we meet?', revision: 3}],
    objects: [],
  };
  const context = vm.createContext({
    $, state, mid: 'meeting', window: {addEventListener() {}}, document: {createElement: element},
    navigator: {mediaDevices: {getUserMedia: options => {
      assert.equal(options.audio, false);
      return new Promise(resolve => { grant = resolve; });
    }}},
    activeAudio: () => true,
    modelData: {routes: {chat: 'approved-route'}},
    modelUsable: (key, task) => key === 'approved-route' && task === 'chat',
    consentGranted: (meeting, flag) => meeting?.[flag] === true,
    async api(path, body) { calls.push({path, body}); return {id: 'job'}; },
    async refresh() {}, updateControls() {},
    speakButton: text => ({text, disabled: true}),
  });
  vm.runInContext(fs.readFileSync('static/companion.js', 'utf8'), context);
  const pending = $('companionPreview').onclick();
  $('meetingCompanion').open = false;
  $('meetingCompanion').toggle();
  grant({getTracks: () => [{stop() { stopped++; }}]});
  await pending;
  assert.equal(stopped, 1);
  assert.equal($('companionVideo').srcObject, null);
  await $('companionDraft').onclick();
  assert.equal(calls.length, 1);
  assert.equal(calls[0].body.companion_reply, true);
  assert.equal(calls[0].body.segment_revisions.turn, 3);
  assert.equal($('companionDraft').disabled, true);
  state.objects.push({kind: 'job', id: 'job', status: 'completed', artifact_id: 'draft'},
    {kind: 'note', id: 'draft', body: 'We could discuss options.'});
  context.updateControls();
  assert.equal($('companionReply').children[0].textContent, 'We could discuss options.');
  assert.match($('companionReply').children[2].text, /^Meeting assistant draft\./);
});

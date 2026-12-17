'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

test('companion releases pending camera and queues only pinned speech before review', async () => {
  function element() {
    return {children: [], append(...items) {this.children.push(...items);}, value: '', open: true, addEventListener(name, fn) { this[name] = fn; },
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
  let focused = false;
  const row = {dataset:{segment:'turn'}, focus(){focused=true;}, scrollIntoView(){}};
  $('transcript').querySelectorAll = () => [row];
  context.setFollow = (lane,on) => assert.equal(on,false);
  state.objects[0].artifact_id = 'review';
  state.objects.push({id:'review',body:'Draft',input_segment_revisions:{turn:3},readings:{
    Skeptic:{segment_id:'turn',revision:3,start_ms:0,source:'system',quote:'Can we meet?',answer:'When?'}
  }});
  context.updateControls();
  const jump=$('companionReply').children[0].children[2];
  jump.onclick();
  assert.ok(focused);
  state.transcript[0].revision++;
  focused=false;
  jump.onclick();
  assert.equal(focused,false);
  context.updateControls();
  assert.equal($('companionReply').children.length,0);
  assert.match($('companionStatus').textContent,/Source changed/);
});

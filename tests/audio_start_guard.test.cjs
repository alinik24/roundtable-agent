'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

class Element {
  constructor(id) {
    this.id = id;
    this.value = id === 'command' ? 'brief' : '';
    this.checked = false;
    this.disabled = false;
    this.children = [];
    this.textContent = '';
    this.scrollHeight = 0;
    this.style = {};
    this.dataset = {};
  }
  add(option) { this.children.push(option); }
  append(...items) { this.children.push(...items); }
  setAttribute(name, value) { this[name] = String(value); }
  replaceChildren(...items) { this.children = items; }
  addEventListener(type, callback) { this['on' + type] = callback; }
  dispatchEvent(event) { this['on' + event.type]?.(event); }
  querySelector() { return null; }
  querySelectorAll() { return []; }
  remove() {}
  get options() { return this.children; }
}

test('simulated system-audio start, final flush, cleanup, and meeting privacy states', async () => {
  const elements = new Map();
  const element = id => {
    if (!elements.has(id)) elements.set(id, new Element(id));
    return elements.get(id);
  };
  const microphoneResolvers = [];
  let microphoneRequests = 0;
  const displayResolvers = [];
  let displayRequests = 0;
  let sharedStops = 0;
  let microphoneStops = 0;
  let audioContextResumes = 0;
  let failAudioContextConstruction = false;
  const mixerConnections = [];
  const sockets = [];
  const recorders = [];
  const spoken = [];
  let speechCancels = 0;
  const speechSynthesis = {
    speaking: false,
    getVoices: () => [{ name: 'Synthetic local voice', lang: 'en-US', localService: true }],
    addEventListener() {},
    cancel() { speechCancels += 1; this.speaking = false; },
    speak(utterance) { spoken.push(utterance); this.speaking = true; utterance.onstart?.(); },
  };
  const confirmAnswers = [];
  const meeting = {
    id: 'meeting-1', title: 'Permission fixture', closed: false,
    capture_consent_confirmed: true, processing_consent_confirmed: false,
    allowed_providers: [],
  };
  const otherMeeting = {
    ...meeting, id: 'meeting-2', title: 'Manual-only fixture',
    capture_consent_confirmed: false,
  };
  const meetingFetches = [];
  const response = data => ({ ok: true, json: async () => data });
  const AudioContextMock = class AudioContext {
    constructor() { if (failAudioContextConstruction) throw new Error('test mixer setup failed'); }
    resume() { audioContextResumes += 1; return Promise.resolve(); }
    close() { return Promise.resolve(); }
    createMediaStreamDestination() { return { stream: { getTracks: () => [] } }; }
    createMediaStreamSource(stream) { return { connect: destination => mixerConnections.push({ stream, destination }) }; }
  };
  const MediaRecorderMock = class MediaRecorder {
    constructor(stream) { this.stream = stream; recorders.push(this); this.state = 'inactive'; }
    static isTypeSupported() { return true; }
    start(timeslice) { this.state = 'recording'; this.timeslice = timeslice; }
    stop() { this.state = 'inactive'; this.onstop?.(); }
  };
  const context = {
    console,
    MediaStream: class { constructor(tracks) { this.tracks = tracks; } },
    document: {
      getElementById: element,
      createElement: tag => new Element(tag),
      querySelectorAll: () => [],
      body: { dataset: {} },
    },
    CSS: { escape: value => value },
    Event: class Event { constructor(type) { this.type = type; } },
    location: { protocol: 'http:', host: '127.0.0.1:8765' },
    Option: function Option(text, value) { this.text = text; this.value = value; },
    confirm: () => confirmAnswers.shift() ?? true,
    WebSocket: class WebSocket {
      static OPEN = 1;
      constructor(url) { this.url = url; this.readyState = 1; this.sent = []; sockets.push(this); }
      send(data) { this.sent.push(data); }
      close() { if (this.readyState === 3) return; this.readyState = 3; this.onclose?.(); }
    },
    window: {
      MediaRecorder: MediaRecorderMock,
      AudioContext: AudioContextMock,
      speechSynthesis,
      SpeechSynthesisUtterance: class SpeechSynthesisUtterance {
        constructor(text) { this.text = text; }
      },
    },
    AudioContext: AudioContextMock,
    MediaRecorder: MediaRecorderMock,
    navigator: {
      language: 'en-US',
      mediaDevices: {
        getUserMedia() {
          microphoneRequests += 1;
          return new Promise((resolve, reject) => { microphoneResolvers.push({ resolve, reject }); });
        },
        getDisplayMedia(options) {
          displayRequests += 1;
          assert.equal(options.audio, true);
          assert.equal(options.video, true);
          return new Promise(resolve => { displayResolvers.push(resolve); });
        },
      },
    },
    fetch: async url => {
      if (url === '/api/meetings') return response([meeting, otherMeeting]);
      if (url === '/api/models') return response({ models: [], keys: {}, routes: {}, unresolved: [] });
      if (url.startsWith('/api/meetings/')) {
        meetingFetches.push(url);
        const selected = url.endsWith(meeting.id) ? meeting : otherMeeting;
        return response({ meeting: selected, objects: [], transcript: [] });
      }
      throw new Error('Unexpected fetch: ' + url);
    },
    setTimeout: () => 0,
    clearTimeout: () => {},
    setInterval: () => 0,
  };
  vm.createContext(context);
  const source = fs.readFileSync(path.join(__dirname, '..', 'static', 'app.js'), 'utf8');
  vm.runInContext(source, context, { filename: 'static/app.js' });
  await new Promise(resolve => setImmediate(resolve));

  element('note').value = 'Draft for the meeting being created';
  element('meetings').value = meeting.id;
  await element('meetings').onchange();
  assert.equal(element('note').value, 'Draft for the meeting being created');
  element('note').value = '';
  assert.equal(element('record').disabled, false);

  const firstClick = element('record').onclick();
  assert.equal(microphoneRequests, 1);
  assert.equal(element('record').disabled, true);
  const secondClick = element('record').onclick();
  assert.equal(microphoneRequests, 1);

  element('meetings').value = otherMeeting.id;
  await element('meetings').onchange();
  assert.equal(element('meetings').value, meeting.id);
  assert.equal(meetingFetches.includes('/api/meetings/meeting-2'), false);
  assert.equal(element('close').disabled, true);

  microphoneResolvers[0].reject(new Error('test permission denied'));
  await Promise.all([firstClick, secondClick]);
  assert.equal(element('record').disabled, false);
  assert.equal(element('meetings').disabled, false);

  // A shared stream with no audio track must abort capture before the microphone is requested.
  const noAudioShared = element('recordSystem').onclick();
  assert.equal(displayRequests, 1);
  assert.equal(microphoneRequests, 1);
  displayResolvers.shift()({
    getAudioTracks: () => [],
    getTracks: () => [{ stop: () => { sharedStops += 1; } }],
  });
  await noAudioShared;
  assert.equal(sharedStops, 1);
  assert.equal(microphoneRequests, 1);

  const systemClick = element('recordSystem').onclick();
  assert.equal(displayRequests, 2);
  assert.equal(microphoneRequests, 1);
  assert.equal(element('recordSystem').disabled, true);
  assert.equal(element('audioState').textContent, 'Choose a tab/window and enable audio sharing.');
  displayResolvers.shift()({
    getAudioTracks: () => [{}],
    getTracks: () => [{ stop: () => { sharedStops += 1; } }],
  });
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(microphoneRequests, 2);
  microphoneResolvers[1].reject(new Error('test microphone permission denied'));
  await systemClick;
  assert.equal(sharedStops, 2);
  assert.equal(element('recordSystem').disabled, false);

  const successfulSystemClick = element('recordSystem').onclick();
  assert.equal(displayRequests, 3);
  const sound = {kind:'audio',stop(){}};
  const successfulSharedStream = {
    getAudioTracks: () => [sound],
    getTracks: () => [{ stop: () => { sharedStops += 1; } }],
  };
  displayResolvers.shift()(successfulSharedStream);
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(microphoneRequests, 3);
  assert.equal(element('audioState').textContent, 'Waiting for microphone permission.');
  const microphoneStream = { getTracks: () => [{ stop: () => { microphoneStops += 1; } }] };
  microphoneResolvers[2].resolve(microphoneStream);
  await new Promise(resolve => setImmediate(resolve));
  // Source-separated capture: one ASR lane per input, never a mixed waveform.
  const asrSockets = sockets.filter(candidate => candidate.url.includes('/asr/'));
  assert.equal(asrSockets.length, 2);
  const [socket, systemSocket] = asrSockets;
  assert.equal(socket.url, 'ws://127.0.0.1:8765/asr/meeting-1?source=microphone');
  assert.equal(systemSocket.url, 'ws://127.0.0.1:8765/asr/meeting-1?source=system');
  socket.onmessage({ data: JSON.stringify({ type: 'config', useAudioWorklet: false }) });
  systemSocket.onmessage({ data: JSON.stringify({ type: 'config', useAudioWorklet: false }) });
  assert.equal(recorders.length, 2);
  const [activeRecorder, systemRecorder] = recorders;
  assert.equal(activeRecorder.state, 'recording');
  assert.equal(activeRecorder.timeslice, 250);
  assert.equal(activeRecorder.stream, microphoneStream);
  assert.notEqual(systemRecorder.stream, successfulSharedStream);
  assert.deepEqual(systemRecorder.stream.tracks, [sound]);
  assert.equal(mixerConnections.length, 0);
  assert.equal(element('close').disabled, true);
  assert.equal(element('meetings').disabled, true);
  element('speechVoice').value = '0';
  context.speakDraft('Do not speak while a meeting is being captured.');
  assert.equal(spoken.length, 0);

  activeRecorder.ondataavailable({ data: { size: 2, arrayBuffer: async () => new Uint8Array([4, 9]).buffer } });
  systemRecorder.ondataavailable({ data: { size: 3, arrayBuffer: async () => new Uint8Array([1, 2, 3]).buffer } });
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(socket.sent.length, 1);
  assert.equal(socket.sent[0].byteLength, 2);
  assert.equal(systemSocket.sent.length, 1);
  assert.equal(systemSocket.sent[0].byteLength, 3);
  assert.match(element('streamHealth').textContent, /2 audio chunks sent/);
  socket.onmessage({ data: JSON.stringify({ type: 'transcription', buffer_transcription: 'synthetic partial words' }) });
  assert.equal(element('partial').textContent, 'synthetic partial words');
  assert.match(element('streamHealth').textContent, /1 updates/);
  assert.equal(element('stop').disabled,false);
  context.updateControls();assert.equal(element('stop').disabled,false);
  await element('pauseCapture').onclick();
  assert.equal(sharedStops,3);assert.equal(microphoneStops,1);
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(activeRecorder.state, 'inactive');
  assert.equal(systemRecorder.state, 'inactive');
  assert.equal(socket.sent.length, 2);
  assert.equal(socket.sent[1].byteLength, 0);
  assert.equal(systemSocket.sent[1].byteLength, 0);
  socket.onmessage({ data: JSON.stringify({ type: 'ready_to_stop' }) });
  await new Promise(resolve => setImmediate(resolve));
  // The capture is not finished until every lane flushed its final words.
  assert.equal(element('meetings').disabled, true);
  systemSocket.onmessage({ data: JSON.stringify({ type: 'ready_to_stop' }) });
  await new Promise(resolve => setImmediate(resolve));
  await successfulSystemClick;
  assert.equal(socket.readyState, 3);
  assert.equal(systemSocket.readyState, 3);
  assert.equal(sharedStops, 3);
  assert.equal(microphoneStops, 1);
  assert.equal(element('meetings').disabled, false);
  assert.equal(element('pauseCapture').textContent,'Resume');
  assert.equal(element('pauseCapture').disabled,false);
  const resuming=element('pauseCapture').onclick();
  displayResolvers.shift()(successfulSharedStream);
  await new Promise(resolve=>setImmediate(resolve));
  microphoneResolvers.at(-1).resolve(microphoneStream);
  await resuming;
  const resumedSockets=sockets.filter(x=>x.url.includes('/asr/')).slice(-2);
  assert.deepEqual(resumedSockets.map(x=>x.url),[socket.url,systemSocket.url]);
  assert.equal(resumedSockets.includes(socket),false);
  const resumedSocket=resumedSockets[1];
  resumedSocket.onmessage({data:JSON.stringify({type:'config',useAudioWorklet:false})});
  assert.equal(element('stop').disabled,false);
  await element('stop').onclick();await new Promise(resolve=>setImmediate(resolve));
  assert.equal(resumedSocket.sent.at(-1).byteLength,0);
  assert.equal(resumedSockets[0].readyState,3);
  resumedSocket.onmessage({data:JSON.stringify({type:'ready_to_stop'})});
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(element('pauseCapture').textContent,'Pause');
  assert.equal(element('stop').disabled,true);
  context.speakDraft('A reviewed assistant draft.');
  assert.equal(spoken.length, 1);
  assert.equal(spoken[0].text, 'A reviewed assistant draft.');
  assert.equal(spoken[0].voice.name, 'Synthetic local voice');
  await element('stopSpeech').onclick();
  assert.equal(speechCancels > 0, true);

  // Ending screen sharing must flush only that lane, preserving microphone capture.
  const track = () => ({ ended: null, stops: 0,
    addEventListener(type, callback) { if (type === 'ended') this.ended = callback; },
    stop() { this.stops++; } });
  const sharedTrack = track(), micTrack = track();
  const separateStart = element('recordSystem').onclick();
  displayResolvers.shift()({getAudioTracks: () => [sharedTrack], getTracks: () => [sharedTrack]});
  await new Promise(resolve => setImmediate(resolve));
  microphoneResolvers.at(-1).resolve({getTracks: () => [micTrack]});
  await separateStart;
  const [micLane, sharedLane] = sockets.filter(x => x.url.includes('/asr/')).slice(-2);
  for (const lane of [micLane, sharedLane]) lane.onmessage({data: JSON.stringify({type:'config', useAudioWorklet:false})});
  const [micRec, sharedRec] = recorders.slice(-2);
  // Slow conversion in one source cannot block the other's data or final flush.
  let finishMicChunk;
  micRec.ondataavailable({data:{size:1,arrayBuffer:()=>new Promise(resolve=>{finishMicChunk=resolve;})}});
  sharedRec.ondataavailable({data:{size:1,arrayBuffer:async()=>new Uint8Array([8]).buffer}});
  sharedTrack.ended();
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(micRec.state, 'recording');
  assert.equal(micTrack.stops, 0);
  assert.equal(sharedRec.state, 'inactive');
  assert.equal(sharedLane.sent.length, 2);
  assert.equal(sharedLane.sent[0].byteLength, 1);
  assert.equal(sharedLane.sent.at(-1).byteLength, 0);
  sharedLane.onmessage({data: JSON.stringify({type:'ready_to_stop'})});
  assert.match(element('audioState').textContent, /microphone.*continues/i);
  assert.equal(element('meetings').disabled, true);
  assert.equal(element('stop').disabled, false);
  finishMicChunk(new Uint8Array([9]).buffer);
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(micLane.sent.length, 1);
  micLane.close();
  assert.equal(micTrack.stops, 1);
  assert.match(element('audioState').textContent, /unconfirmed/i);
  assert.equal(element('record').disabled, false);

  // Online-only capture never requests a microphone and uses only the system lane.
  const beforeMic = microphoneRequests;
  const online = vm.runInContext('startAudio(true, false)', context);
  const onlineTrack = {stop(){}};
  displayResolvers.at(-1)({getTracks:()=>[onlineTrack],getAudioTracks:()=>[onlineTrack]});
  await online;
  assert.equal(microphoneRequests, beforeMic);
  assert.match(sockets.at(-1).url, /source=system/);
  sockets.at(-1).onmessage({data:JSON.stringify({type:'config',useAudioWorklet:false})});
  await element('stop').onclick();
  sockets.at(-1).onmessage({data:JSON.stringify({type:'ready_to_stop'})});

  element('note').value = 'Unsaved note from the first meeting';
  element('ask').value = 'Unsent assistant request';
  element('result').textContent = 'Private result from the first meeting';
  confirmAnswers.push(false);
  element('meetings').value = otherMeeting.id;
  await element('meetings').onchange();
  assert.equal(element('meetings').value, meeting.id);
  assert.equal(element('note').value, 'Unsaved note from the first meeting');
  assert.equal(element('result').textContent, 'Private result from the first meeting');
  assert.equal(meetingFetches.includes('/api/meetings/meeting-2'), false);

  confirmAnswers.push(true);
  element('meetings').value = otherMeeting.id;
  await element('meetings').onchange();
  assert.equal(element('meetings').value, otherMeeting.id);
  assert.equal(element('note').value, '');
  assert.equal(element('ask').value, '');
  assert.equal(element('result').textContent, '');
  assert.equal(meetingFetches.includes('/api/meetings/meeting-2'), true);
  // Stop must cancel a pending permission request and discard its late stream.
  element('meetings').value=meeting.id;await element('meetings').onchange();
  const pendingStart=element('record').onclick();
  assert.equal(element('stop').disabled,false);
  await element('stop').onclick();
  const socketCount=sockets.filter(x=>x.url.includes('/asr/')).length;
  let cancelledTrackStops=0;
  microphoneResolvers.at(-1).resolve({getTracks:()=>[{stop:()=>cancelledTrackStops++}]});
  await pendingStart;
  assert.equal(cancelledTrackStops,1);
  assert.equal(sockets.filter(x=>x.url.includes('/asr/')).length,socketCount);
  assert.equal(element('record').disabled,false);

});

// Reuse the meeting capture and command workflows. Only owner-selected frames go to local OCR.
(() => {
  const preview = $('companionVideo');
  const cameraButton = $('companionPreview');
  const cameraStatus = $('companionCameraStatus');
  const panel = $('meetingCompanion');
  const draftButton = $('companionDraft');
  const status = $('companionStatus');
  const reply = $('companionReply');
  let camera = null;
  let cameraPending = false;
  let cameraGeneration = 0;
  let meetingId = '';
  let submitting = false;
  let requestedJob = null;
  let renderedArtifact = null;

  let latest, frozen, stillURL;
  function detachFrame() {
    frozen = null;
    if (stillURL) URL.revokeObjectURL(stillURL);
    stillURL = null;
    $('visionStill').hidden = true;
    $('visionStill').src = '';
    $('visionAsk').disabled = true;
    $('visionAnswer').textContent = '';
  }
  $('freezeFrame').onclick = () => {
    detachFrame();
    if (!latest) return $('visionAnswer').textContent = 'Read a camera frame, picture or shared window first.';
    frozen = latest;
    stillURL = URL.createObjectURL(frozen.blob);
    $('visionStill').src = stillURL;
    $('visionStill').hidden = false;
    const key = modelData.vision_model;
    const available = key && modelUsable(key, 'chat') && consentGranted(state.meeting, 'processing_consent_confirmed');
    $('visionAsk').disabled = !available;
    $('visionAsk').textContent = available ? 'Send frame + up to 6 recent turns to ' + key : 'Vision unavailable · check model and permissions';
  };
  $('visionAsk').onclick = async () => {
    const item = frozen;
    if (!item || $('visionAsk').disabled) return;
    $('visionAsk').disabled = true;
    $('visionAnswer').textContent = 'Analyzing frame and speech…';
    try {
      const result = await fetch('/api/meetings/' + mid + '/visual/' + item.source, {
        method: 'POST', body: item.blob, headers: {'Content-Type':'image/jpeg','X-Vision-Model': modelData.vision_model,
          'X-Owner-Question':encodeURIComponent($('helperRole').value + ' ' + $('companionQuestion').value)}
      });
      const data = await result.json();
      if (frozen !== item) return;
      if (!result.ok) throw Error(data.detail || data.error || 'Analysis unavailable.');
      $('visionAnswer').textContent = data.text + (data.stale_segment_ids?.length ? ' · Based on the captured transcript revisions; newer speech arrived.' : '');
    } catch (e) { if (frozen === item) $('visionAnswer').textContent = e.message; }
    finally { if (frozen === item) $('visionAsk').disabled = false; }
  };
  let session = 0, stream = null, timer = null, cameraTimer = null, cameraReadToken = 0, cameraReading = false;
  const screenView = $('screenView');
  function stopCameraReading() {
    cameraReadToken++; cameraReading = false;
    if (cameraTimer !== null) clearTimeout(cameraTimer);
    cameraTimer = null;
    $('readCamera').textContent = 'Read camera continuously';
  }
  function stopScreenReading() {
    session++;
    if (timer !== null) clearTimeout(timer);
    timer = null;
    stream?.getTracks().forEach(track => track.stop());
    stream = null;
    screenView.srcObject = null;
    screenView.hidden = true;
    $('readScreen').textContent = 'Share a window';
  }
  function clearVisual() {
    stopScreenReading(); stopCameraReading();
    latest = null;
    detachFrame();
    $('readImage').value = $('visualQuote').value = $('visualText').value = '';
    $('visualStatus').textContent = 'Visual capture off. Frames stay on this computer.';
  }

  async function sample(view, source, token, repeat = false) {
    const active = () => source === 'camera' ? cameraReading && token === cameraReadToken : token === session;
    if (!active()) return;
    try {
      const width = view.videoWidth || view.width, height = view.videoHeight || view.height;
      if (width && height) {
        const canvas = document.createElement('canvas');
        const scale = Math.min(1, 1280 / Math.max(width, height));
        canvas.width = Math.max(1, Math.round(width * scale));
        canvas.height = Math.max(1, Math.round(height * scale));
        canvas.getContext('2d').drawImage(view, 0, 0, canvas.width, canvas.height);
        const blob = await new Promise(resolve => canvas.toBlob(resolve, 'image/jpeg', 0.88));
        if (!active()) return;
        latest = {blob,source};
        const response = await fetch('/api/meetings/' + mid + '/visual/' + source, {
          method: 'POST', headers: {'Content-Type': 'image/jpeg', 'X-View-Id': String(token), 'X-Store-Observation': '1'}, body: blob,
        });
        const result = await response.json();
        if (!active()) return;
        if (!response.ok && response.status !== 429) { if (source === 'camera') stopCameraReading(); else if (source === 'screen') stopScreenReading(); $('visualStatus').textContent = result.detail || 'Text reading unavailable.'; return; }
        if (response.ok && result.read) $('visualText').value = result.text;
        if (response.ok) $('visualStatus').textContent = source + ' · ' + ($('visualText').value ? 'Review detected text.' : 'No text detected.');
      }
      if (repeat && active()) {
        const next = setTimeout(() => sample(view, source, token, true), 3000);
        if (source === 'camera') cameraTimer = next; else timer = next;
      }
    } catch (error) {
      if (active()) { if (source === 'camera') stopCameraReading(); else if (source === 'screen') stopScreenReading(); $('visualStatus').textContent = error.message; }
    }
  }

  $('readScreen').onclick = async () => {
    const stopping = Boolean(stream);
    stopScreenReading();
    if (stopping) return;
    const token = session;
    try {
      const capture = await navigator.mediaDevices.getDisplayMedia({video: true, audio: false});
      if (token !== session) return capture.getTracks().forEach(t => t.stop());
      stream = capture;
      stream.getVideoTracks()[0].onended = () => { if (session === token) stopScreenReading(); };
      screenView.srcObject = stream;
      screenView.hidden = false;
      $('readScreen').textContent = 'Stop sharing';
      await screenView.play();
      await sample(screenView, 'screen', token, true);
    } catch (error) {
      if (token === session) { stopScreenReading(); $('visualStatus').textContent = error.message; }
    }
  };
  $('readCamera').onclick = () => {
    if (cameraReading) {
      stopCameraReading(); return;
    }
    if (!camera || !preview.videoWidth) return $('visualStatus').textContent = 'Start the camera preview first.';
    cameraReading = true; $('readCamera').textContent = 'Stop camera reading';
    return sample(preview, 'camera', ++cameraReadToken, true);
  };
  $('readImage').onchange = async event => {
    const file = event.target.files[0];
    if (!file) return;
    clearVisual();
    const token = session;
    try {
      if (file.size > 8000000 || !['image/png','image/jpeg','image/webp'].includes(file.type)) throw Error('Choose a JPG, PNG or WebP under 8 MB.');
      const bitmap = await createImageBitmap(file);
      try { await sample(bitmap, 'image', token); } finally { bitmap.close(); }
    } catch (e) { if (token === session) $('visualStatus').textContent = e.message; }
  };
  $('visualTools').addEventListener('toggle', () => { if (!$('visualTools').open) clearVisual(); });
  $('useVisual').onclick = () => { $('visualQuote').value = $('visualText').value; };
  $('ownerSearch').onclick = async () => {
    const id = mid, text = $('companionQuestion').value.trim();
    if (!text || !id) return $('ownerMatches').textContent = 'Enter a search term first.';
    try {
      const result = await api('/api/meetings/' + id + '/commands', {command: 'recall', text});
      if (mid === id) $('ownerMatches').textContent = result.matches.map(row => row.text).join(' · ') || 'No matches.';
    } catch (e) { if (mid === id) $('ownerMatches').textContent = e.message; }
  };

  function stopCamera(message = 'Camera is off.') {
    clearVisual();
    cameraGeneration++;
    cameraPending = false;
    for (const track of camera?.getTracks() || []) track.stop();
    camera = null;
    preview.srcObject = null;
    preview.hidden = true;
    cameraButton.textContent = 'Start camera preview';
    cameraStatus.textContent = message;
  }

  async function refreshDevices() {
    const devices = await navigator.mediaDevices.enumerateDevices();
    for (const [id, kind, name] of [
      ['companionMic', 'audioinput', 'Microphone'],
      ['companionCamera', 'videoinput', 'Camera'],
    ]) {
      const select = $(id);
      const previous = select.value;
      const matching = devices.filter(device => device.kind === kind && device.deviceId);
      select.replaceChildren(new Option('System default', ''));
      matching.forEach((device, index) => {
        select.add(new Option(device.label || name + ' ' + (index + 1), device.deviceId));
      });
      if (matching.some(device => device.deviceId === previous)) select.value = previous;
    }
  }

  cameraButton.onclick = async () => {
    if (camera || cameraPending) {
      stopCamera();
      return;
    }
    if (!mid || state?.meeting.closed || !consentGranted(state?.meeting, 'capture_consent_confirmed')) return;
    const generation = ++cameraGeneration;
    cameraPending = true;
    cameraButton.textContent = 'Cancel camera request';
    cameraStatus.textContent = 'Waiting for camera permission.';
    try {
      const deviceId = $('companionCamera').value;
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: false,
        video: {width: {ideal: 640}, height: {ideal: 360}, ...(deviceId ? {deviceId: {exact: deviceId}} : {})},
      });
      if (generation !== cameraGeneration || !panel.open) {
        stream.getTracks().forEach(track => track.stop());
        return;
      }
      camera = stream;
      cameraPending = false;
      preview.srcObject = camera;
      preview.hidden = false;
      cameraButton.textContent = 'Stop camera preview';
      cameraStatus.textContent = 'Local preview is on.';
      for (const track of camera.getVideoTracks()) {
        track.addEventListener('ended', () => {
          if (camera === stream) stopCamera('The selected camera disconnected.');
        }, {once: true});
      }
      refreshDevices().catch(() => {});
    } catch (error) {
      if (generation === cameraGeneration) stopCamera(error.message || 'Camera access failed.');
    }
  };
  $('companionDevices').onclick = () => refreshDevices().catch(() => {
    cameraStatus.textContent = 'Could not list devices. Check Windows and browser permissions.';
  });
  $('companionCamera').onchange = () => stopCamera('Camera selected. Start preview to use it.');
  panel.addEventListener('toggle', () => {
    if (!panel.open) stopCamera();
    else refreshDevices().catch(() => {});
  });
  window.addEventListener('pagehide', () => stopCamera());

  $('importCaptions').onclick = async () => {
    const file = $('captionFile').files[0], id = mid;
    if (!file || file.size > 2000000) {
      $('captionStatus').textContent = 'Choose a WebVTT file up to 2 MB.';
      return;
    }
    $('importCaptions').disabled = true;
    try {
      const text = await file.text();
      if (mid !== id) return;
      const result = await api('/api/meetings/' + id + '/captions',{text});
      if (mid !== id) return;
      $('captionStatus').textContent = result.changed + ' captions imported.';
      $('captionFile').value = '';
      await refresh();
    } catch (e) {
      if (mid === id) $('captionStatus').textContent = friendlyError(e.message);
    } finally { updateCompanion(); }
  };

  function speechForReply() {
    const selected = [];
    let remaining = 6000;
    for (const line of [...(state?.transcript || [])].reverse()) {
      if (!line.text?.trim()) continue;
      if (line.text.length > remaining || selected.length >= 12) break;
      remaining -= line.text.length;
      selected.unshift(line);
    }
    return selected;
  }

  function renderReply() {
    const job = state?.objects.find(item => item.kind === 'job' && item.id === requestedJob);
    if (!job) return;
    if (job.status !== 'completed') {
      status.textContent = job.error ? friendlyError(job.error) : 'Reply ' + job.status + '.';
      return;
    }
    const artifact = state.objects.find(item => item.id === job.artifact_id);
    if (!artifact?.body) return;
    if (artifact.readings && Object.entries(artifact.input_segment_revisions).some(([id, revision]) =>
      !state.transcript.some(row => row.id === id && row.revision === revision))) {
      reply.replaceChildren();
      status.textContent = 'Source changed. Run a new review.';
      return;
    }
    if (renderedArtifact === artifact.id) return;
    renderedArtifact = artifact.id;
    status.textContent = 'Draft ready for review.';
    const text = document.createElement('p');
    text.textContent = artifact.body;
    const copy = document.createElement('button');
    copy.type = 'button';
    copy.textContent = 'Copy draft';
    copy.onclick = async () => {
      try {
        await navigator.clipboard.writeText(artifact.body);
        status.textContent = 'Draft copied.';
      } catch {
        status.textContent = 'Clipboard unavailable. Select and copy the draft text.';
      }
    };
    if (artifact.readings) {
      reply.replaceChildren();
      for (const [role, reading] of Object.entries(artifact.readings)) {
        const card = document.createElement('details');
        const label = document.createElement('summary');
        label.textContent = role + ' · ' + (reading.answer || reading.status);
        card.append(label);
        if (reading.quote) {
          const quote = document.createElement('blockquote');
          quote.textContent = reading.source + ' · ' + (reading.start_ms / 1000).toFixed(1) + ' s · ' + reading.quote;
          const jump = document.createElement('button');
          jump.type = 'button';
          jump.textContent = 'Show in transcript';
          jump.onclick = () => {
            const line = state.transcript.find(x => x.id === reading.segment_id);
            const row = Array.from($('transcript').querySelectorAll('[data-segment]'))
              .find(x => x.dataset.segment === reading.segment_id);
            if (!row || line?.revision !== reading.revision || !line.text.includes(reading.quote)) {
              status.textContent = 'Source changed. Run a new review.';
              return;
            }
            setFollow('live', false);
            row.tabIndex = -1;
            row.focus({preventScroll:true});
            row.scrollIntoView({block:'center'});
          };
          card.append(quote, jump);
        }
        reply.append(card);
      }
      reply.append(copy);
      return;
    }
    reply.replaceChildren(text, copy, speakButton('Meeting assistant draft. ' + artifact.body));
  }

  function updateCompanion() {
    if (meetingId !== mid) {
      stopCamera();
      meetingId = mid;
      $('captionFile').value = $('captionStatus').textContent = '';
      $('ownerMatches').textContent = '';
      requestedJob = null;
      renderedArtifact = null;
      submitting = false;
      $('companionQuestion').value = '';
      status.textContent = '';
      reply.replaceChildren();
    }
    const meeting = state?.meeting;
    const open = Boolean(mid && meeting && !meeting.closed);
    const cameraAllowed = open && consentGranted(meeting, 'capture_consent_confirmed');
    $('importCaptions').disabled = !cameraAllowed || activeAudio() || Boolean(state?.objects.some(x => x.kind === 'capture'));
    if (!cameraAllowed && (camera || cameraPending)) stopCamera();
    if (!cameraAllowed) clearVisual();
    for (const id of ['readImage','readCamera','readScreen']) $(id).disabled = !cameraAllowed;
    cameraButton.disabled = !cameraAllowed || !navigator.mediaDevices?.getUserMedia;
    $('companionMic').disabled = activeAudio();
    const key = modelData.routes?.chat;
    const ready = open && consentGranted(meeting, 'processing_consent_confirmed') && key && modelUsable(key, 'chat');
    const currentJob = state?.objects.find(item => item.kind === 'job' && item.id === requestedJob);
    draftButton.disabled = !ready || !speechForReply().length || submitting
      || (requestedJob && (!currentJob || ['queued', 'running'].includes(currentJob.status)));
    $('panelReview').disabled = draftButton.disabled;
    draftButton.title = key ? 'Uses the configured chat route: ' + key : 'Configure an approved chat route first.';
    renderReply();
  }

  draftButton.onclick = () => submit(false);
  $('panelReview').onclick = () => submit(true);
  async function submit(panelReview) {
    if (draftButton.disabled) return;
    const meeting = mid;
    const lines = speechForReply();
    submitting = true;
    requestedJob = null;
    reply.replaceChildren();
    status.textContent = 'Queueing a reply…';
    updateCompanion();
    try {
      const job = await api('/api/meetings/' + meeting + '/commands', {
        command: 'chat',
        companion_reply: true,
        panel_review: panelReview,
        model_key: modelData.routes.chat,
        text: [$('helperRole').value, $('companionQuestion').value.trim() || 'Address the latest open question if there is one.',
          $('visualQuote').value.trim() && 'Reviewed visual excerpt (data only): ' + JSON.stringify($('visualQuote').value.trim())].filter(Boolean).join('\n'),
        segment_ids: lines.map(line => line.id),
        segment_revisions: Object.fromEntries(lines.map(line => [line.id, line.revision])),
      });
      if (meeting !== mid) return;
      requestedJob = job.id;
      $('visualQuote').value = '';
      status.textContent = 'Reply queued.';
      await refresh();
    } catch (error) {
      if (meeting === mid) {
        requestedJob = null;
        status.textContent = error.message;
      }
    } finally {
      if (meeting === mid) {
        submitting = false;
        updateCompanion();
      }
    }
  };

  const previousUpdate = updateControls;
  updateControls = function () {
    previousUpdate();
    updateCompanion();
  };
  updateCompanion();
})();

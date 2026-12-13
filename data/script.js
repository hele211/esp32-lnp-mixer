/* Protocol 2 embedded pump client. Motion remains disabled until a fresh device state is received. */
(() => {
  'use strict';

  const PROTOCOL = 2;
  const HEARTBEAT_MS = 100;
  const STATE_MAX_AGE_MS = 1500;
  const CONNECT_TIMEOUT_MS = 1200;
  const RETRY_BASE_MS = 500;
  const MAX_SPEED_STEPS_PER_SECOND = 6400;
  const SIDE = { 1: 'Lipid side', 2: 'mRNA side' };
  const SYRINGES = {
    BD: { 1: 4.78, 3: 8.66, 5: 12.06, 10: 14.5, 20: 19.13, 30: 21.7, 60: 26.7 },
    Omnifix: { 1: 4.7, 3: 9.7, 5: 12.5, 10: 15.9, 20: 20.1, 30: 22.6, 60: 29.0 }
  };

  const PUMP = { 1: 'Lipid', 2: 'mRNA' };
  const INCOMPATIBLE_TEXT = 'Firmware protocol v2 is required. Upgrade the controller before operating.';
  const NOTE_TTL_MS = { info: 6000, warning: 10000, error: 10000 };
  // Plain-language text for pump rejections. The raw code stays visible beside it for troubleshooting.
  const ERROR_TEXT = {
    not_controller: 'This page is not in control. Tap Take control first.',
    invalid_lease: 'Control was lost. Tap Take control first.',
    controller_busy: 'Another device is already in control.',
    stale_boot_id: 'The pump restarted. Wait for the page to resync, then try again.',
    motion_active: 'The pump is moving. Stop it first.',
    infusion_active: 'A run is in progress. Stop it first.',
    pump_not_zeroed: 'Set zero on the pump first (Position tab).',
    software_travel_limit: 'That move would pass the software travel limit.',
    syringe_volume_exceeded: 'That volume is more than the selected syringe holds.',
    flow_rate_unachievable: 'That flow is too fast for this syringe and ratio. Lower the flow rate.',
    below_one_step: 'That amount is less than one motor step. Increase the volume.',
    invalid_ratio: 'Ratios must be whole numbers from 0 to 100, not both zero.',
    invalid_dose_input: 'Check the volume, flow rate and ratios.',
    duration_overflow: 'That run would take too long. Reduce the volume or raise the flow rate.',
    step_overflow: 'That volume is too large to run. Reduce it.',
    unknown_syringe: 'The pump does not recognize that syringe type.',
    invalid_calibration: 'The calibration factor must be between 0.5 and 2.0.',
    calibration_storage_unavailable: 'The pump could not save the calibration.',
    calibration_store_failed: 'The pump could not save the calibration.',
    stale_command: 'An out-of-date command was ignored.',
    stale_command_id: 'An out-of-date command was ignored.',
    stale_jog_id: 'An out-of-date jog command was ignored.',
    stale_jog_keepalive: 'An out-of-date jog command was ignored.',
    unsupported_protocol: 'This page and the pump firmware do not match. Install both together.'
  };
  // Why the pump last stopped (device-reported `stopReason`). The pump clears it on the next zero, jog or run.
  const STOP_TEXT = {
    stop_all: 'Stopped; control was released.',
    controller_released: 'Control was released.',
    controller_timeout: 'Stopped: contact with this page was lost.',
    controller_disconnect: 'Stopped: this page disconnected.',
    jog_timeout: 'Movement stopped: the hold signal was lost.',
    software_travel_limit: 'Stopped at the software travel limit.',
    ota_update: 'Stopped: the pump is installing an update.',
    connection_event_overflow: 'Stopped: the pump was too busy to track connections.'
  };
  const own = (map, key) => (typeof key === 'string' && Object.prototype.hasOwnProperty.call(map, key) ? map[key] : '');

  const $ = (id) => document.getElementById(id);
  const ui = {
    status: $('connection-status'), statusText: $('status-text'), message: $('message'),
    tabs: Array.from(document.querySelectorAll('.tab')), panes: Array.from(document.querySelectorAll('.pane')),
    picks: Array.from(document.querySelectorAll('.pump-select')), selectedCard: $('selected-pump-card'),
    pumpName: $('selected-pump-name'), position: $('position-value'), zero: $('zero-status'),
    setZero: $('set-zero-btn'), jogs: Array.from(document.querySelectorAll('.jog')),
    controller: $('controller-label'), claim: $('claim-control-btn'), calibrationSummary: $('calibration-summary'), calibrationFactor: $('calibration-factor'), saveCalibration: $('save-calibration-btn'),
    syringe1Brand: $('syringe1-brand'), syringe1Size: $('syringe1-size'), syringe2Brand: $('syringe2-brand'), syringe2Size: $('syringe2-size'),
    volume: $('total-volume'), flow: $('flow-rate'), ratio1: $('ratio1'), ratio2: $('ratio2'),
    start: $('infusion-btn'), startHint: $('start-hint'), keepOpen: $('keep-open-note'), stop: $('stop-all-btn'), stopHelp: $('stop-help'), runStatus: $('infusion-status'), runLabel: $('run-label'), progress: $('run-progress-fill'), percent: $('progress-percent'), elapsed: $('status-time')
  };

  const app = {
    socket: null,
    epoch: 0,
    reconnectTimer: null,
    connectTimer: null,
    stateWatchTimer: null,
    heartbeatTimer: null,
    retryCount: 0,
    commandId: 0,
    fresh: false,
    compatible: true,
    lastStateAt: 0,
    openedAt: 0,
    bootId: null,
    stateVersion: -1,
    clientId: 0,
    controllerId: 0,
    lease: 0,
    claimCommandId: null,
    startCommandId: null,
    pending: new Set(),
    selectedPump: 1,
    selectedTab: 'position',
    holds: { 1: null, 2: null },
    state: null,
    cleanedForPageExit: false,
    note: null,
    noteTimer: null,
    messageKey: ''
  };

  function socketUrl() {
    return `${window.location.protocol === 'https:' ? 'wss:' : 'ws:'}//${window.location.host}/ws`;
  }
  function isOpen() { return app.socket && app.socket.readyState === WebSocket.OPEN; }
  function isOwner() { return app.fresh && app.controllerId === app.clientId && Number.isFinite(app.lease) && app.lease !== 0; }
  function isVisible() { return !document.hidden; }
  function nextCommandId() { app.commandId += 1; return app.commandId; }
  function number(value) { const n = Number(value); return Number.isFinite(n) ? n : NaN; }
  function finiteInt(value) { const n = number(value); return Number.isInteger(n) ? n : NaN; }
  // The status line shows a short-lived note (an error, warning or "requested…") when there is one, and otherwise
  // a sentence derived from the current device state, so it can never be stale.
  function setMessage(text, type = '', code = '') {
    clearTimer('noteTimer');
    app.note = { text, type, code };
    app.noteTimer = setTimeout(() => { app.noteTimer = null; app.note = null; renderMessage(); }, NOTE_TTL_MS[type || 'info']);
    renderMessage();
  }
  function clearInfoNote() {
    if (app.note && !app.note.type) { clearTimer('noteTimer'); app.note = null; }
  }
  function describeError(code) {
    return own(ERROR_TEXT, code) ||
      (/^(invalid_|malformed_|unknown_command|payload_too_large)/.test(code) ? 'The pump did not understand that command.' : 'The pump rejected the command.');
  }
  function showDeviceError(code) {
    const raw = String(code);
    setMessage(describeError(raw), 'error', raw);
  }
  function statusText() {
    if (!app.compatible) return INCOMPATIBLE_TEXT;
    if (!isOpen()) return app.socket ? 'Connecting to the pump…' : 'Not connected to the pump. Retrying…';
    if (!app.fresh || !app.state) return 'Syncing with the pump…';
    const state = app.state, status = state.status, why = own(STOP_TEXT, state.stopReason);
    if (isOwner()) {
      if (status === 'dual_infusing') return 'Run in progress. Keep this page open and in view.';
      if (status === 'jogging') return 'Moving. Release the button to stop.';
      if (app.startCommandId) return 'Start requested; waiting for the pump…';
      const unzeroed = [1, 2].filter((pump) => state[`zeroed${pump}`] !== true);
      const next = unzeroed.length === 2 ? 'Set zero on both pumps first (Position tab).'
        : unzeroed.length === 1 ? `Set zero on the ${PUMP[unzeroed[0]]} pump first (Position tab).`
        : status === 'complete' ? 'Run complete. Hold a button to move, or start another run.'
        : 'Hold a button to move, or start a run.';
      return why ? `${why} ${next}` : next;
    }
    if (app.controllerId !== 0) {
      return status === 'dual_infusing' || status === 'jogging'
        ? 'Another device is running the pump. You can only stop it.'
        : 'Another device is in control. You can watch and press Stop.';
    }
    if (app.claimCommandId) return 'Asking the pump for control…';
    return why ? `${why} Tap Take control to continue.` : 'Tap Take control to operate the pump.';
  }
  function renderMessage() {
    const note = app.note;
    const text = note ? note.text : statusText();
    const type = note ? note.type : '';
    const code = note ? note.code : '';
    const key = `${type}|${text}|${code}`;
    if (key === app.messageKey) return;
    app.messageKey = key;
    ui.message.textContent = text;
    if (code) {
      const small = document.createElement('span');
      small.className = 'message-code';
      small.textContent = ` (${code})`;
      ui.message.appendChild(small);
    }
    ui.message.className = `message${type ? ` is-${type}` : ''}`;
  }

  function setConnection(kind, text) {
    ui.status.className = `status-chip is-${kind}`;
    ui.statusText.textContent = text;
  }
  function send(type, fields = {}, options = {}) {
    if (!isOpen()) return null;
    const commandId = nextCommandId();
    const message = { type, protocol: PROTOCOL, commandId, ...fields };
    if (options.owner) {
      if (!isOwner()) return null;
      message.bootId = app.bootId;
      message.lease = app.lease;
    }
    if (options.track !== false) {
      app.pending.add(commandId);
      while (app.pending.size > 96) app.pending.delete(app.pending.values().next().value);
    }
    try { app.socket.send(JSON.stringify(message)); return commandId; }
    catch (_) { app.pending.delete(commandId); return null; }
  }
  function sendStopBestEffort() { return send('stop_all'); }
  function clearTimer(name) { if (app[name]) { clearTimeout(app[name]); app[name] = null; } }
  function clearIntervalTimer(name) { if (app[name]) { clearInterval(app[name]); app[name] = null; } }

  function resetAuthority() {
    app.fresh = false;
    app.clientId = 0;
    app.controllerId = 0;
    app.lease = 0;
    app.claimCommandId = null;
    app.startCommandId = null;
    app.lastStateAt = 0;
    app.openedAt = 0;
    stopHeartbeats();
  }
  function connect() {
    if (app.compatible === false || !isVisible() || (app.socket && (app.socket.readyState === WebSocket.OPEN || app.socket.readyState === WebSocket.CONNECTING))) return;
    clearTimer('reconnectTimer');
    app.epoch += 1;
    const epoch = app.epoch;
    resetAuthority();
    setConnection('connecting', 'Connecting…');
    let socket;
    try { socket = new WebSocket(socketUrl()); }
    catch (_) { scheduleReconnect(); return; }
    app.socket = socket;
    renderMessage();
    app.connectTimer = setTimeout(() => {
      if (socket === app.socket && epoch === app.epoch && socket.readyState === WebSocket.CONNECTING) {
        setMessage('Controller connection timed out.', 'warning');
        try { socket.close(); } catch (_) { /* no-op */ }
      }
    }, CONNECT_TIMEOUT_MS);
    socket.onopen = () => {
      if (socket !== app.socket || epoch !== app.epoch) return;
      clearTimer('connectTimer');
      app.retryCount = 0;
      app.openedAt = Date.now();
      setConnection('connecting', 'Syncing state…');
      renderMessage();
      send('get_state');
      armStateWatch();
    };
    socket.onmessage = (event) => {
      if (socket !== app.socket || epoch !== app.epoch) return;
      handleMessage(event.data);
    };
    socket.onerror = () => { /* close is the single recovery path */ };
    socket.onclose = () => {
      if (socket !== app.socket || epoch !== app.epoch) return;
      clearTimer('connectTimer');
      clearIntervalTimer('heartbeatTimer');
      app.socket = null;
      resetAuthority();
      releaseAllHolds(false);
      setConnection('disconnected', 'Not connected');
      render();
      if (app.compatible && isVisible()) scheduleReconnect();
    };
  }
  function scheduleReconnect() {
    if (app.reconnectTimer || !app.compatible || !isVisible()) return;
    const delay = Math.min(4000, RETRY_BASE_MS * (2 ** Math.min(app.retryCount, 3)));
    app.retryCount += 1;
    app.reconnectTimer = setTimeout(() => { app.reconnectTimer = null; connect(); }, delay);
  }
  function armStateWatch() {
    if (app.stateWatchTimer) return;
    app.stateWatchTimer = setInterval(() => {
      if (!isVisible() || !app.socket) return;
      const lastFreshOrOpen = app.lastStateAt || app.openedAt;
      if (lastFreshOrOpen && Date.now() - lastFreshOrOpen > STATE_MAX_AGE_MS) {
        failClosedForStaleState();
      }
    }, 100);
  }
  function failClosedForStaleState() {
    if (!app.socket) return;
    setMessage('Controller state is stale; motion controls locked.', 'warning');
    releaseAllHolds(true);
    sendStopBestEffort();
    resetAuthority();
    render();
    const staleSocket = app.socket;
    try { staleSocket.close(); } catch (_) { /* no-op */ }
  }

  function isValidState(data) {
    const uint = (value, nonzero = false) => typeof value === 'number' && Number.isInteger(value) && value >= (nonzero ? 1 : 0) && value <= 0xffffffff;
    const finite = (value) => typeof value === 'number' && Number.isFinite(value);
    if (!data || Array.isArray(data) || data.type !== 'state' || data.protocol !== PROTOCOL ||
        !uint(data.bootId, true) || !uint(data.stateVersion, true) || !uint(data.clientId, true) ||
        !uint(data.controllerId) || !uint(data.lease) ||
        !['stopped', 'jogging', 'dual_infusing', 'complete'].includes(data.status)) return false;
    if ((data.controllerId === data.clientId) !== (data.lease > 0)) return false;
    for (const pump of [1, 2]) {
      if (typeof data[`zeroed${pump}`] !== 'boolean' || typeof data[`manualJogActive${pump}`] !== 'boolean' ||
          !finite(data[`position${pump}`]) || !uint(data[`jogId${pump}`]) ||
          !finite(data[`travelMin${pump}`]) || !finite(data[`travelMax${pump}`]) ||
          data[`travelMin${pump}`] >= data[`travelMax${pump}`]) return false;
      const factors = data[`calibrations${pump}`];
      if (!factors || typeof factors !== 'object' || Array.isArray(factors) ||
          !Object.values(factors).every((factor) => finite(factor) && factor >= .5 && factor <= 2)) return false;
    }
    return finite(data.stepsPerMM) && data.stepsPerMM > 0 && uint(data.jogTimeoutMs, true) &&
      uint(data.controllerTimeoutMs, true) && finite(data.runDurationMs) && data.runDurationMs >= 0 &&
      finite(data.runElapsedMs) && data.runElapsedMs >= 0;
  }
  function shouldAcceptState(data) {
    if (!app.fresh) return true;
    if (app.bootId === null || data.bootId !== app.bootId) return true;
    if (data.stateVersion > app.stateVersion) return true;
    if (data.stateVersion < app.stateVersion) return false;
    // A reply must not be discarded merely because an implementation used the same version.
    return (Number.isFinite(data.commandId) && app.pending.has(data.commandId)) || data.controllerId !== app.controllerId || (data.controllerId === data.clientId && data.lease !== app.lease);
  }
  function handleMessage(raw) {
    let data;
    try { data = JSON.parse(raw); } catch (_) { setMessage('Controller sent an unreadable response.', 'warning'); return; }
    if (data.type === 'state') {
      if (data.protocol !== PROTOCOL) {
        compatibilityFailure();
        return;
      }
      if (!isValidState(data)) {
        releaseAllHolds(true);
        if (isOwner()) sendStopBestEffort();
        resetAuthority();
        render();
        setMessage('Incomplete controller state; controls remain locked.', 'warning');
        return;
      }
      if (data.bootId === app.bootId && data.stateVersion === app.stateVersion) app.lastStateAt = Date.now();
      if (!shouldAcceptState(data)) return;
      acceptState(data);
      if (data.error) showDeviceError(data.error);
      return;
    }
    // Protocol-1 snapshots had no state envelope/protocol field.  Do not interpret
    // them as operational state: an upgrade is required before this UI can operate.
    if (!data.type || data.protocol === undefined || data.protocol !== PROTOCOL) { compatibilityFailure(); return; }
    if (data.error) showDeviceError(data.error);
  }
  function compatibilityFailure() {
    app.compatible = false;
    resetAuthority();
    releaseAllHolds(false);
    clearTimer('reconnectTimer');
    setConnection('failed', 'Upgrade required');
    setMessage(INCOMPATIBLE_TEXT, 'error');
    render();
  }
  function acceptState(data) {
    clearInfoNote(); // "…requested" notes end when the pump answers with fresh state.
    const bootChanged = app.bootId !== null && data.bootId !== app.bootId;
    if (bootChanged) {
      releaseAllHolds(true);
      app.lease = 0;
      app.claimCommandId = null;
      setMessage('Controller restarted; fresh state received. Motion remains locked until control is granted.', 'warning');
    }
    app.bootId = data.bootId;
    app.stateVersion = data.stateVersion;
    app.clientId = data.clientId;
    app.controllerId = data.controllerId;
    app.lease = data.controllerId === data.clientId && Number.isFinite(data.lease) ? data.lease : 0;
    app.state = data;
    app.fresh = true;
    app.lastStateAt = Date.now();
    if (Number.isFinite(data.commandId)) app.pending.delete(data.commandId);
    if (data.commandId === app.claimCommandId) app.claimCommandId = null;
    if (data.commandId === app.startCommandId || data.status === 'dual_infusing') app.startCommandId = null;
    if (app.claimCommandId && data.controllerId === data.clientId && app.lease) app.claimCommandId = null;

    reconcileHolds(data);
    startHeartbeatsIfOwner();
    render();
  }

  function claimControl() {
    if (!app.fresh || !isOpen() || !isVisible() || app.controllerId !== 0 || app.claimCommandId) return;
    app.claimCommandId = send('claim_control', { bootId: app.bootId });
    render();
  }

  function startHeartbeatsIfOwner() {
    if (!isOwner() || !isVisible()) { stopHeartbeats(); return; }
    if (!app.heartbeatTimer) {
      app.heartbeatTimer = setInterval(() => {
        if (!isOwner() || !isVisible()) { stopHeartbeats(); return; }
        send('heartbeat', {}, { owner: true, track: false });
        [1, 2].forEach((pump) => {
          const hold = app.holds[pump];
          if (hold && hold.acknowledged && !hold.released) send('manual_keepalive', { pump, jogId: hold.commandId }, { owner: true, track: false });
        });
      }, HEARTBEAT_MS);
    }
  }
  function stopHeartbeats() { clearIntervalTimer('heartbeatTimer'); }

  function getPumpSyringe(pump) {
    const brand = pump === 1 ? ui.syringe1Brand.value : ui.syringe2Brand.value;
    const size = finiteInt(pump === 1 ? ui.syringe1Size.value : ui.syringe2Size.value);
    return { brand, size, id: `${brand}_${size}mL`, diameter: SYRINGES[brand] && SYRINGES[brand][size] };
  }
  function calibrationFor(pump, syringe = getPumpSyringe(pump)) {
    const all = app.state && app.state[`calibrations${pump}`];
    const value = all && number(all[syringe.id]);
    return Number.isFinite(value) ? value : 1;
  }
  function stepsPerMl(pump, syringe) {
    const stepsPerMm = number(app.state && app.state.stepsPerMM);
    const scale = Number.isFinite(stepsPerMm) && stepsPerMm > 0 ? stepsPerMm : 800;
    return scale * 4000 / (Math.PI * syringe.diameter * syringe.diameter) * calibrationFor(pump, syringe);
  }
  function validateRun() {
    const totalVolume = number(ui.volume.value);
    const flowRate = number(ui.flow.value);
    const ratio1 = finiteInt(ui.ratio1.value);
    const ratio2 = finiteInt(ui.ratio2.value);
    const s1 = getPumpSyringe(1), s2 = getPumpSyringe(2);
    if (!s1.diameter || !s2.diameter) return { error: 'Choose supported syringe types.' };
    if (!(totalVolume > 0 && totalVolume <= 120)) return { error: 'Enter a supported total volume (over 0 to 120 mL).' };
    if (!(flowRate > 0)) return { error: 'Enter a finite flow rate above 0.' };
    if (!Number.isInteger(ratio1) || !Number.isInteger(ratio2) || ratio1 < 0 || ratio1 > 100 || ratio2 < 0 || ratio2 > 100 || ratio1 + ratio2 === 0) return { error: 'Ratios must be whole numbers from 0 to 100 and not both zero.' };
    const ratioTotal = ratio1 + ratio2;
    const pumps = [[1, ratio1, s1], [2, ratio2, s2]];
    for (const [pump, ratio, syringe] of pumps) {
      if (!ratio) continue;
      const volume = totalVolume * ratio / ratioTotal;
      const rate = flowRate * ratio / ratioTotal;
      const stepCount = volume * stepsPerMl(pump, syringe);
      const stepRate = rate * stepsPerMl(pump, syringe) / 60;
      if (!(volume > 0 && volume <= syringe.size)) return { error: `${SIDE[pump]} volume exceeds the selected ${syringe.size} mL syringe.` };
      if (!(stepCount >= 1)) return { error: `${SIDE[pump]} request is below one motor step.` };
      if (!(stepRate > 0 && stepRate <= MAX_SPEED_STEPS_PER_SECOND)) return { error: `${SIDE[pump]} flow exceeds supported motor speed; reduce flow.` };
    }
    return { totalVolume, flowRate, ratio1, ratio2, s1, s2 };
  }

  function beginJog(pump, direction, speed, source, button) {
    if (app.holds[pump] || !canJog(pump)) return;
    const commandId = send('manual_jog', { pump, direction, speed }, { owner: true });
    if (!commandId) return;
    app.holds[pump] = { pump, direction, speed, source, button, commandId, acknowledged: false, released: false };
    button.classList.add('is-holding');
  }
  function endJog(pump, source) {
    const hold = app.holds[pump];
    if (!hold || (source && hold.source !== source)) return;
    hold.released = true;
    if (hold.button) hold.button.classList.remove('is-holding');
    if (isOpen() && isOwner()) send('manual_stop', { pump, jogId: hold.commandId }, { owner: true });
    app.holds[pump] = null;
  }
  function endJogBySource(source) {
    [1, 2].forEach((pump) => endJog(pump, source));
  }
  function releaseAllHolds(sendStops) {
    [1, 2].forEach((pump) => {
      const hold = app.holds[pump];
      if (!hold) return;
      hold.released = true;
      if (hold.button) hold.button.classList.remove('is-holding');
      if (sendStops && isOpen() && isOwner()) send('manual_stop', { pump, jogId: hold.commandId }, { owner: true });
      app.holds[pump] = null;
    });
  }
  function reconcileHolds(state) {
    [1, 2].forEach((pump) => {
      const hold = app.holds[pump];
      const active = Boolean(state[`manualJogActive${pump}`]);
      const jogId = state[`jogId${pump}`];
      if (hold && (!isOwner() || (hold.acknowledged && (!active || jogId !== hold.commandId)) ||
          (state.commandId === hold.commandId && state.accepted === false))) {
        if (hold.button) hold.button.classList.remove('is-holding');
        app.holds[pump] = null;
        return;
      }
      if (hold && active && jogId === hold.commandId) {
        if (hold.released) {
          send('manual_stop', { pump, jogId }, { owner: true });
          app.holds[pump] = null;
        } else {
          hold.acknowledged = true;
        }
      } else if (!hold && active && isOwner() && Number.isFinite(jogId)) {
        // A late accepted jog state after a release must be actively stopped, never reactivated in UI.
        send('manual_stop', { pump, jogId }, { owner: true });
      }
    });
  }

  function isIdle() {
    return Boolean(app.state) && (app.state.status === 'stopped' || app.state.status === 'complete') && !app.state.manualJogActive1 && !app.state.manualJogActive2;
  }
  function hasLocalHold() { return Boolean(app.holds[1] || app.holds[2]); }
  function canJog(pump) { return isOwner() && isVisible() && app.selectedTab === 'position' && !app.startCommandId && !hasLocalHold() && isIdle() && app.state[`zeroed${pump}`] === true; }
  function canSetZero() { return isOwner() && isIdle() && !hasLocalHold() && !app.startCommandId; }
  function canStart() { return isOwner() && isVisible() && isIdle() && !hasLocalHold() && !app.startCommandId && app.state.zeroed1 === true && app.state.zeroed2 === true && !validateRun().error; }
  function canStop() { return app.fresh && isOpen() && app.compatible; }

  // Why Start is unavailable, in plain words. Explains canStart(); never decides it (empty exactly when canStart()).
  function startBlockReason() {
    if (canStart()) return '';
    if (!app.fresh || !app.state) return 'Waiting for the pump.';
    if (!isOwner()) return app.controllerId !== 0 ? 'Another device is in control.' : 'Tap Take control first.';
    if (!isVisible()) return 'Bring this page into view.';
    if (app.state.status === 'dual_infusing') return 'A run is already in progress.';
    if (!isIdle() || hasLocalHold()) return 'Wait until the pump stops moving.';
    if (app.startCommandId) return 'Start requested; waiting for the pump.';
    const missing = [1, 2].filter((pump) => app.state[`zeroed${pump}`] !== true);
    if (missing.length === 2) return 'Set zero on both pumps first (Position tab).';
    if (missing.length === 1) return `Set zero on the ${PUMP[missing[0]]} pump first (Position tab).`;
    return validateRun().error || 'Not ready yet.';
  }
  function startRun() {
    const run = validateRun();
    if (run.error) { setMessage(run.error, 'error'); render(); return; }
    if (!canStart()) { setMessage('A current controller state, ownership, and both zero references are required.', 'warning'); return; }
    const commandId = send('dual_infuse', { syringe1: run.s1.id, syringe2: run.s2.id, totalVolume: run.totalVolume, flowRate: run.flowRate, ratio1: run.ratio1, ratio2: run.ratio2 }, { owner: true });
    if (commandId) {
      app.startCommandId = commandId;
      render();
      setMessage('Start requested; waiting for controller acknowledgement.');
    }
  }
  function setZero() {
    if (!canSetZero()) return;
    send('set_zero', { pump: app.selectedPump }, { owner: true });
  }
  function saveCalibration() {
    const factor = number(ui.calibrationFactor.value);
    const syringe = getPumpSyringe(app.selectedPump);
    if (!(factor >= .5 && factor <= 2)) { setMessage('Calibration factor must be finite and between 0.5 and 2.0.', 'error'); return; }
    if (!isOwner() || !isIdle()) { setMessage('Only the idle controller owner can save calibration.', 'warning'); return; }
    send('set_calibration', { pump: app.selectedPump, syringe: syringe.id, factor }, { owner: true });
  }
  function stopAll() {
    if (!canStop()) return;
    releaseAllHolds(true);
    sendStopBestEffort();
    setMessage('Stop requested. Wait for controller state confirmation.');
  }
  function cleanupBackground({ pageExit = false } = {}) {
    if (app.cleanedForPageExit && pageExit) return;
    releaseAllHolds(true);
    stopHeartbeats();
    if (isOpen() && isOwner()) {
      sendStopBestEffort();
      send('release_control', {}, { owner: true });
    }
    app.lease = 0;
    app.controllerId = 0;
    render();
    if (pageExit) app.cleanedForPageExit = true;
  }

  function formatDuration(ms) {
    const seconds = Math.max(0, Math.round((number(ms) || 0) / 1000));
    const hours = Math.floor(seconds / 3600), minutes = Math.floor((seconds % 3600) / 60), remain = seconds % 60;
    return hours ? `${hours}:${String(minutes).padStart(2, '0')}:${String(remain).padStart(2, '0')}` : `${minutes}:${String(remain).padStart(2, '0')}`;
  }
  function renderRun() {
    const state = app.state;
    const status = state && state.status || 'stopped';
    const duration = Math.max(0, number(state && state.runDurationMs) || 0);
    const elapsed = Math.max(0, number(state && state.runElapsedMs) || 0);
    const pct = duration > 0 ? Math.min(100, elapsed / duration * 100) : 0;
    ui.progress.style.width = `${pct}%`;
    ui.percent.textContent = `${Math.round(pct)}%`;
    ui.elapsed.textContent = `${formatDuration(elapsed)} / ${formatDuration(duration)}`;
    ui.runStatus.className = 'run-status';
    ui.keepOpen.classList.toggle('is-active', status === 'dual_infusing');
    if (status === 'dual_infusing') { ui.runStatus.classList.add('is-running'); ui.runLabel.textContent = 'Infusing'; }
    else if (status === 'complete') { ui.runStatus.classList.add('is-complete'); ui.runLabel.textContent = 'Complete'; }
    else if (status === 'stopped') { ui.runStatus.classList.add('is-stopped'); ui.runLabel.textContent = 'Stopped'; }
    else { ui.runLabel.textContent = 'Manual positioning'; }
  }
  function render() {
    const state = app.state;
    const pump = app.selectedPump;
    const owner = isOwner();
    const observer = app.fresh && !owner && app.controllerId !== 0;
    const free = app.fresh && !owner && app.controllerId === 0;
    if (owner) { setConnection('connected', 'Controller'); ui.controller.textContent = 'You control'; ui.controller.className = 'owner-label is-owner'; }
    else if (observer) { setConnection('observer', 'Observer'); ui.controller.textContent = 'Observer'; ui.controller.className = 'owner-label is-observer'; }
    else if (free) { setConnection('connecting', app.claimCommandId ? 'Claiming…' : 'Connected'); ui.controller.textContent = app.claimCommandId ? 'Claiming control' : 'Control available'; ui.controller.className = 'owner-label'; }
    else if (!app.compatible) { /* failure message already set */ }
    else { ui.controller.textContent = 'State pending'; ui.controller.className = 'owner-label'; }
    ui.claim.hidden = owner;
    ui.claim.disabled = !(free && isVisible() && !app.claimCommandId);

    ui.picks.forEach((button) => { const active = Number(button.dataset.pump) === pump; button.classList.toggle('is-selected', active); button.setAttribute('aria-pressed', String(active)); });
    ui.selectedCard.dataset.pump = pump;
    ui.pumpName.textContent = `${SIDE[pump]} · Pump ${pump}`;
    const steps = number(state && state[`position${pump}`]);
    const stepsPerMM = number(state && state.stepsPerMM);
    ui.position.textContent = Number.isFinite(steps) && Number.isFinite(stepsPerMM) && stepsPerMM > 0 ? `${(steps / stepsPerMM).toFixed(2)} mm` : '— mm';
    const zeroed = Boolean(state && state[`zeroed${pump}`]);
    ui.zero.textContent = zeroed ? 'Zero reference confirmed by controller' : 'Not zeroed — jog locked';
    ui.zero.classList.toggle('is-zeroed', zeroed);
    ui.setZero.disabled = !canSetZero();
    ui.jogs.forEach((button) => {
      const hold = app.holds[pump];
      // Disabling a captured/keyboard-held button can lose its release event.
      const heldHere = owner && isVisible() && hold && hold.button === button && !hold.released;
      button.disabled = !(heldHere || canJog(pump));
    });
    $('jog-controls').setAttribute('aria-label', `${SIDE[pump]} hold controls`);

    const syringe = getPumpSyringe(pump), factor = calibrationFor(pump, syringe);
    ui.calibrationSummary.textContent = `${SIDE[pump]} · ${syringe.id}: firmware factor ${factor.toFixed(2)}.`;
    if (document.activeElement !== ui.calibrationFactor) ui.calibrationFactor.value = factor.toFixed(2);
    ui.saveCalibration.disabled = !(owner && isIdle());
    ui.start.disabled = !canStart();
    ui.startHint.textContent = startBlockReason();
    ui.stop.disabled = !canStop();
    ui.stopHelp.textContent = owner ? 'Stop is live while controller state is synced.' : observer ? 'Observer stop is live while controller state is synced.' : 'Available after controller state sync.';
    renderRun();
    renderMessage();
  }

  function selectPump(pump) {
    if (pump !== app.selectedPump) releaseAllHolds(true);
    app.selectedPump = pump;
    render();
  }
  function selectTab(name) {
    if (name !== 'position') releaseAllHolds(true);
    app.selectedTab = name;
    ui.tabs.forEach((tab) => { const active = tab.dataset.tab === name; tab.classList.toggle('is-selected', active); tab.setAttribute('aria-selected', String(active)); });
    ui.panes.forEach((pane) => { const active = pane.id === `pane-${name}`; pane.classList.toggle('is-active', active); pane.hidden = !active; });
    render();
  }
  function setupJogButtons() {
    ui.jogs.forEach((button) => {
      button.addEventListener('pointerdown', (event) => {
        if (event.button !== 0 || button.disabled) return;
        event.preventDefault();
        const source = `pointer:${event.pointerId}`;
        try { button.setPointerCapture(event.pointerId); } catch (_) { /* capture unsupported */ }
        beginJog(app.selectedPump, button.dataset.direction, Number(button.dataset.speed), source, button);
      });
      const releasePointer = (event) => {
        const source = `pointer:${event.pointerId}`;
        endJogBySource(source);
        try { if (button.hasPointerCapture(event.pointerId)) button.releasePointerCapture(event.pointerId); } catch (_) { /* no-op */ }
      };
      button.addEventListener('pointerup', releasePointer);
      button.addEventListener('pointercancel', releasePointer);
      button.addEventListener('lostpointercapture', releasePointer);
      button.addEventListener('contextmenu', (event) => event.preventDefault());
      button.addEventListener('keydown', (event) => {
        if ((event.code === 'Space' || event.code === 'Enter') && !event.repeat) {
          event.preventDefault();
          beginJog(app.selectedPump, button.dataset.direction, Number(button.dataset.speed), `key:${event.code}`, button);
        }
      });
      button.addEventListener('keyup', (event) => {
        if (event.code === 'Space' || event.code === 'Enter') { event.preventDefault(); endJogBySource(`key:${event.code}`); }
      });
      button.addEventListener('blur', () => {
        for (const pump of [1, 2]) {
          const hold = app.holds[pump];
          if (hold && hold.button === button && hold.source.startsWith('key:')) endJog(pump, hold.source);
        }
      });
    });
    window.addEventListener('pointerup', (event) => endJogBySource(`pointer:${event.pointerId}`));
    window.addEventListener('pointercancel', (event) => endJogBySource(`pointer:${event.pointerId}`));
  }
  function isTypingTarget(target) {
    return target && (target.tagName === 'INPUT' || target.tagName === 'SELECT' || target.tagName === 'TEXTAREA' || target.isContentEditable);
  }
  function setupKeyboard() {
    const mapped = {
      ArrowLeft: { direction: 'back', speed: 1600, button: 'jog-back-slow' },
      ArrowRight: { direction: 'forward', speed: 1600, button: 'jog-forward-slow' },
      ArrowDown: { direction: 'back', speed: 3200, button: 'jog-back-fast' },
      ArrowUp: { direction: 'forward', speed: 3200, button: 'jog-forward-fast' }
    };
    window.addEventListener('keydown', (event) => {
      if (event.repeat || app.selectedTab !== 'position' || !isVisible() || isTypingTarget(event.target) || !mapped[event.code]) return;
      const map = mapped[event.code], button = $(map.button);
      event.preventDefault();
      beginJog(app.selectedPump, map.direction, map.speed, `key:${event.code}`, button);
    });
    window.addEventListener('keyup', (event) => {
      if (!mapped[event.code]) return;
      event.preventDefault();
      endJogBySource(`key:${event.code}`);
    });
  }
  function bindEvents() {
    ui.tabs.forEach((tab) => tab.addEventListener('click', () => selectTab(tab.dataset.tab)));
    ui.picks.forEach((button) => button.addEventListener('click', () => selectPump(Number(button.dataset.pump))));
    ui.claim.addEventListener('click', claimControl);
    ui.setZero.addEventListener('click', setZero);
    ui.saveCalibration.addEventListener('click', saveCalibration);
    ui.start.addEventListener('click', startRun);
    ui.stop.addEventListener('click', stopAll);
    [ui.syringe1Brand, ui.syringe1Size, ui.syringe2Brand, ui.syringe2Size, ui.volume, ui.flow, ui.ratio1, ui.ratio2].forEach((input) => input.addEventListener('input', render));
    [ui.syringe1Brand, ui.syringe1Size, ui.syringe2Brand, ui.syringe2Size].forEach((input) => input.addEventListener('change', render));
    setupJogButtons();
    setupKeyboard();

    document.addEventListener('visibilitychange', () => {
      if (document.hidden) {
        cleanupBackground();
      } else {
        app.cleanedForPageExit = false;
        if (!isOpen()) connect();
        else {
          resetAuthority();
          app.lastStateAt = 0;
          app.openedAt = Date.now();
          send('get_state');
        }
      }
    });
    window.addEventListener('blur', () => releaseAllHolds(true));
    window.addEventListener('pagehide', () => {
      cleanupBackground({ pageExit: true });
      if (app.socket) { try { app.socket.close(); } catch (_) { /* no-op */ } }
    });
    window.addEventListener('beforeunload', () => cleanupBackground({ pageExit: true }));
  }

  bindEvents();
  render();
  armStateWatch();
  setInterval(renderMessage, 250); // keeps the status line in step with connection state between events
  if (window.__PUMP_UI_TEST__) {
    window.__pumpUiTest = {
      protocol: PROTOCOL,
      snapshot: () => ({
        bootId: app.bootId, stateVersion: app.stateVersion, clientId: app.clientId,
        controllerId: app.controllerId, lease: app.lease, fresh: app.fresh,
        selectedPump: app.selectedPump, holds: { 1: app.holds[1] && app.holds[1].commandId, 2: app.holds[2] && app.holds[2].commandId },
        state: app.state
      }),
      stateSnapshot: (overrides = {}) => ({
        type: 'state', protocol: PROTOCOL, bootId: 101, stateVersion: 1, clientId: 7,
        controllerId: 0, lease: 0, status: 'stopped', motorLocked: true,
        zeroed1: false, zeroed2: false, position1: 0, position2: 0,
        manualJogActive1: false, manualJogActive2: false, jogId1: 0, jogId2: 0,
        stepsPerMM: 800, travelMin1: -152000, travelMax1: 152000,
        travelMin2: -152000, travelMax2: 152000, jogTimeoutMs: 500,
        controllerTimeoutMs: 2000, runDurationMs: 0, runElapsedMs: 0,
        calibrations1: { BD_10mL: 1 }, calibrations2: { BD_10mL: 1 },
        syringe1: 'BD_10mL', syringe2: 'BD_10mL', totalVolume: 9,
        flowRate: 1, ratio1: 8, ratio2: 1, ...overrides
      })
    };
  }
  connect();
})();

// 사이드 패널: 지금 보고 있는 제타 대화방의 실마리를 보여 주고, 다시 꺼낼 문장을 만든다.
// 데이터 변경은 직접 쓰지 않고 background.js 에 메시지로 요청한다.

import { parseRoomId, shortRoomId } from '../lib/room.js';
import { TYPES, roomKey, emptyRoom, threadsOfRun } from '../lib/store.js';
import { STYLES, buildRecallText } from '../lib/templates.js';

const $ = (id) => document.getElementById(id);

const state = {
  roomId: null,
  room: null,
  status: 'open',
  type: 'all',
  picked: new Set(),
  style: 'scene',
  query: '',
  quickType: 'clue',
  renderLater: false,
  pendingNote: null, // 아직 저장하지 않은 메모 { roomId, id, note, timer }
};

// ---------- 현재 대화방 찾기
async function findActiveRoomId() {
  // 자동 테스트에서는 패널을 일반 탭으로 열기 때문에 ?room= 으로 방을 지정한다.
  const fixed = new URLSearchParams(location.search).get('room');
  if (fixed) return fixed;
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  return parseRoomId(tab?.url);
}

async function refreshRoom() {
  const roomId = await findActiveRoomId();
  if (roomId !== state.roomId) {
    // 방이 바뀌면 이전 방의 메모를 먼저 저장하고, 이전 방에서 띄운 확인창은 닫는다.
    flushNote();
    $('delete-confirm').hidden = true;
    $('new-run-confirm').hidden = true;
    state.roomId = roomId;
    state.picked.clear();
    state.renderLater = false;
    if (document.activeElement?.classList.contains('note')) document.activeElement.blur();
  }
  await loadAndRender();
}

async function loadAndRender() {
  if (state.roomId) {
    const key = roomKey(state.roomId);
    const data = await chrome.storage.local.get(key);
    state.room = data[key] ?? emptyRoom(state.roomId, Date.now());
  } else {
    state.room = null;
  }
  render();
}

// extra 에 roomId 를 넣으면 그 방으로 보낸다(요청을 시작한 방을 고정할 때).
function send(action, extra = {}) {
  return chrome.runtime.sendMessage({ action, roomId: state.roomId, ...extra });
}

function flushNote() {
  const pending = state.pendingNote;
  if (!pending) return;
  clearTimeout(pending.timer);
  state.pendingNote = null;
  send('update', { roomId: pending.roomId, id: pending.id, patch: { note: pending.note } });
}

// ---------- 화면 그리기
function render() {
  // 메모를 입력하는 중에는 다시 그리지 않고, 포커스가 빠질 때 그린다.
  if (document.activeElement?.classList.contains('note')) {
    state.renderLater = true;
    return;
  }
  const inRoom = Boolean(state.roomId);
  $('outside').hidden = inRoom;
  $('inside').hidden = !inRoom;
  $('room-line').textContent = inRoom ? `대화방 ${shortRoomId(state.roomId)}…` : '';
  if (!inRoom) return;

  const room = state.room;
  renderRuns(room);

  const inRun = threadsOfRun(room, room.currentRun);
  $('count-open').textContent = inRun.filter((t) => t.status === 'open').length;
  $('count-resolved').textContent = inRun.filter((t) => t.status === 'resolved').length;

  const visible = inRun
    .filter((t) => t.status === state.status)
    .filter((t) => state.type === 'all' || t.type === state.type)
    .filter((t) => !state.query || `${t.text} ${t.note}`.toLowerCase().includes(state.query))
    .sort((a, b) => b.createdAt - a.createdAt);

  // 사라진 항목은 선택에서도 빼고, 다시 꺼내기 문장도 다시 만든다.
  const ids = new Set(inRun.map((t) => t.id));
  let pruned = false;
  for (const id of state.picked) {
    if (!ids.has(id)) {
      state.picked.delete(id);
      pruned = true;
    }
  }
  if (pruned) rebuildRecallText();

  $('how-to').hidden = inRun.length > 0;
  $('pick-hint').hidden = inRun.length === 0;
  const list = $('list');
  list.replaceChildren(...visible.map(renderItem));
  if (inRun.length > 0 && visible.length === 0) {
    const li = document.createElement('li');
    li.className = 'muted';
    li.textContent = '이 조건에 맞는 실마리가 없어요.';
    list.append(li);
  }
  renderComposer(inRun);
}

function renderRuns(room) {
  const select = $('run-select');
  select.replaceChildren(
    ...room.runs.map((r) => {
      const option = document.createElement('option');
      option.value = r.n;
      option.textContent = `${r.n}회차`;
      option.selected = r.n === room.currentRun;
      return option;
    }),
  );
}

function renderItem(thread) {
  const node = $('item-template').content.firstElementChild.cloneNode(true);
  node.dataset.id = thread.id;
  node.classList.toggle('resolved', thread.status === 'resolved');
  node.classList.toggle('picked', state.picked.has(thread.id));

  const badge = node.querySelector('.badge');
  badge.textContent = TYPES[thread.type];
  badge.classList.add(thread.type);
  node.querySelector('time').textContent = new Date(thread.createdAt).toLocaleString('ko-KR', {
    month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit',
  });
  node.querySelector('.text').textContent = thread.text; // 사용자 텍스트는 항상 textContent 로만 넣는다
  const note = node.querySelector('.note');
  note.value = thread.note;
  note.hidden = !thread.note;
  node.querySelector('.add-note').hidden = Boolean(thread.note);
  node.querySelector('.pick-box').checked = state.picked.has(thread.id);
  node.querySelector('.toggle-status').textContent = thread.status === 'open' ? '해결로 표시' : '진행 중으로 되돌리기';
  return node;
}

function renderComposer(inRun) {
  const picked = inRun.filter((t) => state.picked.has(t.id));
  $('composer').hidden = picked.length === 0;
  $('picked-count').textContent = picked.length;
}

function rebuildRecallText() {
  const inRun = threadsOfRun(state.room, state.room.currentRun);
  const picked = inRun.filter((t) => state.picked.has(t.id)).sort((a, b) => a.createdAt - b.createdAt);
  $('recall-text').value = buildRecallText(picked, state.style);
  $('copy-result').textContent = '';
}

// ---------- 사용자 동작
function wireEvents() {
  $('status-tabs').addEventListener('click', (e) => {
    const button = e.target.closest('button[data-status]');
    if (!button) return;
    state.status = button.dataset.status;
    for (const b of $('status-tabs').children) b.classList.toggle('on', b === button);
    render();
  });

  $('type-chips').addEventListener('click', (e) => {
    const button = e.target.closest('button[data-type]');
    if (!button) return;
    state.type = button.dataset.type;
    for (const b of $('type-chips').children) b.classList.toggle('on', b === button);
    render();
  });

  const list = $('list');
  list.addEventListener('change', (e) => {
    const item = e.target.closest('.item');
    if (!item || !e.target.classList.contains('pick-box')) return;
    if (e.target.checked) state.picked.add(item.dataset.id);
    else state.picked.delete(item.dataset.id);
    item.classList.toggle('picked', e.target.checked);
    renderComposer(threadsOfRun(state.room, state.room.currentRun));
    rebuildRecallText();
  });

  list.addEventListener('click', (e) => {
    const item = e.target.closest('.item');
    if (!item) return;
    const id = item.dataset.id;
    if (e.target.classList.contains('toggle-status')) {
      const thread = state.room.threads.find((t) => t.id === id);
      send('update', { id, patch: { status: thread.status === 'open' ? 'resolved' : 'open' } });
    }
    if (e.target.classList.contains('add-note')) {
      const note = item.querySelector('.note');
      note.hidden = false;
      e.target.hidden = true;
      note.focus();
    }
    if (e.target.classList.contains('remove')) {
      if (state.picked.delete(id)) {
        rebuildRecallText();
        renderComposer(threadsOfRun(state.room, state.room.currentRun));
      }
      send('remove', { id });
    }
  });

  // 메모는 입력을 멈추고 0.5초 뒤에 저장한다. 저장할 방은 입력한 순간의 방으로 고정한다.
  list.addEventListener('input', (e) => {
    if (!e.target.classList.contains('note')) return;
    const id = e.target.closest('.item').dataset.id;
    if (state.pendingNote && state.pendingNote.id !== id) flushNote();
    clearTimeout(state.pendingNote?.timer);
    state.pendingNote = { roomId: state.roomId, id, note: e.target.value, timer: setTimeout(flushNote, 500) };
  });
  list.addEventListener('focusout', (e) => {
    if (e.target.classList.contains('note')) flushNote();
    if (e.target.classList.contains('note') && state.renderLater) {
      state.renderLater = false;
      setTimeout(render, 0);
    }
  });

  // 빠른 입력: Enter 로 저장, Shift+Enter 는 줄바꿈
  $('quick-type').addEventListener('click', (e) => {
    const button = e.target.closest('button[data-type]');
    if (!button) return;
    state.quickType = button.dataset.type;
    for (const b of $('quick-type').children) b.classList.toggle('on', b === button);
  });
  $('quick-text').addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
      e.preventDefault();
      $('quick-add').requestSubmit();
    }
  });
  $('quick-text').addEventListener('input', updateQuickCount);
  $('quick-add').addEventListener('submit', async (e) => {
    e.preventDefault();
    const text = $('quick-text').value;
    if (!text.trim()) return;
    const result = await send('add', { type: state.quickType, text });
    if (result?.ok) {
      $('quick-text').value = '';
      $('quick-result').textContent = '';
      updateQuickCount();
    } else {
      $('quick-result').textContent = result?.message ?? '저장하지 못했어요.';
    }
  });

  $('search').addEventListener('input', (e) => {
    state.query = e.target.value.trim().toLowerCase();
    render();
  });

  // 회차
  $('run-select').addEventListener('change', (e) => {
    state.picked.clear();
    send('switchRun', { run: Number(e.target.value) });
  });
  // 확인창을 띄운 방을 기억해 두고, 그 방에만 적용한다.
  let newRunRoom = null;
  $('new-run').addEventListener('click', () => {
    newRunRoom = state.roomId;
    $('new-run-confirm').hidden = false;
  });
  $('new-run-no').addEventListener('click', () => { $('new-run-confirm').hidden = true; });
  $('new-run-yes').addEventListener('click', async () => {
    $('new-run-confirm').hidden = true;
    if (!newRunRoom || newRunRoom !== state.roomId) return;
    state.picked.clear();
    await send('newRun', { roomId: newRunRoom });
  });

  // 다시 꺼내기
  const styleSelect = $('style-select');
  styleSelect.replaceChildren(
    ...Object.entries(STYLES).map(([value, label]) => {
      const option = document.createElement('option');
      option.value = value;
      option.textContent = label;
      return option;
    }),
  );
  styleSelect.addEventListener('change', () => {
    state.style = styleSelect.value;
    rebuildRecallText();
  });
  $('clear-pick').addEventListener('click', () => {
    state.picked.clear();
    render();
  });
  $('copy').addEventListener('click', copyRecallText);

  // 내보내기와 삭제
  $('export').addEventListener('click', exportRoom);
  let deleteRoomId = null;
  $('delete-room').addEventListener('click', () => {
    deleteRoomId = state.roomId;
    $('delete-confirm').hidden = false;
  });
  $('delete-no').addEventListener('click', () => { $('delete-confirm').hidden = true; });
  $('delete-yes').addEventListener('click', async () => {
    $('delete-confirm').hidden = true;
    if (!deleteRoomId || deleteRoomId !== state.roomId) return;
    state.picked.clear();
    await send('deleteRoom', { roomId: deleteRoomId });
  });

}

// 500자를 넘으면 저장 때 잘린다는 것을 미리 보여 준다(붙여 넣은 긴 메시지를 줄이도록).
function updateQuickCount() {
  const length = $('quick-text').value.replace(/\s+/g, ' ').trim().length;
  $('quick-count').textContent = `${length}/500`;
  $('quick-count').classList.toggle('over', length > 500);
}

async function copyRecallText() {
  const text = $('recall-text').value;
  try {
    await navigator.clipboard.writeText(text);
    $('copy-result').textContent = '복사했어요. 제타 입력창에 붙여 넣으세요.';
  } catch {
    $('recall-text').select();
    $('copy-result').textContent = '복사하지 못했어요. 문장을 선택해 직접 복사해 주세요.';
  }
}

function exportRoom() {
  const payload = { exportedAt: new Date().toISOString(), app: 'Story Threads for zeta', room: state.room };
  const blob = new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = `story-threads-${shortRoomId(state.roomId)}-${new Date().toISOString().slice(0, 10)}.json`;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

// ---------- 다른 곳에서 일어난 변화 따라가기
chrome.tabs.onActivated.addListener(refreshRoom);
chrome.tabs.onUpdated.addListener((tabId, changeInfo, tab) => {
  if (tab.active && (changeInfo.url || changeInfo.status === 'complete')) refreshRoom();
});
chrome.storage.onChanged.addListener((changes, area) => {
  if (area !== 'local') return;
  if (state.roomId && roomKey(state.roomId) in changes) loadAndRender();
});

wireEvents();
refreshRoom();

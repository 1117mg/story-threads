// 서비스 워커: 실마리 데이터의 유일한 쓰기 주체.
// 사이드 패널은 데이터를 바꿀 때 직접 storage 에 쓰지 않고 여기로 메시지를 보낸다.
// 여러 요청이 겹쳐도(연속 저장, 패널 두 개) 한 줄로 세워 처리하므로 기록이 덮어써지지 않는다.

import { cleanText } from './lib/text.js';
import {
  roomKey,
  emptyRoom,
  addThread,
  updateThread,
  removeThread,
  startNewRun,
  switchRun,
} from './lib/store.js';

chrome.runtime.onInstalled.addListener(() => {
  // 툴바 아이콘을 누르면 사이드 패널이 열리게 한다.
  chrome.sidePanel.setPanelBehavior({ openPanelOnActionClick: true });
});

// ---- 저장 작업 줄 세우기
let queue = Promise.resolve();
function exclusive(task) {
  const run = queue.then(task, task);
  queue = run.catch(() => {});
  return run;
}

async function loadRoom(roomId) {
  const key = roomKey(roomId);
  const data = await chrome.storage.local.get(key);
  return data[key] ?? emptyRoom(roomId, Date.now());
}

async function saveRoom(room) {
  await chrome.storage.local.set({ [roomKey(room.roomId)]: room });
}

const REASONS = {
  duplicate: '이미 이 회차에 저장된 실마리예요.',
  full: '이 대화방에는 실마리를 500개까지 저장할 수 있어요.',
  empty: '저장할 내용을 입력해 주세요.',
  'invalid-type': '유형을 다시 골라 주세요.',
};

// 메시지마다 방 데이터를 어떻게 바꿀지. { room, reason } 을 돌려준다.
const ACTIONS = {
  add: (room, msg, now) => {
    const result = addThread(room, { type: msg.type, text: cleanText(msg.text) }, now, crypto.randomUUID());
    return { room: result.room, reason: result.reason };
  },
  update: (room, msg, now) => ({ room: updateThread(room, msg.id, msg.patch ?? {}, now) }),
  remove: (room, msg, now) => ({ room: removeThread(room, msg.id, now) }),
  newRun: (room, msg, now) => ({ room: startNewRun(room, now) }),
  switchRun: (room, msg, now) => ({ room: switchRun(room, Number(msg.run), now) }),
};

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (sender.id !== chrome.runtime.id || !msg?.roomId) return false;

  if (msg.action === 'deleteRoom') {
    exclusive(() => chrome.storage.local.remove(roomKey(msg.roomId))).then(() => sendResponse({ ok: true }));
    return true;
  }

  const apply = ACTIONS[msg.action];
  if (!apply) return false;
  exclusive(async () => {
    const before = await loadRoom(msg.roomId);
    const { room, reason } = apply(before, msg, Date.now());
    if (reason) return { ok: false, message: REASONS[reason] ?? '저장하지 못했어요.' };
    if (room !== before) await saveRoom(room);
    return { ok: true };
  }).then(sendResponse, (error) => sendResponse({ ok: false, message: String(error) }));
  return true; // 비동기 응답
});

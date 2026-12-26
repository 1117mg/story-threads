// 서비스 워커: 우클릭 메뉴를 만들고, 모든 저장 작업을 한 줄로 세워 처리한다.
// 사이드 패널도 데이터를 바꿀 때는 여기로 메시지를 보낸다(쓰기 주체를 하나로 유지).

import { parseRoomId } from './lib/room.js';
import { cleanSelection } from './lib/text.js';
import {
  TYPES,
  roomKey,
  emptyRoom,
  addThread,
  updateThread,
  removeThread,
  startNewRun,
  switchRun,
} from './lib/store.js';

const MENU_ROOT = 'st-root';
// 채팅 본문은 frame.pingpong.ai iframe 안에 있으므로, 메뉴는 그 문서에서도 보여야 한다.
// documentUrlPatterns 는 메뉴 표시 범위만 정하며 호스트 권한을 주지 않는다.
const MENU_DOCUMENTS = ['https://zeta-ai.io/*', 'https://frame.pingpong.ai/*'];
const NOTICE_KEY = 'notice';

chrome.runtime.onInstalled.addListener(async () => {
  await chrome.contextMenus.removeAll();
  chrome.contextMenus.create({
    id: MENU_ROOT,
    title: 'Story Threads에 저장',
    contexts: ['selection'],
    documentUrlPatterns: MENU_DOCUMENTS,
  });
  for (const [type, label] of Object.entries(TYPES)) {
    chrome.contextMenus.create({
      id: `st-${type}`,
      parentId: MENU_ROOT,
      title: `${label}로 저장`,
      contexts: ['selection'],
      documentUrlPatterns: MENU_DOCUMENTS,
    });
  }
  await chrome.sidePanel.setPanelBehavior({ openPanelOnActionClick: true });
});

// ---- 저장 작업 줄 세우기: 연속 저장이나 패널 수정이 겹쳐도 덮어쓰지 않게 한다.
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

async function notify(message, tabId) {
  await chrome.storage.local.set({ [NOTICE_KEY]: { message, at: Date.now() } });
  if (tabId != null) {
    await chrome.action.setBadgeText({ tabId, text: '!' });
    setTimeout(() => chrome.action.setBadgeText({ tabId, text: '' }), 3000);
  }
}

const REASONS = {
  duplicate: '이미 이 회차에 저장된 실마리예요.',
  full: '이 대화방에는 실마리를 500개까지 저장할 수 있어요.',
  empty: '저장할 텍스트를 먼저 드래그해서 선택해 주세요.',
};

function handleMenuClick(info, tab) {
  const type = String(info.menuItemId).replace('st-', '');
  if (!TYPES[type]) return;

  // sidePanel.open 은 사용자 동작 직후에만 허용되므로 await 보다 먼저 부른다.
  if (tab?.id != null) chrome.sidePanel.open({ tabId: tab.id }).catch(() => {});

  // 메뉴를 누른 곳이 iframe 이어도 pageUrl 은 최상위 탭 주소다.
  const roomId = parseRoomId(info.pageUrl) ?? parseRoomId(tab?.url);
  if (!roomId) {
    notify('제타 대화방 화면에서만 저장할 수 있어요.', tab?.id);
    return;
  }

  const text = cleanSelection(info.selectionText);
  return exclusive(async () => {
    const room = await loadRoom(roomId);
    const result = addThread(room, { type, text }, Date.now(), crypto.randomUUID());
    if (!result.added) {
      await notify(REASONS[result.reason] ?? '저장하지 못했어요.', tab?.id);
      return;
    }
    await saveRoom(result.room);
    if (tab?.id != null) {
      await chrome.action.setBadgeText({ tabId: tab.id, text: '+1' });
      setTimeout(() => chrome.action.setBadgeText({ tabId: tab.id, text: '' }), 1500);
    }
  });
}

chrome.contextMenus.onClicked.addListener(handleMenuClick);

// ---- 사이드 패널에서 오는 수정 요청
const ACTIONS = {
  update: (room, msg, now) => updateThread(room, msg.id, msg.patch ?? {}, now),
  remove: (room, msg, now) => removeThread(room, msg.id, now),
  newRun: (room, msg, now) => startNewRun(room, now),
  switchRun: (room, msg, now) => switchRun(room, Number(msg.run), now),
};

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (sender.id !== chrome.runtime.id) return false;

  if (msg?.action === 'deleteRoom' && msg.roomId) {
    exclusive(() => chrome.storage.local.remove(roomKey(msg.roomId))).then(() => sendResponse({ ok: true }));
    return true;
  }

  // 패널의 빠른 입력: 우클릭 저장과 같은 규칙(공백 정리, 500자, 중복 방지)으로 추가한다.
  if (msg?.action === 'add' && msg.roomId) {
    exclusive(async () => {
      const room = await loadRoom(msg.roomId);
      const text = cleanSelection(msg.text);
      const result = addThread(room, { type: msg.type, text }, Date.now(), crypto.randomUUID());
      if (result.added) await saveRoom(result.room);
      return result.added ? { ok: true } : { ok: false, message: REASONS[result.reason] ?? '저장하지 못했어요.' };
    }).then(sendResponse, (error) => sendResponse({ ok: false, message: String(error) }));
    return true;
  }

  const apply = ACTIONS[msg?.action];
  if (!apply || !msg.roomId) return false;
  exclusive(async () => {
    const room = await loadRoom(msg.roomId);
    await saveRoom(apply(room, msg, Date.now()));
  }).then(
    () => sendResponse({ ok: true }),
    (error) => sendResponse({ ok: false, error: String(error) }),
  );
  return true; // 비동기 응답
});

// 자동 테스트(Playwright)는 브라우저의 우클릭 메뉴를 누를 수 없어서, 같은 함수를 직접 호출한다.
self.handleMenuClick = handleMenuClick;

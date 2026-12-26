// 대화방 하나의 실마리 데이터를 다루는 함수 모음.
// 앞부분은 chrome API를 쓰지 않는 순수 함수라 Node 테스트에서 그대로 검증한다.
// 저장 형식: chrome.storage.local 의 "room:<roomId>" 키 하나에 방 전체를 담는다.

export const TYPES = {
  clue: '단서',
  promise: '약속',
  event: '사건',
};

export const MAX_THREADS_PER_ROOM = 500;

export function roomKey(roomId) {
  return `room:${roomId}`;
}

export function emptyRoom(roomId, now) {
  return {
    version: 1,
    roomId,
    currentRun: 1,
    runs: [{ n: 1, startedAt: now }],
    threads: [],
    updatedAt: now,
  };
}

// 결과는 { room, added, reason } 형태. 저장하지 않은 경우 reason 에 이유를 담는다.
export function addThread(room, { type, text }, now, id) {
  if (!TYPES[type]) return { room, added: null, reason: 'invalid-type' };
  if (!text) return { room, added: null, reason: 'empty' };
  if (room.threads.length >= MAX_THREADS_PER_ROOM) return { room, added: null, reason: 'full' };

  const duplicate = room.threads.find(
    (t) => t.run === room.currentRun && t.type === type && t.text === text,
  );
  if (duplicate) return { room, added: null, reason: 'duplicate' };

  const thread = {
    id,
    run: room.currentRun,
    type,
    text,
    note: '',
    status: 'open',
    createdAt: now,
    updatedAt: now,
  };
  return {
    room: { ...room, threads: [...room.threads, thread], updatedAt: now },
    added: thread,
    reason: null,
  };
}

const EDITABLE = ['note', 'status', 'type'];

export function updateThread(room, id, patch, now) {
  const clean = {};
  for (const key of EDITABLE) {
    if (key in patch) clean[key] = patch[key];
  }
  if ('status' in clean && !['open', 'resolved'].includes(clean.status)) delete clean.status;
  if ('type' in clean && !TYPES[clean.type]) delete clean.type;
  if ('note' in clean) clean.note = String(clean.note).slice(0, 500);

  let found = false;
  const threads = room.threads.map((t) => {
    if (t.id !== id) return t;
    found = true;
    return { ...t, ...clean, updatedAt: now };
  });
  return found ? { ...room, threads, updatedAt: now } : room;
}

export function removeThread(room, id, now) {
  const threads = room.threads.filter((t) => t.id !== id);
  return threads.length === room.threads.length ? room : { ...room, threads, updatedAt: now };
}

// 대화방 주소만으로는 같은 방에서 이야기를 다시 시작했는지 알 수 없어서, 회차를 사용자가 직접 나눈다.
export function startNewRun(room, now) {
  const n = Math.max(...room.runs.map((r) => r.n)) + 1;
  return {
    ...room,
    currentRun: n,
    runs: [...room.runs, { n, startedAt: now }],
    updatedAt: now,
  };
}

export function switchRun(room, n, now) {
  if (!room.runs.some((r) => r.n === n)) return room;
  return { ...room, currentRun: n, updatedAt: now };
}

export function threadsOfRun(room, run) {
  return room.threads.filter((t) => t.run === run);
}

// 실행: node --test tests/unit
import test from 'node:test';
import assert from 'node:assert/strict';

import { parseRoomId } from '../../lib/room.js';
import { cleanSelection, MAX_TEXT_LENGTH } from '../../lib/text.js';
import {
  emptyRoom, addThread, updateThread, removeThread, startNewRun, switchRun, threadsOfRun, MAX_THREADS_PER_ROOM,
} from '../../lib/store.js';
import { buildRecallText } from '../../lib/templates.js';

const ROOM = '11111111-2222-3333-4444-555555555555';

test('parseRoomId: 제타 대화방 주소에서만 ID를 꺼낸다', () => {
  assert.equal(parseRoomId(`https://zeta-ai.io/ko/rooms/${ROOM}`), ROOM);
  assert.equal(parseRoomId(`https://zeta-ai.io/en/rooms/${ROOM}?tab=1#x`), ROOM);
  assert.equal(parseRoomId(`https://zeta-ai.io/rooms/${ROOM}`), ROOM);
  assert.equal(parseRoomId(`https://zeta-ai.io/ko/rooms/${ROOM}/bookmarks`), ROOM);
  assert.equal(parseRoomId(`https://zeta-ai.io/ko/plots/${ROOM}/profile`), null);
  assert.equal(parseRoomId(`https://frame.pingpong.ai/v3/index.html#run=${ROOM}`), null);
  assert.equal(parseRoomId(`https://evil.example/ko/rooms/${ROOM}`), null);
  assert.equal(parseRoomId(`http://zeta-ai.io/ko/rooms/${ROOM}`), null);
  assert.equal(parseRoomId('not a url'), null);
  assert.equal(parseRoomId(undefined), null);
});

test('cleanSelection: 공백을 정리하고 길이를 제한한다', () => {
  assert.equal(cleanSelection('  열쇠를\n\n  줍는다  '), '열쇠를 줍는다');
  assert.equal(cleanSelection(''), '');
  assert.equal(cleanSelection(null), '');
  const long = cleanSelection('가'.repeat(MAX_TEXT_LENGTH + 50));
  assert.equal(long.length, MAX_TEXT_LENGTH);
  assert.ok(long.endsWith('…'));
});

test('addThread: 현재 회차에 진행 중 상태로 추가한다', () => {
  const room = emptyRoom(ROOM, 1);
  const { room: next, added } = addThread(room, { type: 'clue', text: '푸른 열쇠' }, 2, 'a');
  assert.equal(next.threads.length, 1);
  assert.deepEqual(added, {
    id: 'a', run: 1, type: 'clue', text: '푸른 열쇠', note: '', status: 'open', createdAt: 2, updatedAt: 2,
  });
  assert.equal(room.threads.length, 0, '원본을 바꾸지 않는다');
});

test('addThread: 잘못된 입력과 같은 회차의 중복은 저장하지 않는다', () => {
  let room = emptyRoom(ROOM, 1);
  assert.equal(addThread(room, { type: 'weird', text: 'x' }, 2, 'a').reason, 'invalid-type');
  assert.equal(addThread(room, { type: 'clue', text: '' }, 2, 'a').reason, 'empty');
  room = addThread(room, { type: 'clue', text: '푸른 열쇠' }, 2, 'a').room;
  assert.equal(addThread(room, { type: 'clue', text: '푸른 열쇠' }, 3, 'b').reason, 'duplicate');
  // 유형이 다르거나 다른 회차면 같은 문장도 저장한다
  assert.ok(addThread(room, { type: 'event', text: '푸른 열쇠' }, 3, 'c').added);
  const run2 = startNewRun(room, 4);
  assert.ok(addThread(run2, { type: 'clue', text: '푸른 열쇠' }, 5, 'd').added);
});

test('addThread: 방마다 최대 개수를 넘기지 않는다', () => {
  const room = emptyRoom(ROOM, 1);
  room.threads = Array.from({ length: MAX_THREADS_PER_ROOM }, (_, i) => ({ id: `t${i}`, run: 1, type: 'clue', text: `${i}` }));
  assert.equal(addThread(room, { type: 'clue', text: 'new' }, 2, 'x').reason, 'full');
});

test('updateThread: 허용한 필드만 바꾼다', () => {
  let room = addThread(emptyRoom(ROOM, 1), { type: 'promise', text: '요리를 가르쳐 주기' }, 2, 'a').room;
  room = updateThread(room, 'a', { status: 'resolved', note: '7층에서 배움', run: 9, text: '조작' }, 3);
  const t = room.threads[0];
  assert.equal(t.status, 'resolved');
  assert.equal(t.note, '7층에서 배움');
  assert.equal(t.run, 1);
  assert.equal(t.text, '요리를 가르쳐 주기');
  assert.equal(t.updatedAt, 3);
  assert.equal(updateThread(room, 'a', { status: 'deleted' }, 4).threads[0].status, 'resolved');
  assert.equal(updateThread(room, 'missing', { note: 'x' }, 4), room);
});

test('removeThread / 회차 전환', () => {
  let room = emptyRoom(ROOM, 1);
  room = addThread(room, { type: 'clue', text: '1회차 단서' }, 2, 'a').room;
  room = startNewRun(room, 3);
  assert.equal(room.currentRun, 2);
  room = addThread(room, { type: 'clue', text: '2회차 단서' }, 4, 'b').room;
  assert.deepEqual(threadsOfRun(room, 1).map((t) => t.id), ['a']);
  assert.deepEqual(threadsOfRun(room, 2).map((t) => t.id), ['b']);
  assert.equal(switchRun(room, 1, 5).currentRun, 1);
  assert.equal(switchRun(room, 7, 5).currentRun, 2, '없는 회차로는 바꾸지 않는다');
  room = removeThread(room, 'a', 6);
  assert.equal(room.threads.length, 1);
});

test('buildRecallText: 유형과 형태에 맞는 문장을 줄마다 만든다', () => {
  const threads = [
    { type: 'clue', text: '별 모양 열쇠' },
    { type: 'promise', text: '요리를 가르쳐 주기' },
  ];
  assert.equal(
    buildRecallText(threads, 'scene'),
    '*지난번에 찾은 단서를 다시 꺼내 본다. "별 모양 열쇠"*\n*잊지 않고 있던 약속을 떠올린다. "요리를 가르쳐 주기"*',
  );
  assert.equal(buildRecallText([threads[1]], 'line'), '그때 약속한 거 아직 유효하지? "요리를 가르쳐 주기"');
  assert.equal(buildRecallText([{ type: 'event', text: '문양' }], 'note'), '(앞선 이야기 참고 - 사건: 문양)');
  assert.equal(buildRecallText([], 'scene'), '');
});

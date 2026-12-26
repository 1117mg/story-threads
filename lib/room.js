// 제타 주소에서 대화방 ID를 꺼낸다.
// 관찰한 형식: https://zeta-ai.io/ko/rooms/<uuid>  (언어 경로는 ko, en 등으로 바뀔 수 있음)
// 책갈피 화면 https://zeta-ai.io/ko/rooms/<uuid>/bookmarks 도 같은 방으로 본다.

const ROOM_PATH = /^\/(?:[a-z]{2}(?:-[A-Z]{2})?\/)?rooms\/([0-9a-f-]{36})(?:\/|$)/;

export function parseRoomId(url) {
  if (typeof url !== 'string') return null;
  let parsed;
  try {
    parsed = new URL(url);
  } catch {
    return null;
  }
  if (parsed.protocol !== 'https:' || parsed.hostname !== 'zeta-ai.io') return null;
  const match = parsed.pathname.match(ROOM_PATH);
  return match ? match[1] : null;
}

export function shortRoomId(roomId) {
  return roomId ? roomId.slice(0, 8) : '';
}

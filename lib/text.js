// 우클릭 메뉴로 받은 선택 텍스트를 저장하기 좋은 형태로 다듬는다.

export const MAX_TEXT_LENGTH = 500;

export function cleanSelection(raw) {
  if (typeof raw !== 'string') return '';
  const oneLine = raw.replace(/\s+/g, ' ').trim();
  if (oneLine.length <= MAX_TEXT_LENGTH) return oneLine;
  return oneLine.slice(0, MAX_TEXT_LENGTH - 1) + '…';
}

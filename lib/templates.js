// 고른 실마리를 다음 입력에 쓸 문장으로 바꾼다. AI 없이 고정 문장 틀만 쓴다.
// 제타 입력창에서 *별표*로 감싼 부분은 지문(행동·묘사)으로 표시된다.

import { TYPES } from './store.js';

export const STYLES = {
  scene: '장면으로 꺼내기',
  line: '대사로 꺼내기',
  note: '참고 메모로 꺼내기',
};

const SCENE = {
  clue: (t) => `*지난번에 찾은 단서를 다시 꺼내 본다. "${t}"*`,
  promise: (t) => `*잊지 않고 있던 약속을 떠올린다. "${t}"*`,
  event: (t) => `*아직 끝나지 않은 일이 마음에 걸린다. "${t}"*`,
};

const LINE = {
  clue: (t) => `그러고 보니, 아까 그거 기억나? "${t}"`,
  promise: (t) => `그때 약속한 거 아직 유효하지? "${t}"`,
  event: (t) => `그 일, 아직 끝난 거 아니잖아. "${t}"`,
};

const NOTE = (type, t) => `(앞선 이야기 참고 - ${TYPES[type]}: ${t})`;

export function buildRecallText(threads, style) {
  return threads
    .map((thread) => {
      if (style === 'line') return LINE[thread.type](thread.text);
      if (style === 'note') return NOTE(thread.type, thread.text);
      return SCENE[thread.type](thread.text);
    })
    .join('\n');
}

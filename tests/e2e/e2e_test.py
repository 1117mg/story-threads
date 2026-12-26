"""
확장 프로그램 E2E 테스트 (Playwright + Chrome for Testing).

- 실제 제타 대신 tests/e2e/mock 의 가상 페이지를 같은 주소(zeta-ai.io, frame.pingpong.ai)로 응답한다.
  확장 입장에서는 주소와 iframe 구조가 실제와 같다. 네트워크로 나가는 요청은 없다.
- 브라우저의 우클릭 메뉴는 자동화로 누를 수 없어서, 메뉴 클릭 때 Chrome 이 넘겨주는 값과 같은 형태로
  background.js 의 handleMenuClick 을 직접 호출한다. 실제 우클릭은 README 의 수동 테스트로 확인한다.

실행: python3 tests/e2e/e2e_test.py  (환경 변수 CHROME 으로 브라우저 경로 지정 가능)
"""
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
MOCK = Path(__file__).resolve().parent / "mock"
SHOTS = Path(os.environ.get("SHOTS", "/tmp/story-threads-shots"))
ROOM_A = "aaaaaaaa-1111-4111-8111-111111111111"
ROOM_B = "bbbbbbbb-2222-4222-8222-222222222222"
FRAME_URL = "https://frame.pingpong.ai/v3/index.html"

results = []


def check(name, condition, detail=""):
    results.append((name, bool(condition), detail))
    print(("PASS " if condition else "FAIL ") + name + (f" — {detail}" if detail and not condition else ""))


def route_mocks(context):
    def zeta(route):
        url = route.request.url
        if "/rooms/" in url:
            route.fulfill(status=200, content_type="text/html; charset=utf-8", body=(MOCK / "room.html").read_text())
        else:
            route.fulfill(status=200, content_type="text/html; charset=utf-8", body="<title>제타</title><p>plot page</p>")

    context.route("https://zeta-ai.io/**", zeta)
    context.route(f"{FRAME_URL}*", lambda r: r.fulfill(status=200, content_type="text/html; charset=utf-8",
                                                     body=(MOCK / "frame.html").read_text()))


def launch(p, user_dir):
    context = p.chromium.launch_persistent_context(
        user_dir,
        executable_path=os.environ.get("CHROME") or p.chromium.executable_path,
        headless=True,
        args=[f"--disable-extensions-except={ROOT}", f"--load-extension={ROOT}", "--lang=ko-KR"],
        viewport={"width": 1280, "height": 860},
    )
    route_mocks(context)
    worker = context.service_workers[0] if context.service_workers else context.wait_for_event("serviceworker")
    return context, worker


def click_menu(worker, item, text, page_url, tab):
    info = {"menuItemId": item, "selectionText": text, "pageUrl": page_url, "frameUrl": FRAME_URL, "frameId": 7, "editable": False}
    return worker.evaluate("([info, tab]) => self.handleMenuClick(info, tab)", [info, tab])


def wait_until(page, expression, timeout_ms=5000):
    """확장 페이지는 CSP 때문에 wait_for_function 을 못 써서, evaluate 로 직접 반복 확인한다."""
    waited = 0
    while waited < timeout_ms:
        if page.evaluate(expression):
            return True
        page.wait_for_timeout(100)
        waited += 100
    raise AssertionError(f"timeout: {expression}")


def room_data(worker, room_id):
    return worker.evaluate("(k) => chrome.storage.local.get(k).then(d => d[k] ?? null)", f"room:{room_id}")


def main():
    SHOTS.mkdir(parents=True, exist_ok=True)
    user_dir = tempfile.mkdtemp(prefix="st-e2e-")
    try:
        with sync_playwright() as p:
            context, worker = launch(p, user_dir)
            ext_id = worker.url.split("/")[2]

            # 1) 우클릭 메뉴 등록 확인: 매니페스트 권한과 메뉴 범위
            manifest = worker.evaluate("chrome.runtime.getManifest()")
            check("권한은 sidePanel, storage, contextMenus 만 사용",
                  sorted(manifest["permissions"]) == ["contextMenus", "sidePanel", "storage"])
            check("호스트 권한은 zeta-ai.io 하나", manifest["host_permissions"] == ["https://zeta-ai.io/*"])

            # 2) 대화방 탭 열기 (최상위 zeta-ai.io + 교차 출처 iframe)
            page = context.new_page()
            page.goto(f"https://zeta-ai.io/ko/rooms/{ROOM_A}")
            frame = page.frame(url=lambda u: u.startswith(FRAME_URL))
            check("채팅 본문이 교차 출처 iframe 안에 있음", frame is not None and frame.locator("#m1").count() == 1)
            tab = worker.evaluate("chrome.tabs.query({url: 'https://zeta-ai.io/*'}).then(t => t[0])")
            check("서비스 워커가 탭 주소를 읽음(호스트 권한)", tab and tab["url"].endswith(ROOM_A), str(tab and tab.get("url")))

            # 실제 제타처럼: AI 메시지는 선택이 막혀 있고, 내가 보낸 메시지만 선택된다(테스트 페이지에 같은 CSS 적용)
            pick = """(sel) => { const r = document.createRange(); r.selectNodeContents(document.querySelector(sel));
                const s = getSelection(); s.removeAllRanges(); s.addRange(r); return getComputedStyle(document.querySelector(sel)).userSelect; }"""
            check("AI 메시지는 선택 불가(user-select: none)", frame.evaluate(pick, "#m1") == "none")
            check("내가 보낸 메시지는 선택 가능", frame.evaluate(pick, "#me1") in ("text", "auto"))

            # 3) 저장: 메뉴 클릭과 같은 값으로 호출
            click_menu(worker, "st-clue", "  이 은색 나침반은 북쪽이 아니라\n 섬 안쪽을 가리켜.  ", tab["url"], tab)
            data = room_data(worker, ROOM_A)
            check("단서 1개 저장, 공백 정리", data and len(data["threads"]) == 1 and data["threads"][0]["text"] == "이 은색 나침반은 북쪽이 아니라 섬 안쪽을 가리켜.")

            # 4) 연속 저장 5건을 동시에 보내도 모두 남는지(덮어쓰기 없음)
            worker.evaluate("""([tab, url]) => Promise.all([1,2,3,4,5].map(i =>
                self.handleMenuClick({menuItemId: i % 2 ? 'st-promise' : 'st-event', selectionText: '연속 저장 ' + i, pageUrl: url}, tab)))""",
                            [tab, tab["url"]])
            data = room_data(worker, ROOM_A)
            check("동시 저장 5건 모두 보존", len(data["threads"]) == 6, f"{len(data['threads'])}개")

            # 5) 같은 회차 중복 저장 방지와 알림
            click_menu(worker, "st-clue", "이 은색 나침반은 북쪽이 아니라 섬 안쪽을 가리켜.", tab["url"], tab)
            data = room_data(worker, ROOM_A)
            notice = worker.evaluate("chrome.storage.local.get('notice').then(d => d.notice)")
            check("중복 저장은 막고 알림 표시", len(data["threads"]) == 6 and notice and "이미" in notice["message"])

            # 6) 대화방이 아닌 곳(플롯 상세)에서는 저장하지 않음
            click_menu(worker, "st-clue", "플롯 소개 문장", f"https://zeta-ai.io/ko/plots/{ROOM_B}/profile", None)
            keys = worker.evaluate("chrome.storage.local.get(null).then(d => Object.keys(d))")
            check("대화방 밖에서는 저장 안 함", f"room:{ROOM_B}" not in keys)

            # 7) 다른 방은 따로 저장
            click_menu(worker, "st-promise", "내일 해가 지기 전까지 배를 고쳐 주겠다", f"https://zeta-ai.io/ko/rooms/{ROOM_B}", None)
            check("방 B 기록은 방 B에만", len(room_data(worker, ROOM_B)["threads"]) == 1 and len(room_data(worker, ROOM_A)["threads"]) == 6)

            # 8) 사이드 패널 화면 (테스트에서는 일반 탭으로 열고 ?room= 으로 방 지정)
            worker.evaluate("chrome.storage.local.remove('notice')")
            panel = context.new_page()
            panel.set_viewport_size({"width": 380, "height": 820})
            panel.goto(f"chrome-extension://{ext_id}/sidepanel/sidepanel.html?room={ROOM_A}")
            panel.wait_for_selector(".item")
            check("패널에 진행 중 6개 표시", panel.locator(".item").count() == 6 and panel.locator("#count-open").inner_text() == "6")

            panel.click("#type-chips [data-type=clue]")
            check("유형 필터(단서) 동작", panel.locator(".item").count() == 1)
            panel.click("#type-chips [data-type=all]")
            panel.fill("#search", "연속 저장 3")
            check("검색으로 다시 찾기", panel.locator(".item").count() == 1)
            panel.fill("#search", "")

            # 빠른 입력: 유형 고르고 Enter 로 저장, 한글 조합 중 Enter 는 무시되도록 isComposing 처리
            panel.click("#quick-type [data-type=promise]")
            panel.fill("#quick-text", "  선장이 내일 해 지기 전까지 배를 고쳐 주기로 함 ")
            panel.press("#quick-text", "Enter")
            wait_until(panel, "document.querySelectorAll('.item').length === 7")
            saved = [t for t in room_data(worker, ROOM_A)["threads"] if t["text"].startswith("선장이")]
            check("빠른 입력 저장(약속, 공백 정리)", len(saved) == 1 and saved[0]["type"] == "promise" and panel.input_value("#quick-text") == "")
            panel.fill("#quick-text", "선장이 내일 해 지기 전까지 배를 고쳐 주기로 함")
            panel.press("#quick-text", "Enter")
            wait_until(panel, "document.querySelector('#quick-result').textContent.includes('이미')")
            check("빠른 입력 중복은 안내", True)
            panel.fill("#quick-text", "")
            remove_id = saved[0]["id"]
            panel.locator(f".item[data-id='{remove_id}'] .remove").click()
            wait_until(panel, "document.querySelectorAll('.item').length === 6")
            check("삭제 동작", True)

            # 다시 꺼내기: 두 개 고르기 → 문장 생성 → 형태 바꾸기 → 직접 수정
            panel.locator(".item .pick-box").nth(0).check()
            panel.locator(".item .pick-box").nth(5).check()
            recall = panel.input_value("#recall-text")
            check("다시 꺼내기 문장 생성(장면형)", recall.count("\n") == 1 and "*" in recall, recall)
            panel.select_option("#style-select", "line")
            check("대사형으로 바꾸면 문장도 바뀜", "*" not in panel.input_value("#recall-text"))
            panel.fill("#recall-text", "직접 고친 문장")
            panel.click("#copy")
            panel.wait_for_timeout(300)
            copy_msg = panel.inner_text("#copy-result")
            check("복사 결과 안내 표시(성공 또는 직접 복사 안내)", "복사" in copy_msg, copy_msg)
            panel.screenshot(path=str(SHOTS / "panel-recall.png"))

            # 메모와 상태 변경
            first = panel.locator(".item").first
            first.locator(".add-note").click()
            first.locator(".note").fill("섬 안쪽 동굴과 관련 있을 듯")
            panel.wait_for_timeout(900)
            first_id = first.get_attribute("data-id")
            saved_note = next(t["note"] for t in room_data(worker, ROOM_A)["threads"] if t["id"] == first_id)
            check("메모 저장(0.5초 뒤)", saved_note == "섬 안쪽 동굴과 관련 있을 듯", saved_note)
            panel.locator("body").click(position={"x": 5, "y": 5})
            first.locator(".toggle-status").click()
            wait_until(panel, "document.querySelector('#count-resolved').textContent === '1'")
            check("해결로 표시하면 진행 중 목록에서 빠짐", panel.locator(".item").count() == 5)

            # 두 번째 패널(복수 탭)도 같은 데이터로 갱신되는지
            panel2 = context.new_page()
            panel2.goto(f"chrome-extension://{ext_id}/sidepanel/sidepanel.html?room={ROOM_A}")
            panel2.wait_for_selector(".item")
            click_menu(worker, "st-event", "지난밤 등불이 세 번 깜빡이고 꺼졌어", tab["url"], tab)
            wait_until(panel, "document.querySelectorAll('.item').length === 6")
            wait_until(panel2, "document.querySelectorAll('.item').length === 6")
            check("다른 패널에도 새 저장이 바로 반영", True)
            panel2.close()

            # 회차 나누기
            panel.click("#new-run")
            panel.click("#new-run-yes")
            wait_until(panel, "document.querySelector('#run-select').options.length === 2")
            check("새 회차에서는 목록이 비어 있음", panel.locator(".item").count() == 0 and panel.is_visible("#how-to"))
            click_menu(worker, "st-clue", "이 은색 나침반은 북쪽이 아니라 섬 안쪽을 가리켜.", tab["url"], tab)
            panel.wait_for_selector(".item")
            check("새 회차에는 같은 문장도 다시 저장 가능", panel.locator(".item").count() == 1)
            panel.select_option("#run-select", "1")
            wait_until(panel, "document.querySelectorAll('.item').length === 6")
            check("이전 회차로 돌아가면 이전 기록 표시", True)
            panel.screenshot(path=str(SHOTS / "panel-list.png"))

            # 새로고침 후 유지
            panel.reload()
            panel.wait_for_selector(".item")
            check("새로고침 후에도 유지", panel.locator(".item").count() == 6)

            # 내보내기 JSON
            with panel.expect_download() as dl:
                panel.click("#export")
            exported = json.loads(Path(dl.value.path()).read_text())
            check("내보내기 JSON에 방 전체(두 회차) 포함", exported["room"]["roomId"] == ROOM_A and len(exported["room"]["threads"]) == 8)

            # 대화방이 아닌 화면 상태
            outside = context.new_page()
            outside.set_viewport_size({"width": 380, "height": 400})
            outside.goto(f"chrome-extension://{ext_id}/sidepanel/sidepanel.html")
            outside.wait_for_timeout(300)
            check("대화방이 아니면 안내 문구", outside.is_visible("#outside"))
            outside.close()

            # 사용자 텍스트가 HTML로 해석되지 않음(XSS 방지)
            click_menu(worker, "st-clue", '<img src=x onerror="document.title=\'pwned\'">', tab["url"], tab)
            # 지금 고른 회차(1회차)에 저장된다: 회차 선택은 보기와 저장 위치를 함께 바꾼다
            wait_until(panel, "document.querySelectorAll('.item').length === 7")
            check("저장된 HTML 문자열은 글자로만 표시", panel.title() != "pwned" and panel.locator(".item img").count() == 0)

            # 방 기록 삭제
            panel.click("#delete-room")
            panel.click("#delete-yes")
            panel.wait_for_timeout(300)
            check("방 기록 삭제", room_data(worker, ROOM_A) is None and room_data(worker, ROOM_B) is not None)
            context.close()

            # 9) 브라우저를 다시 켜도 유지(방 B)
            context, worker = launch(p, user_dir)
            check("브라우저 재시작 후에도 유지", room_data(worker, ROOM_B) and len(room_data(worker, ROOM_B)["threads"]) == 1)

            # 10) 네트워크: 확장 페이지가 외부로 요청하지 않는지
            requests = []
            panel = context.new_page()
            panel.on("request", lambda r: requests.append(r.url))
            panel.goto(f"chrome-extension://{ext_id}/sidepanel/sidepanel.html?room={ROOM_B}")
            panel.wait_for_selector(".item")
            external = [u for u in requests if not u.startswith("chrome-extension://")]
            check("패널은 외부 요청 0건", not external, ", ".join(external))
            panel.screenshot(path=str(SHOTS / "panel-room-b.png"))
            context.close()
    finally:
        shutil.rmtree(user_dir, ignore_errors=True)

    failed = [r for r in results if not r[1]]
    print(f"\n{len(results) - len(failed)}/{len(results)} passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()

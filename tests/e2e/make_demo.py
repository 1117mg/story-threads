"""
README 시연 이미지와 GIF 만들기. 테스트용 가상 페이지와 가상 문장만 쓴다(실제 제타 대화 아님).
실행: python3 tests/e2e/make_demo.py  → docs/images/panel.png, docs/images/demo.gif
"""
import shutil
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from playwright.sync_api import sync_playwright

from e2e_test import ROOT, FRAME_URL, launch, click_menu, wait_until

OUT = ROOT / "docs" / "images"
ROOM = "cccccccc-3333-4333-8333-333333333333"
FONT_PATH = "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"


def caption(img, text):
    w, h = img.size
    canvas = Image.new("RGB", (w, h + 56), (24, 24, 28))
    canvas.paste(img, (0, 56))
    draw = ImageDraw.Draw(canvas)
    font = ImageFont.truetype(FONT_PATH, 22)
    draw.text((20, 14), text, fill=(236, 236, 241), font=font)
    return canvas


def side_by_side(room_png, panel_png):
    a, b = Image.open(room_png).convert("RGB"), Image.open(panel_png).convert("RGB")
    canvas = Image.new("RGB", (a.width + b.width + 12, max(a.height, b.height)), (40, 40, 46))
    canvas.paste(a, (0, 0))
    canvas.paste(b, (a.width + 12, 0))
    return canvas


def select(frame, selector, start, end):
    frame.evaluate(
        """([sel, s, e]) => { const el = document.querySelector(sel); const text = [...el.childNodes].find(n => n.nodeType === 3 && n.textContent.trim().length > 10);
        const r = document.createRange(); r.setStart(text, s); r.setEnd(text, Math.min(e, text.length)); const g = getSelection(); g.removeAllRanges(); g.addRange(r); return g.toString(); }""",
        [selector, start, end],
    )


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="st-demo-"))
    user_dir = tempfile.mkdtemp(prefix="st-demo-user-")
    frames = []
    try:
        with sync_playwright() as p:
            context, worker = launch(p, user_dir)
            ext_id = worker.url.split("/")[2]
            room = context.new_page()
            room.set_viewport_size({"width": 780, "height": 640})
            room.goto(f"https://zeta-ai.io/ko/rooms/{ROOM}")
            frame = room.frame(url=lambda u: u.startswith(FRAME_URL))
            tab = worker.evaluate("chrome.tabs.query({url: 'https://zeta-ai.io/*'}).then(t => t[0])")

            panel = context.new_page()
            panel.set_viewport_size({"width": 380, "height": 640})
            panel.goto(f"chrome-extension://{ext_id}/sidepanel/sidepanel.html?room={ROOM}")
            panel.wait_for_selector("#how-to")

            def shot(text):
                room.screenshot(path=str(tmp / "r.png"))
                panel.screenshot(path=str(tmp / "p.png"))
                frames.append(caption(side_by_side(tmp / "r.png", tmp / "p.png"), text))

            shot("① 제타 대화방을 열고 Story Threads 패널을 켭니다")
            panel.fill("#quick-text", "은색 나침반은 북쪽이 아니라 섬 안쪽을 가리킨다")
            shot("② 플레이 중 다시 쓰고 싶은 단서를 패널에 적고 Enter")
            panel.press("#quick-text", "Enter")
            wait_until(panel, "document.querySelectorAll('.item').length === 1")
            frame.evaluate("""() => { const r = document.createRange(); r.selectNodeContents(document.querySelector('#me1')); const g = getSelection(); g.removeAllRanges(); g.addRange(r); }""")
            shot("③ 내가 보낸 메시지는 드래그 → 우클릭 → Story Threads에 저장으로도 담을 수 있어요")
            click_menu(worker, "st-promise", frame.evaluate("getSelection().toString()"), tab["url"], tab)
            frame.evaluate("getSelection().removeAllRanges()")
            panel.click("#quick-type [data-type=event]")
            panel.fill("#quick-text", "지난밤 등불이 세 번 깜빡이고 꺼짐. 아무도 손대지 않았다고 함")
            panel.press("#quick-text", "Enter")
            wait_until(panel, "document.querySelectorAll('.item').length === 3")
            shot("④ 단서, 약속, 사건이 대화방과 회차별로 쌓입니다")
            panel.locator(".item .pick-box").nth(1).check()
            panel.locator(".item .pick-box").nth(2).check()
            shot("⑤ 필요할 때 체크하면 다음 입력에 쓸 문장이 만들어집니다")
            panel.select_option("#style-select", "line")
            panel.click("#copy")
            panel.wait_for_timeout(300)
            shot("⑥ 문장 형태를 고르고, 고친 뒤 복사해 제타 입력창에 붙여 넣기")
            panel.screenshot(path=str(OUT / "panel.png"))
            context.close()

        frames[0].save(OUT / "demo.gif", save_all=True, append_images=frames[1:], duration=2200, loop=0, optimize=True)
        frames[-1].save(OUT / "demo-last.png")
        print("saved", OUT)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        shutil.rmtree(user_dir, ignore_errors=True)


if __name__ == "__main__":
    main()

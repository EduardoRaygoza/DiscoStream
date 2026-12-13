"""Exercise the same browser launch path as Streamlink's Twitch plugin offline."""

from streamlink import Streamlink
from streamlink.webbrowser.cdp import CDPClient


async def check_browser(client):
    async with client.session() as page:
        return await page.evaluate("navigator.userAgent")


if __name__ == "__main__":
    agent = CDPClient.launch(Streamlink(), check_browser)
    if not agent or "HeadlessChrome" not in agent:
        raise RuntimeError(f"Expected headless Chromium, got {agent!r}")
    print(agent)

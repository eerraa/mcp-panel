"""Optional browser contracts for the embedded Rust UI. Uses a fresh installation."""
import json
import os
from pathlib import Path
import sys
import unittest

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
import check_native


class Browser(unittest.TestCase):
    def setUp(self):
        # Reuse the release fixture's isolated home, registrations and loopback server.
        self.panel = check_native.NativePanel()
        self.addCleanup(self.panel.doCleanups)
        self.panel.setUp()
        self.panel.request("PUT", "/api/settings/language", {"choice": "en"})
        self.panel.connect("claude", "codex", "pi", "antigravity")
        pw = self.enterContext(sync_playwright())
        browser = pw.chromium.launch(channel=os.getenv("MCP_PANEL_BROWSER", "msedge"), headless=True)
        self.addCleanup(browser.close)
        self.page = browser.new_page(viewport={"width": 1840, "height": 950}, reduced_motion="reduce")
        self.page.set_default_timeout(5000)
        self.errors = []
        self.page.on("pageerror", lambda error: self.errors.append(str(error)))
        self.base = f"http://127.0.0.1:{self.panel.port}/"

    def tearDown(self):
        self.assertEqual(self.errors, [])

    def add(self, name, clients, config, refresh=False):
        self.panel.request("POST", "/api/servers", dict(
            name=name, kind="http" if "url" in config else "stdio", config=config,
            clients=clients, refresh=refresh))

    def test_comparison_and_common_edit(self):
        page = self.page
        for clients, seconds in [(["claude", "pi"], 120), (["codex", "antigravity"], 60)]:
            self.add("filesystem", clients, dict(command="npx", args=["@modelcontextprotocol/server-filesystem"],
                                                 tool_timeout_sec=seconds))
        self.add("documentation", ["claude", "codex", "pi", "antigravity"], {"url": "https://docs.example.org/mcp"})
        self.add("calendar", ["pi", "claude"], {"url": "https://calendar.example.org/mcp", "enabled": False})
        self.add("time", ["codex", "pi", "claude"], dict(command="uvx", args=["mcp-server-time"]))
        self.add("notes", ["codex", "antigravity"], {"command": "notes-server"})
        for lang in ("ko", "en"):
            self.panel.request("PUT", "/api/settings/language", {"choice": lang})
            page.goto(self.base)
            page.locator("tr[data-name=filesystem]").click()
            rows = page.locator(".comparison-row")
            expect(rows).to_have_count(4)
            for i, seconds in enumerate((120, 60, 120, 60)):
                expect(rows.nth(i)).to_contain_text(f"{seconds}s")
            out = os.environ.get("MCP_PANEL_EXAMPLES")
            if out:
                path = Path(out) / ("panel-example.ko.png" if lang == "ko" else "panel-example.png")
                page.mouse.move(1, 1)
                page.screenshot(path=path, animations="disabled")
        page.locator(".comparison-row").nth(1).locator(".track").click()
        expect(page.locator(".comparison-row").nth(1)).to_contain_text("Off")
        timeout = page.locator('#drawer [data-field="timeout"] input')
        save = page.get_by_role("button", name="Save", exact=True)
        timeout.fill("86401")
        save.click()
        expect(page.locator('#drawer [data-field="timeout"] .err-msg')).to_contain_text("86,400")
        timeout.fill("0.75")
        updates = []
        page.on("request", lambda r: updates.append(r.post_data_json) if r.method == "PUT" else None)
        save.click()
        expect(save).to_be_disabled()
        expect(page.locator("#toasts")).to_contain_text("Saved filesystem")
        self.assertEqual(len(updates), 1)
        self.assertTrue(updates[0]["preserveEnabled"])
        for c in ("codex", "claude", "pi", "antigravity"):
            cfg = self.panel.config(c, "filesystem")
            self.assertEqual(cfg["tool_timeout_sec"], .75)
            self.assertEqual(cfg.get("enabled", True), c != "codex")

        # A draft survives a poll while a second client changes the policy.
        timeout.fill("30")
        self.panel.request("PUT", "/api/servers/filesystem",
                           dict(mode="patch_options", clients=["pi"], config={"confirm_tools": ["*"]}))
        page.get_by_role("button", name="Reload from config files").click()
        expect(page.locator("#toasts")).to_contain_text("Reloaded")
        expect(timeout).to_have_value("30")
        with page.expect_response("**/api/servers/filesystem") as response:
            save.click()
        self.assertEqual(response.value.status, 409)
        expect(page.locator("#toasts")).to_contain_text("Settings changed elsewhere")
        self.assertEqual(self.panel.config("pi", "filesystem")["confirm_tools"], ["*"])
        self.assertEqual(self.panel.config("claude", "filesystem")["tool_timeout_sec"], .75)

    def test_import_preview_and_opt_in(self):
        page = self.page
        page.goto(self.base)
        page.get_by_role("button", name="Paste JSON · TOML").click()
        text = page.locator(".modal textarea")
        preview = page.get_by_role("button", name="Preview", exact=True)
        enable = page.get_by_role("checkbox", name="Turn on and load tool lists after adding")
        config = self.panel.fixture()
        config.pop("read_tools")

        def sample(name):
            return json.dumps({"mcpServers": {name: config}})

        text.fill(sample("first"))
        preview.click()
        expect(enable).not_to_be_checked()
        enable.check()
        text.fill(sample("second"))
        expect(enable).to_have_count(0)
        held = []
        page.route("**/api/import/parse", lambda route: held.append(route), times=1)
        with page.expect_request("**/api/import/parse"):
            preview.click()
        text.fill(sample("third"))
        preview.click()
        expect(page.get_by_role("checkbox", name="third")).to_be_checked()
        with page.expect_response("**/api/import/parse"):
            held[0].continue_()
        expect(enable).not_to_be_checked()
        expect(page.get_by_role("checkbox", name="second")).to_have_count(0)
        page.get_by_role("button", name="Import 1", exact=True).click()
        expect(page.locator(".drawer-title")).to_have_text("third")
        self.assertFalse((self.panel.home / "counter").exists())
        self.assertFalse(self.panel.config("pi", "third")["enabled"])

    def test_matching_lists_with_different_approval_rules(self):
        page = self.page
        self.add("demo", ["pi"], self.panel.fixture() | {"confirm_tools": ["*"]}, True)
        self.add("demo", ["claude"], self.panel.fixture(), True)
        page.goto(self.base)
        page.locator("tr[data-name=demo]").click()
        page.get_by_role("radio", name="Pi · 3").click()
        expect(page.locator(".tools .tag.ask")).to_have_count(3)
        page.get_by_role("radio", name="Claude Code · 3").click()
        expect(page.locator(".tools .tag.ask")).to_have_count(0)


if __name__ == "__main__":
    unittest.main(verbosity=2)

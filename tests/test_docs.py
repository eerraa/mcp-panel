"""Check the bilingual guides as shipped, without running documented commands."""
import html
import json
from pathlib import Path
import posixpath
import re
import tomllib
import unittest
from urllib.parse import unquote, urlsplit

import discovery
import gateway
import install
import package_windows
import result_view
from release_files import RESOURCES
from transport import VERSION

ROOT = Path(__file__).resolve().parents[1]
GUIDES = ("start", "usage", "configuration", "troubleshooting", "agents", "tokens", "development")
DOCUMENTS = {f"{base}{suffix}.md" for base in ("README", *(f"docs/{g}" for g in GUIDES))
             for suffix in ("", ".ko")}
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})([^\n]*)\n(.*?)^ {0,3}\1[ \t]*$", re.M | re.S)
LINK = re.compile(r"""\]\(\s*<?([^\s)>]+)|(?:href|src)=["']([^"']+)["']""", re.I)


def language_switch(name):
    base = Path(name).name.removesuffix(".md").removesuffix(".ko")
    if name.endswith(".ko.md"):
        return f"[English]({base}.md) | **한국어**"
    return f"**English** | [한국어]({base}.ko.md)"


def anchors(body):
    """GitHub heading IDs for the inline Markdown used here, including duplicate headings."""
    result = set()
    for heading in re.findall(r"^ {0,3}#{1,6}[ \t]+(.+)$", body, re.M):
        heading = re.sub(r"\[([^]]+)\]\([^)]+\)", r"\1", heading)
        heading = re.sub(r"<[^>]+>|[ \t]+#+\s*$", "", heading)
        base = re.sub(r"[^\w -]", "", html.unescape(heading).strip().lower()).replace(" ", "-")
        slug = base
        i = 0
        while slug in result:
            i += 1
            slug = f"{base}-{i}"
        result.add(slug)
    return result | set(re.findall(r"""<a\s+(?:id|name)=["']([^"']+)["']""", body, re.I))


class Documentation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pages = {name: (ROOT/name).read_text(encoding="utf-8")
                     for name in sorted(DOCUMENTS) if (ROOT/name).is_file()}

    def test_packaged_documents(self):
        self.assertEqual({p.relative_to(ROOT).as_posix() for p in (ROOT/"docs").rglob("*.md")},
                         {name for name in DOCUMENTS if name.startswith("docs/")})
        self.assertEqual(set(self.pages), DOCUMENTS)
        for files in (RESOURCES, install.FILES, package_windows.FILES):
            self.assertCountEqual([name for name in files if name.endswith(".md")], DOCUMENTS)
            self.assertTrue(set(RESOURCES) <= set(files))
        for name in RESOURCES:
            self.assertTrue((ROOT/name).is_file(), name)

    def test_language_switch(self):
        for name, body in self.pages.items():
            with self.subTest(page=name):
                switch = language_switch(name)
                self.assertTrue(body.startswith(switch), f"Expected first line to start with {switch}")

    def test_paired_guides(self):
        def structure(body):
            headings = re.findall(r"^(#+) ", FENCE.sub("", body), re.M)
            urls = sorted(re.findall(r"\]\((https?://[^)]+)\)", body))
            examples = []
            for _, lang, block in FENCE.findall(body):
                if lang.strip() in ("json", "powershell", "toml"):
                    # Explanatory comments in shell snippets are localized.
                    if lang.strip() == "powershell":
                        block = re.sub(r"[ \t]+#.*", "", block)
                    examples.append((lang.strip(), block.strip()))
            return headings, urls, examples

        for name, english in self.pages.items():
            if name.endswith(".ko.md"):
                continue
            with self.subTest(page=name):
                korean = self.pages[name.removesuffix(".md") + ".ko.md"]
                self.assertEqual(structure(english), structure(korean))

    def test_links_and_downloads(self):
        prose = {name: FENCE.sub("", body) for name, body in self.pages.items()}
        ids = {name: anchors(body) for name, body in prose.items()}
        releases = "https://github.com/eerraa/mcp-panel/releases"
        download = f"{releases}/download/v{VERSION}/mcp-panel-{VERSION}-windows-x64.zip"
        self.assertEqual(package_windows.archive_path().name, download.rsplit("/", 1)[1])
        for name, body in prose.items():
            body = body.removeprefix(language_switch(name))
            links = [a or b for a, b in LINK.findall(re.sub(r"`[^`\n]*`", "", body))]
            korean = name.endswith(".ko.md")
            if name.startswith("README"):
                with self.subTest(page=name):
                    self.assertIn(download, links)
                    self.assertIn("panel-example.ko.png" if korean else "panel-example.png", links)
            if name.startswith("docs/start."):
                self.assertIn(download, links)
                self.assertIn(download + ".sha256", links)
                self.assertIn("Get-FileHash .\\" + package_windows.archive_path().name, self.pages[name])
            if name.startswith("docs/development."):
                self.assertIn(package_windows.archive_path("onedir").name, self.pages[name])
            for link in links:
                with self.subTest(page=name, link=link):
                    if link.startswith(releases + "/download/"):
                        self.assertIn(link, (download, download + ".sha256"))
                    if link.startswith(releases + "/tag/"):
                        self.assertEqual(link, f"{releases}/tag/v{VERSION}")
                    url = urlsplit(link)
                    if url.scheme in ("https", "http", "mailto"):
                        continue
                    self.assertFalse(url.scheme or url.netloc)
                    target = (posixpath.normpath(posixpath.join(posixpath.dirname(name), unquote(url.path)))
                              if url.path else name)
                    self.assertIn(target, RESOURCES)
                    if target.endswith(".md"):
                        self.assertEqual(target.endswith(".ko.md"), korean)
                    if url.fragment:
                        self.assertIn(unquote(url.fragment), ids.get(target, set()))

    def test_example_profile(self):
        servers = gateway.load_profile(ROOT/"profile.example.json")
        self.assertTrue(servers)
        for name, cfg in servers.items():
            self.assertIs(cfg.get("enabled"), False, name)

    def test_documented_examples(self):
        tools = {item["name"]: item for item in gateway.definitions([])}
        for name, body in self.pages.items():
            for _, language, code in FENCE.findall(body):
                with self.subTest(page=name, example=code[:80]):
                    if language.strip().lower() == "toml":
                        tomllib.loads(code)
                    elif language.strip().lower() == "json":
                        data = json.loads(code)
                        if not isinstance(data, dict):
                            continue
                        if "mcpServers" in data and "mcp-panel" not in data["mcpServers"]:
                            gateway.validate_profile(data)
                        elif "connection_file" in data:
                            gateway.validate_profile({"mcpServers": {"example": data}})
                        elif {"server", "name"} <= data.keys():
                            discovery.check_args(tools["call_tool"], data)
                            result_view.validate(data)
            if name.startswith("docs/agents."):
                for tool, code in re.findall(r"`(\w+)`\s*\|\s*`(\{[^`]*\})`", body):
                    with self.subTest(page=name, tool=tool, example=code):
                        discovery.check_args(tools[tool], json.loads(code))
            if name.startswith("docs/start."):
                examples = re.findall(r'`(\["[^`]*\])`', body)
                self.assertIn(["mcp-server-time"], [json.loads(code) for code in examples])
                for code in examples:
                    with self.subTest(page=name, arguments=code):
                        self.assertTrue(all(isinstance(arg, str) for arg in json.loads(code)))

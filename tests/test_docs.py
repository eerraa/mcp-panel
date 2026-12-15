"""Check that both guides remain navigable in the extracted Windows package."""
from pathlib import Path
import re
import unittest

from release_files import RESOURCES
from transport import VERSION

ROOT = Path(__file__).resolve().parents[1]


class Documentation(unittest.TestCase):
    def test_local_links_and_language_pairs(self):
        documents = [name for name in RESOURCES if name.endswith(".md")]
        self.assertEqual(set(documents), {"README.md", "README.ko.md"} |
                         {p.relative_to(ROOT).as_posix() for p in (ROOT/"docs").glob("*.md")})
        for name in documents:
            path = ROOT/name
            body = path.read_text(encoding="utf-8")
            other = (path.name.replace(".ko.md", ".md") if name.endswith(".ko.md")
                     else path.stem + ".ko.md")
            self.assertIn(other, body.splitlines()[0], name)
            if name.startswith("README"):
                self.assertIn(f"/download/v{VERSION}/mcp-panel-{VERSION}-windows-x64.zip", body)
            for link in re.findall(r'(?:\]\(|href=")([^)"]+)', body):
                if link.startswith("https://"):
                    continue
                file, _, anchor = link.partition("#")
                target = (path.parent/file).resolve() if file else path
                self.assertIn(target.relative_to(ROOT).as_posix(), RESOURCES, (name, link))
                self.assertTrue(target.is_file(), (name, link))
                if anchor:
                    headers = re.findall(r"^#+ (.+)$", target.read_text(encoding="utf-8"), re.M)
                    slugs = {re.sub(r"[^\w -]", "", h.lower()).replace(" ", "-") for h in headers}
                    self.assertIn(anchor, slugs, (name, link))

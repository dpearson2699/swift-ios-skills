from __future__ import annotations

import json
import re
import unicodedata
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SKILLS = ROOT / "skills"
ENTRIES = sorted(SKILLS.glob("*/SKILL.md"))
DOCUMENTS = ENTRIES + sorted(SKILLS.glob("*/references/*.md"))


def prose_lines(document: Path):
    lines = document.read_text(encoding="utf-8").splitlines()
    start = lines.index("---", 1) + 1 if lines[:1] == ["---"] else 0
    fence = ""
    for number, line in enumerate(lines[start:], start + 1):
        if fence:
            if re.fullmatch(rf" {{0,3}}{fence[0]}{{{len(fence)},}}\s*", line):
                fence = ""
        elif match := re.match(r"^ {0,3}(`{3,}|~{3,})", line):
            fence = match[1]
        else:
            yield number, line


def heading_slug(title: str) -> str:
    title = re.sub(r"\[([^]]+)\]\([^)]+\)", r"\1", title)
    title = re.sub(r"\s+#+$", "", title.strip()).lower()
    return "".join(
        char for char in title.replace(" ", "-")
        if char in "-_" or unicodedata.category(char)[0] in "LNM"
    )


def heading_ids(lines: list[tuple[int, str]]) -> set[str]:
    used = set()
    for _, line in lines:
        if match := re.match(r"^ {0,3}#{1,6}\s+(.+)", line):
            base = heading_slug(match[1])
            slug = base
            suffix = 0
            while slug in used:
                suffix += 1
                slug = f"{base}-{suffix}"
            used.add(slug)
    return used


class SkillContractTests(unittest.TestCase):
    def test_examples_preserve_unrelated_credentials_and_preferences(self):
        class_sweep = re.compile(
            r"\bfor\s+(\w+)\s+in\b[^{}]*\{[^{}]*\bkSecClass(?: as String)?\s*:\s*\1\b"
        )
        for path in DOCUMENTS:
            text = path.read_text(encoding="utf-8")
            for match in re.finditer(r"^```swift\s*\n(.*?)^```", text, re.MULTILINE | re.DOTALL):
                code = match[1]
                if code.lstrip().startswith("// ❌"):
                    continue
                line = text.count("\n", 0, match.start()) + 2
                with self.subTest(example=f"{path.relative_to(ROOT)}:{line}"):
                    if "SecItemDelete" in code:
                        self.assertNotRegex(
                            code, class_sweep,
                            "Remove the Keychain class sweep. Delete only a specific, app-owned item.",
                        )
                    self.assertNotRegex(
                        code, r"\bremovePersistentDomain\s*\(\s*forName:\s*[\w.]*bundle(?:ID|Identifier)\b",
                        "Remove only the migrated preference keys. Preserve the rest of the app domain.",
                    )

    def test_skill_navigation(self):
        documents = {path: list(prose_lines(path)) for path in DOCUMENTS}
        headings = {path: heading_ids(lines) for path, lines in documents.items()}
        for path, lines in documents.items():
            for number, line in lines:
                prose = re.sub(r"(`+).*?\1", "code", line)
                for link in re.finditer(r"\]\(([^\s():#]*\.md)?#([^)\s]+)\)", prose):
                    target = (path.parent / link[1]).resolve() if link[1] else path
                    if link[2] not in headings.get(target, set()):
                        self.fail(
                            f"{path.relative_to(ROOT)}:{number} broken link {link[0][1:]} "
                            f"Update the path or fragment to match a heading in {target.name}."
                        )

    def test_swift_availability_platform(self):
        for path in DOCUMENTS:
            text = path.read_text(encoding="utf-8")
            for match in re.finditer(r"[@#](?:un)?available\s*\(([^)]*)\)", text):
                clause = re.sub(r'"(?:\\.|[^"\\])*"', "", match[1])
                if re.search(r"\biPadOS\b", clause):
                    line = text.count("\n", 0, match.start()) + 1
                    self.fail(f"{path.relative_to(ROOT)}:{line} use iOS for iPadOS availability in Swift.")

    def test_skill_distribution(self):
        expected = [str(entry.parent.relative_to(ROOT)) for entry in ENTRIES]
        tessl = json.loads((ROOT / ".tessl-plugin/plugin.json").read_text(encoding="utf-8"))
        self.assertCountEqual(tessl["skills"], expected, "Sync the Tessl plugin with skills/.")
        marketplace = json.loads((ROOT / ".claude-plugin/marketplace.json").read_text(encoding="utf-8"))
        groups = {plugin["name"]: plugin["skills"] for plugin in marketplace["plugins"]}
        paths = [f"./{path}" for path in expected]
        self.assertCountEqual(groups.pop("all-ios-skills"), paths, "Sync all-ios-skills with skills/.")
        kits = groups.pop("apple-kit-skills")
        self.assertEqual(len(kits), len(set(kits)), "Remove duplicate Apple Kit entries.")
        self.assertFalse(set(kits) - set(paths), "Remove nonexistent skills from apple-kit-skills.")
        thematic = [path for entries in groups.values() for path in entries]
        self.assertCountEqual(thematic, paths, "List each skill exactly once across thematic plugins.")

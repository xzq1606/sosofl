import argparse
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional


@dataclass(frozen=True)
class SkillDoc:
    name: str
    path: Path
    text: str


_FRONTMATTER_RE = re.compile(r"^---\s*\n([\s\S]*?)\n---\s*\n", re.MULTILINE)


def _read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def _parse_frontmatter(text: str) -> tuple[Optional[dict[str, str]], Optional[str]]:
    if not text.startswith("---"):
        return None, "missing frontmatter start '---'"
    m = _FRONTMATTER_RE.match(text)
    if not m:
        return None, "missing frontmatter end '---'"
    fm_text = m.group(1)
    out: dict[str, str] = {}
    for raw in fm_text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if ":" not in line:
            return None, f"bad frontmatter line: {raw!r}"
        k, v = line.split(":", 1)
        k = k.strip()
        v = v.strip()
        if (v.startswith('"') and v.endswith('"')) or (v.startswith("'") and v.endswith("'")):
            v = v[1:-1]
        out[k] = v
    return out, None


def _body_after_frontmatter(text: str) -> str:
    m = _FRONTMATTER_RE.match(text)
    if not m:
        return text
    return text[m.end() :]


def _has_heading(body: str, title: str) -> bool:
    pat = re.compile(rf"(?m)^\s*##\s*{re.escape(title)}\s*$")
    return pat.search(body) is not None


def _count_lines(text: str) -> int:
    return text.count("\n") + 1 if text else 0


def _looks_like_trigger_description(desc: str) -> bool:
    d = desc.strip()
    if not d:
        return False
    return ("当" in d) or ("时调用" in d) or ("when" in d.lower()) or ("invoke" in d.lower())


def _scan_skill_docs(skills_root: Path) -> list[SkillDoc]:
    out: list[SkillDoc] = []
    if not skills_root.exists():
        return out
    for d in sorted([p for p in skills_root.iterdir() if p.is_dir()], key=lambda p: p.name):
        p = d / "SKILL.md"
        if not p.exists():
            continue
        out.append(SkillDoc(name=d.name, path=p, text=_read_text(p)))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--skills-root", default=str(Path(".trae") / "skills"))
    ap.add_argument("--max-description-len", type=int, default=200)
    ap.add_argument("--max-skill-md-lines", type=int, default=500)
    ap.add_argument("--strict", action="store_true")
    args = ap.parse_args()

    skills_root = Path(args.skills_root)
    docs = _scan_skill_docs(skills_root)
    if not docs:
        print(f"no skills found under {skills_root.as_posix()}")
        return 2

    errors: list[str] = []
    warnings: list[str] = []

    recommended_info_headings = ("你需要提供", "输入", "前置条件", "准备信息")
    recommended_output_headings = ("输出格式", "交付内容", "输出", "交付物")
    allowed_frontmatter_keys = {"name", "description"}

    for doc in docs:
        fm, err = _parse_frontmatter(doc.text)
        if err:
            errors.append(f"{doc.name}: {err} ({doc.path.as_posix()})")
            continue
        assert fm is not None

        if _count_lines(doc.text) > args.max_skill_md_lines:
            warnings.append(
                f"{doc.name}: SKILL.md too long ({_count_lines(doc.text)}>{args.max_skill_md_lines}) ({doc.path.as_posix()})"
            )

        extra_keys = sorted(set(fm.keys()) - allowed_frontmatter_keys)
        if extra_keys:
            warnings.append(
                f"{doc.name}: frontmatter has extra keys {extra_keys} (recommend only name/description for portability) ({doc.path.as_posix()})"
            )

        for key in ("name", "description"):
            if key not in fm or not fm[key].strip():
                errors.append(f"{doc.name}: missing frontmatter key {key!r} ({doc.path.as_posix()})")

        if fm.get("name") != doc.name:
            errors.append(
                f"{doc.name}: frontmatter name mismatch (frontmatter={fm.get('name')!r}) ({doc.path.as_posix()})"
            )

        desc = fm.get("description", "")
        if len(desc) > args.max_description_len:
            errors.append(
                f"{doc.name}: description too long ({len(desc)}>{args.max_description_len}) ({doc.path.as_posix()})"
            )
        if desc and not _looks_like_trigger_description(desc):
            warnings.append(
                f"{doc.name}: description should include trigger condition (e.g., '当…时…') ({doc.path.as_posix()})"
            )

        body = _body_after_frontmatter(doc.text)
        if not _has_heading(body, "何时调用"):
            warnings.append(f"{doc.name}: missing heading '## 何时调用' ({doc.path.as_posix()})")

        if not any(_has_heading(body, t) for t in recommended_info_headings):
            warnings.append(f"{doc.name}: missing recommended heading like '## 你需要提供' ({doc.path.as_posix()})")

        if not any(_has_heading(body, t) for t in recommended_output_headings):
            warnings.append(f"{doc.name}: missing recommended heading like '## 输出格式' ({doc.path.as_posix()})")

    print(f"skills found: {len(docs)} under {skills_root.as_posix()}")
    for doc in docs:
        fm, _ = _parse_frontmatter(doc.text)
        desc = (fm or {}).get("description", "")
        print(f"- {doc.name}: description_len={len(desc)}")

    if warnings:
        print("\nWARNINGS:")
        for w in warnings:
            print(f"- {w}")

        if args.strict:
            return 2

    if errors:
        print("\nERRORS:")
        for e in errors:
            print(f"- {e}")
        return 2

    print("\nOK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

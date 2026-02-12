from __future__ import annotations

import argparse
import contextlib
import io
import json
from pathlib import Path


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def _latest_by_name(paths: list[Path]) -> Path | None:
    ps = [p for p in paths if p.exists() and p.is_file()]
    if not ps:
        return None
    ps.sort(key=lambda p: p.name)
    return ps[-1]


def _read_text(p: Path, max_chars: int = 4000) -> str:
    try:
        s = p.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return ""
    s = (s or "").strip()
    if len(s) > int(max_chars):
        return s[: int(max_chars)] + "\n…(truncated)…"
    return s


def _format_paths(paths: list[Path]) -> str:
    return "\n".join([f"- {p.as_posix()}" for p in paths])


def _handover_check_json(output_dir: str) -> tuple[int, dict, str]:
    from tools.handover_check import main as handover_main

    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
        rc = int(handover_main(["--output-dir", str(output_dir), "--write-default", "--pretty"]))
    text = buf.getvalue()
    try:
        obj = json.loads(text)
        obj = obj if isinstance(obj, dict) else {}
    except Exception:
        obj = {}
    return rc, obj, text


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="handoff_prompt")
    ap.add_argument("--output-dir", default="", help="可选：提供 OUTPUT_DIR 以嵌入 handover_check 摘要")
    ap.add_argument("--no-run", action="store_true", help="不执行任何子脚本，只生成可复制提示词")
    ap.add_argument("--include-recent-changes-snippet", action="store_true", help="在提示词中附上最近一次 recent_changes 的片段（默认不附）")
    args = ap.parse_args(argv)

    repo = _repo_root()
    docs = repo / "docs"
    handover_dir = docs / "handover"

    recent = _latest_by_name(list(handover_dir.glob("14_recent_changes_*.md")))
    capsule = _latest_by_name([p for p in handover_dir.glob("15_*.md") if p.is_file()])

    key_paths = [
        docs / "llm" / "trae_gpt52_max_playbook.md",
        docs / "llm" / "quickstart.md",
        docs / "mcp_setup.md",
        handover_dir / "README.md",
        handover_dir / "_template.md",
        handover_dir / "08_server_facts.md",
        docs / "ops_oneclick_tools.md",
        docs / "phase_e_rollout_runbook.md",
        repo / "tools" / "action_protocol.py",
    ]

    output_dir = str(args.output_dir or "").strip()
    hc_rc = None
    hc = {}
    hc_raw = ""
    if output_dir and not bool(args.no_run):
        hc_rc, hc, hc_raw = _handover_check_json(output_dir)

    lines: list[str] = []
    lines.append("复制下面整段到新会话（Trae GPT-5.2）：")
    lines.append("")
    lines.append("```text")
    lines.append("你是 quant-sosofl 项目的下一位 Trae GPT-5.2（接手者）。")
    lines.append("模式：只读优先；除非用户明确授权，否则不要执行任何会改变线上状态的动作（--apply/ops_pause/升档）。")
    lines.append("")
    lines.append("目标：在不问多余问题的前提下，基于仓库事实与 OUTPUT_DIR 产物，独立推进任务并给出可审计结论。")
    lines.append("")
    lines.append("一键事实入口（优先）：")
    lines.append('- 交接自检：python -m tools.quantctl handoff check --output-dir "$OUTPUT_DIR" --write-default --pretty')
    lines.append('- 一键值守：python -m tools.quantctl oneclick bundle --output-dir "$OUTPUT_DIR" --format json')
    lines.append("")
    lines.append("MCP 与 skills（只读优先）：")
    lines.append("- MCP 连接与权限设置：见 docs/mcp_setup.md（未配置时不要硬写 ssh 命令）")
    lines.append("- 服务器侧 oneclick 固定入口：见 docs/ops_oneclick_tools.md（输出稳定且带证据三元组）")
    lines.append("- Skills：在 Trae 环境中直接使用现有 skills（例如 quant-oneclick/quant-handoff-capsule/quant-duty-judge 等）")
    lines.append("")
    lines.append("交接自检的关键字段（不要解析日志）：")
    lines.append("- .checks.triage")
    lines.append("- .checks.next_actions[] (按 kind 执行下一步)")
    lines.append("- .checks.oneclick_bundle.verdict/action/blockers/next/evidence")
    lines.append("")
    lines.append("仓库必读入口（路径按优先级）：")
    for p in key_paths:
        lines.append(p.as_posix())
    if recent is not None:
        lines.append("")
        lines.append(f"最近一次 recent_changes：{recent.as_posix()}")
    if capsule is not None:
        lines.append(f"最近一次 handoff_capsule：{capsule.as_posix()}")
    lines.append("")
    lines.append("输出格式（必须可审计）：")
    lines.append("结论 -> 证据三元组（路径+ts_ms+gate_report） -> 风险与回滚 -> 下一步（1-3条）")
    lines.append("```")

    if output_dir and hc:
        triage = hc.get("checks", {}).get("triage", {})
        next_actions = hc.get("checks", {}).get("next_actions", [])
        lines.append("")
        lines.append("附：handover_check 摘要（来自当前 OUTPUT_DIR）")
        lines.append("")
        lines.append("```json")
        lines.append(
            json.dumps(
                {
                    "output_dir": hc.get("output_dir", output_dir),
                    "report_path": hc.get("report_path", ""),
                    "triage": triage,
                    "next_actions": next_actions,
                    "oneclick": hc.get("checks", {}).get("oneclick_bundle", {}),
                    "rc": hc_rc,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        lines.append("```")
    elif output_dir and bool(args.no_run):
        lines.append("")
        lines.append(f"提示：你已指定 OUTPUT_DIR={output_dir}，但开启了 --no-run，未嵌入运行态摘要。")
    if bool(args.include_recent_changes_snippet) and recent is not None:
        lines.append("")
        lines.append("附：recent_changes 片段（截断）")
        lines.append("")
        lines.append("```md")
        lines.append(_read_text(recent, max_chars=3000))
        lines.append("```")
    if output_dir and (not hc) and (not bool(args.no_run)) and hc_raw:
        lines.append("")
        lines.append("附：handover_check 原始输出尾部（可能包含错误；截断）")
        lines.append("")
        lines.append("```text")
        lines.append((hc_raw or "")[-2000:])
        lines.append("```")

    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

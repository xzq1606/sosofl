# Facts（可核验事实）

这部分文档只写“可以被核验/可以被脚本生成”的事实，不写推测，不写口述经验。

## 你应该优先看的事实

- 服务器事实表与验收命令：[handover/08_server_facts.md](../handover/08_server_facts.md)
- Phase E 一页全景里定义的唯一真相（OUTPUT_DIR + decision_bundle）：[phase_e_handover_one_pager.md](../phase_e_handover_one_pager.md)

## 事实快照（建议作为交接必产物）

推荐用仓库已有的审计打包工具生成可归档的快照（本地/服务器都可用）：

- Windows：`scripts/collect_server_audit.ps1`
- Linux：`scripts/collect_server_audit_linux.sh`

快照建议保存到 `OUTPUT_DIR` 或独立归档目录，并把路径写入交接包/Decision Log，避免“换人找不到证据”。 

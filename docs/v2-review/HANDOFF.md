# HANDOFF — V2 独立审核通道（Claude → Codex / 协调者）

```text
TASK      LAP-V2-DESIGN / independent review lane (Phase I cross-review, partial)
ROLE      Claude (independent author; not the #116 author)
STATE     TESTED-AS-DOCUMENT (documents only; nothing executed against real environments)
BASE      main 1fcaac9c1afb2710c8ba85a917a366feacb318d7
REVIEWED  #116 codex/v2-master-design @ 57185541dfe8133e36ecb0c827b5c3ad1d37db59 (unchanged at handoff)
BRANCH    claude/v2-independent-review (new; no PR opened; does not write to #116)
DUPLICATE CHECK  only one V2 design branch exists remotely besides this one (codex/v2-master-design)
```

## 1. 交付物（`docs/v2-review/`）

| 文件 | 内容 | 状态 |
|---|---|---|
| `CHECKPOINT.md` | 阶段表和基线 | 每个阶段完成后已推送 |
| `01-CHINA-FREE-DEPLOYMENT-FACT-CHECK.md` | 大陆免费方案核查 | **全部 UNVERIFIED**（官方域名被会话网络拦截，0 个页面被实际读取） |
| `02-GLOBAL-FREE-DEPLOYMENT-FACT-CHECK.md` | 海外免费方案核查 | **全部 UNVERIFIED / UNVERIFIED-S**（同上；含审核者对方案 B 的源码补充） |
| `03-ARCHITECTURE-REVERSE-REVIEW.md` | #116 对照源码的反向审核：6 条主张核验通过，4 个 A 级、4 个 B 级、3 个 C 级问题 | DONE |
| `04-SECURITY-AND-OVERENGINEERING.md` | SEC-01..09 安全发现（Medium 6 / Low–Medium 1 / Low 2，复现未执行），以及过度设计分析 | DONE |
| `05-REQUIREMENTS-COVERAGE.md` | 17 章覆盖率：C=3，P=10，M=3；第四章子模块与第十四章文件映射 | DONE |
| `06-ROADMAP-AND-DEPENDENCIES.md` | 依赖图（Mermaid），8 个新增任务 V2-R1..R8（含 Scope / Deps / Acceptance / Tests / Owner boundary），波次排期 | DONE |

## 2. 关键结论

1. **Codex 自报的 8 项成果在 GitHub 上不存在。** 包括 AI Gateway、数据库、PG 验证、大陆/海外免费部署、学习引擎、54 项技术债务、成本模型和 UI 原型。#116 只有 9 个文件，其中设计文档 5 个。这些成果在推送之前一律视为**未完成**。
2. **大陆：没有找到可运行完整栈的永久免费方案。** 只找到限时试用的线索。ICP 备案要求购买的大陆服务器，与 0 元目标冲突。0 元可交付：既有机器自托管（局域网或私有访问）、纯浏览器版或合成静态 demo。以上全部 UNVERIFIED。
3. **海外：理论上只有一条 0 EUR 完整栈路线**：Oracle A1（EU home region）+ 自托管 PG16 + Cloudflare + 免费邮件。风险是闲置回收、容量缩减（社区报告）、需要信用卡。全部 UNVERIFIED。
4. **最大的工程前提是依赖分层（V2-R1）。** 当前 core 依赖包含 torch、faster-whisper 和 Azure SDK，任何 1 GB 级别的免费实例都装不下。
5. **安全**：应用层有 cloud 模式下的资源滥用面（SEC-01..04）；发布来源未签名，且 root 执行面跟随 release 内容（SEC-07，建议纳入 #106 的 Codex 复核）；Hybrid Worker 和 Prompt 注入有设计缺口（SEC-08/09）。
6. **过度设计**：多 Provider 网关的全部机制、每个 profile 的 CDN/对象存储/队列、跨区域同步，以及 Control Plane 的 Merge Queue/通知服务，都建议推迟到有触发证据后再做。

## 3. 未完成和阻塞项

| 项目 | 原因 | 责任 | 下一步 |
|---|---|---|---|
| 01/02 号升级为 VERIFIED | 会话网络拦截了 provider 官方域名（DNS ENOTFOUND） | **NEEDS OWNER** | 在环境网络放行 01/02 号第 0 节列出的域名后，重新运行核查；或在不受限的环境中由其他 Agent 执行 |
| SEC-01..09 的复现 | 本轮只做了源码阅读，没有执行复现 | 后续实现任务 | 在 V2-R3 实施时作为负测执行 |
| Codex 成果对照与整合 | Codex 额度暂停，成果未推送 | Codex | 恢复后先推送成果，再按 05 号覆盖表逐行重判；冲突在 #116 中由 Codex 解决，本分支不写入 #116 |
| 成本模型（第十三章） | 依赖已核验的价格 | V2-R7 | 01/02 号 VERIFIED 之后再做 |
| 原生 `security_review` | 未运行 | — | 保持 null，不报告为 PASS |

## 4. 需要 Owner 决策

1. 是否放行 provider 官方文档域名，让免费方案核查升级为 VERIFIED。
2. 大陆版目标形态：在“无备案的私有自托管或纯浏览器版”和“购买大陆服务器并备案（非 0 元）”之间选择。
3. 海外版是否接受 Oracle A1 作为主路线（需要信用卡，有回收风险），以及选择哪个 EU home region。
4. 是否把 SEC-07（release 签名、root 执行面）加入 #106 的 Codex 复核范围。
5. 本分支的整合路径：开 Draft 文档 PR，或由 Codex 在 #116 中引用。**本轮没有开 PR。**

## 5. 边界自检

- 只写了 `docs/v2-review/` 中的文档。没有修改应用代码、main、#116 或其他 Agent 的分支，也没有修改 ruleset。
- 没有合并、部署、AWS apply、付费资源、真实邮件、真实凭据、迁移或真实学习数据操作。没有调用任何付费 API。
- 所有提交都按现有策略签名。本地遗留的未跟踪目录 `deploy/`（Terraform provider 和 pyc 缓存）没有提交。
- 两个调研子 Agent 只写入各自指定的 01/02 号文件，没有运行 git。

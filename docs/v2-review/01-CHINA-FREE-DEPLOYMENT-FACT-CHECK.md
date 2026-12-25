# 01 · 中国大陆版 0 元部署事实核查

- 核验日期：2026-12-13
- 范围：只看文档，不改代码。没有注册账号、没有创建资源、没有付费调用。
- 目标：中国大陆版每月固定服务器支出 = 0 CNY；大陆用户完成核心学习流程时不依赖境外服务。香港服务器不算大陆服务器。

## 0. 核验方法与重要限制（先读）

1. 本次核验运行在一个出站网络受限的云会话里。尝试 WebFetch 官方页面时，以下域名全部 **DNS 无法解析（被会话网络白名单拦截）**，所以**没有任何一个官方页面被实际抓取**：
   - `cloud.tencent.com`（ENOTFOUND）
   - `pages.edgeone.ai`（ENOTFOUND）
   - `help.aliyun.com`（ENOTFOUND）
   - `docs.cloudbase.net`（ENOTFOUND）
   - `support.huaweicloud.com`（ENOTFOUND）
   按工具提示，在第 5 个域名失败后停止尝试更多站点（华为云 OBS/ECS/RDS、七牛、又拍云、Gitee、火山引擎、DeepSeek、MIIT 均未尝试抓取）。
2. 下文的事实只来自 **WebSearch 返回的搜索摘要**，摘要里引用了官方 URL。搜索摘要是搜索工具生成的二手概括，**不等于读过原页**。因此按任务规则，**所有条目的核验状态都是 UNVERIFIED**。“线索”一栏只给出搜索摘要里的说法，可作为下一轮核验的入口，**不能当作结论引用**。
3. 没有从记忆补写任何价格或配额。凡是搜索摘要也没给出的字段，一律标为“未知”。
4. 要升级为 VERIFIED，需要在会话网络里放行上面这些域名（加上 `www.huaweicloud.com`、`developer.qiniu.com`、`www.upyun.com`、`gitee.com`、`www.volcengine.com`、`api-docs.deepseek.com`、`beian.miit.gov.cn`），然后重跑本核查。

## 1. 候选清单（全部 UNVERIFIED）

图例：PF = 永久免费额度；TT = 限时试用 / 新用户额度；PAYG = 按量付费（可能带免费层）；? = 未知。

| # | 候选 | 类别 | 搜索摘要线索（未读原页） | 免费类型 | 实名/信用卡 | 超额是否自动扣费 / 能否硬封顶 | 规格 / 限制 | 来源 URL（尝试过的） | 抓取 | 核验状态 |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | Tencent EdgeOne Pages | 静态托管 + 边缘/云函数 | 国际定价页写“Free $0 Free forever”，“Features pause when quotas are exhausted”，无 SLA；文档定价页写“Specific pricing and quotas have not been released yet”，两页互相矛盾。EdgeOne 免费计划“不支持视频分发或大文件分发” | PF?（自相矛盾） | ? | 摘要称额度用完会暂停（不自动扣费）——未核实 | 配额数字未知；大陆节点是否需要 ICP 备案未知 | https://pages.edgeone.ai/pricing ；https://pages.edgeone.ai/document/pricing-and-plans ；https://intl.cloud.tencent.com/document/product/1145/70405 | 否（ENOTFOUND） | UNVERIFIED |
| 2 | Alibaba Cloud ESA / OSS 静态网站 | 静态托管 / CDN | 搜索未返回 | ? | ? | ? | ? | 未找到 | 否 | UNVERIFIED |
| 3 | Gitee Pages | 静态托管 | 未检索、未抓取（现状未知） | ? | ? | ? | ? | — | 否 | UNVERIFIED |
| 4 | Huawei Cloud OBS 静态网站 | 静态托管 | 未检索 | ? | ? | ? | ? | — | 否 | UNVERIFIED |
| 5 | 七牛云 Kodo 免费额度 | 对象存储 | 未检索 | ? | ? | ? | ? | — | 否 | UNVERIFIED |
| 6 | 又拍云联盟 | CDN / 存储 | 未检索 | ? | ? | ? | ? | — | 否 | UNVERIFIED |
| 7 | Tencent CloudBase（云开发） | Serverless + 文档型 DB | 定价页称“免费层并非永久无限套餐”，个人版 19.9 元为“限时优惠”；旧文章（2021）提到体验版到期可“0 元续 6 个月”；包月环境超额会停服，按量环境按日扣费 | TT（摘要倾向） | ? | 包月：超额停服；按量：自动扣费（旧文） | 规格未知；数据库不是 PostgreSQL（类型未核实） | https://docs.cloudbase.net/en/pricing ；https://cloudbase.cloud.tencent.com/en/pricing ；https://cloud.tencent.com/developer/article/1808257 | 否（ENOTFOUND） | UNVERIFIED |
| 8 | Alibaba Function Compute | Serverless | 互相矛盾：概述页写“每月 100 万次调用 + 400,000 CU·秒”；2022 年文档写老用户每月免费额度“已于 2022 年底取消”，新用户试用 1 年约 88 元；较新的英文 Trial quota 页写“valid for three consecutive months”，超出部分按量付费；试用需实名认证 | TT（最新摘要） | 实名：是（摘要） | 超出试用额度按量自动扣费（摘要）；硬封顶未知 | ? | https://help.aliyun.com/en/functioncompute/fc/product-overview/trial-quota-1 ；https://help.aliyun.com/document_detail/612761.html | 否（ENOTFOUND） | UNVERIFIED |
| 9 | Huawei FunctionGraph | Serverless | 页面无法抓取，无线索 | ? | ? | ? | ? | https://support.huaweicloud.com/price-functiongraph/functiongraph_05_0001.html | 否（ENOTFOUND） | UNVERIFIED |
| 10 | Tencent SCF | Serverless | 未检索 | ? | ? | ? | ? | — | 否 | UNVERIFIED |
| 11 | Alibaba ECS 免费试用 | VM | 实名新用户可试用 3 个月；个人额度 300 元、企业 660 元；每小时上限 0.833 / 1.833 元；超额按量付费；“暂不满足国内站 ICP 备案要求”；每人限一次 | TT | 实名：是 | 自动按量扣费 | ? | https://help.aliyun.com/zh/ecs/3-month-free-trial ；https://help.aliyun.com/zh/ecs/ecs-free-trial | 否 | UNVERIFIED |
| 12 | Tencent Lighthouse 免费体验 | VM | 试用页有“2核4G3M，1 个月”；“如需备案，请保持服务器包月时长 3 个月及以上，且备案期间剩余有效期 ≥1 个月” | TT | ? | ? | 2C4G 3Mbps（摘要） | https://cloud.tencent.com/act/try ；https://cloud.tencent.com/act/free | 否 | UNVERIFIED |
| 13 | Huawei ECS 免费试用 | VM | 搜索未返回 | ? | ? | ? | ? | — | 否 | UNVERIFIED |
| 14 | 大陆托管 PostgreSQL（CloudBase DB / 阿里云 RDS PG 试用 / 华为 RDS 试用） | 数据库 | 没有找到任何“永久免费托管 PostgreSQL”的线索 | 未发现 PF | ? | ? | PG 版本未知 | — | 否 | UNVERIFIED |
| 15 | 阿里云免费 SSL（个人测试证书） | HTTPS 证书 | 签发后有效期 90 天；每个实名主体每自然年 20 张；“禁止用于生产环境”；公告称 SSL 证书改为订阅制，最长有效期计划缩短 | PF（有数量和用途限制） | 实名：是 | 不适用 | DV | https://help.aliyun.com/zh/document_detail/148895.html ；https://help.aliyun.com/zh/ssl-certificate/functions-and-features ；https://help.aliyun.com/zh/ssl-certificate/product-overview/notice-ssl-certificate-is-upgraded-to-subscription-service-mode | 否 | UNVERIFIED |
| 16 | 腾讯云免费 DV 证书 | HTTPS 证书 | 未检索 | ? | ? | ? | ? | — | 否 | UNVERIFIED |
| 17 | 阿里云百炼（Qwen） | AI API | 新人免费额度只对华北2（北京）、部署范围为中国内地的模型有效；有效期 90 天；按模型分别计算；过期作废，同一实名主体不能再领 | TT（一次性） | 是否需要实名未核实 | 额度用完后按量计费（未核实） | — | https://help.aliyun.com/zh/model-studio/new-free-quota | 否 | UNVERIFIED |
| 18 | 火山方舟（豆包） | AI API | 国际版文档写“new users a free inference trial quota”，没写数量；2024 年旧报道称 50 万 Token 并需个人实名（二手） | TT（一次性） | 实名：可能（旧报道） | ? | — | https://docs.byteplus.com/ja/docs/ModelArk/1399514 | 否 | UNVERIFIED |
| 19 | DeepSeek 开放平台 | AI API | 未发现官方公布的注册赠送规则；平台有“赠送余额”机制，扣费时优先扣赠送余额（二手） | 无已知免费额度 | ? | 预充值余额模式（未核实） | — | 未找到官方页 | 否 | UNVERIFIED |

各候选都缺少的字段：冷启动/休眠、数据保留、持久化文件、DB 连接数/请求数、个人与商业用途限制、终止后的数据导出。原因同上：没有页面被读到，因此**全部未知**。

## 2. ICP 备案 / 公安备案（UNVERIFIED，来自搜索摘要）

以下线索的出处是 https://help.aliyun.com/knowledge_detail/102270.html 、https://help.aliyun.com/zh/icp-filing/new-website-process 和 https://cloud.tencent.com/document/product/243/18907 ，这些页面都没能抓取：

- 域名解析指向中国内地服务器、并对外提供 Web 服务时，必须在接入商处完成 ICP 备案，否则“网站将面临关停风险”。
- 只买服务器、不用域名，或解析到香港 / 境外服务器，不需要 ICP 备案（但香港不满足本项目“大陆服务器”的要求）。
- 备案本身不收费，但**需要先购买支持备案的大陆云服务器**。线索显示：阿里云按量付费的免费试用 ECS“暂不满足 ICP 备案要求”；腾讯云要求包月 ≥3 个月。也就是说，**备案本身就绑定了一笔非 0 元的服务器支出**。
- 公安联网备案以 ICP 备案为前提，网站开通后 30 天内办理。
- 审核时长：接入商初审 1–2 个工作日，管局 1–20 个工作日。
- 免费静态托管（EdgeOne Pages 等）的大陆节点是否要求自有已备案域名：**UNVERIFIED**。
- “用 IP 直接访问、不绑定域名能否合规对公众提供服务”：没有找到可引用的官方说法，**UNVERIFIED，需 Owner 咨询接入商**。

## 3. 结论

### 3.1 有没有能跑完整栈的永久免费大陆方案？

**本次核验没有找到，也无法确认任何一个。** 完整栈指 FastAPI + PostgreSQL 16（RLS）+ 持久化私有音频（每次上传约 32 MiB）+ 可选 Whisper（需要数 GB 内存）。

- 搜索线索里的 VM（阿里云 ECS、腾讯 Lighthouse）都是**限时试用**（3 个月 / 1 个月），不是永久免费。
- 函数计算类的最新线索指向**限时试用**，Serverless 也不适合常驻 FastAPI + 数 GB 的 Whisper。
- 没有发现任何大陆永久免费的托管 PostgreSQL。
- 对公网开放的大陆站点需要 ICP 备案，而备案需要付费的大陆服务器（线索）。
- 因此：**按照“每月固定支出 = 0 CNY”这个目标，大陆公网完整栈目前不成立。** 以上判断本身也是 UNVERIFIED，但没有任何线索指向相反的结论。

### 3.2 0 CNY 在大陆能交付什么

| 形态 | 可行性 | 限制 | ICP 影响 |
|---|---|---|---|
| A. 局域网 / 自有机器自托管（Owner 已有的电脑或 NAS 上跑完整栈，AI_MODE=mock） | 可行，0 元云支出 | 只能在 LAN 内使用；电费和硬件不算“服务器支出”；Whisper 受本机内存限制；没有公网 HTTPS | 不对公网提供 Web 服务，不涉及 ICP（UNVERIFIED，需 Owner 确认） |
| B. 纯浏览器版（静态前端 + IndexedDB + 合成/内置示例课程，无后端、无上传到服务器） | 技术上可行 | 没有 RLS、多用户、云端媒体；AI 只能用 mock 或用户自带 key（需注意 key 存放在浏览器的风险，而且第三方 AI 调用不是 0 元） | 想通过大陆 CDN 公开访问，几乎肯定需要已备案域名（UNVERIFIED） |
| C. 静态合成演示（无真实用户数据） | 托管在 EdgeOne Pages 等**可能**免费 | 免费配额、大陆节点、备案要求都是 UNVERIFIED；EdgeOne 免费计划线索称不支持视频 / 大文件分发 | 同上 |
| D. 限时试用 VM 演示 | 可以 0 元跑 1–3 个月 | 是试用不是永久；到期需付费或销毁；按量试用超额会自动扣费（线索）；阿里按量试用不满足备案（线索） | 试用期内基本无法完成备案 → 无法合规地用域名对公众服务 |

### 3.3 三档配置（价格全部 UNVERIFIED，不填数字）

- **Zero-cost**：A（LAN 自托管完整栈）+ B/C（浏览器 / 静态演示）。主要成本来源：无云支出；风险集中在可用性和数据备份。
- **Low-cost**：一台大陆包月轻量 VM（≥3 个月以满足备案，线索）+ 自建 PostgreSQL 16 + 本地磁盘存媒体 + 免费 DV 证书（每年 20 张、90 天，线索；注意“禁止用于生产”的说法）+ ICP/公安备案 + 已注册域名。主要成本来源：VM 月租、域名年费、磁盘/流量、AI API 按量费用。Whisper 一般应关闭或换成 API ASR，因为数 GB 内存会把 VM 规格往上推。价格：UNVERIFIED。
- **Scalable**：托管 RDS PostgreSQL（版本与 RLS 支持待核实）+ 对象存储（私有桶 + 签名 URL）+ CDN + 容器 / 多实例 + 独立 ASR 服务（GPU 或第三方 API）。主要成本来源：RDS 实例费、存储容量与外网流量、CDN 流量、ASR 算力、AI tokens。价格：UNVERIFIED。

## 4. 风险

1. **核验缺口**：0 个官方页面被抓取，本文所有事实都是 UNVERIFIED。不要据此做采购或对外承诺。
2. **试用被误读为永久免费**：ECS（3 个月）、Lighthouse（1 个月）、函数计算（3 个月 / 1 年，线索互相矛盾）、百炼（90 天）、方舟（一次性额度）都是**限时或一次性**的。
3. **自动扣费**：按量试用超额后自动按量计费（阿里 ECS / FC 线索）；是否能硬封顶都未核实。必须配置预算告警，有条件的话关闭按量付费。
4. **备案锁死**：大陆公网 + 域名 → ICP → 需要付费大陆服务器（线索），这与“0 元”目标正面冲突。
5. **免费证书用途**：阿里云个人测试证书线索写着“禁止用于生产环境”，而且证书政策在改为订阅制。
6. **AI 依赖**：大陆 AI 的免费额度都是新人一次性额度，长期必然按量付费；`OPENAI_API_KEY` 等境外服务不能出现在大陆核心流程里。
7. **数据合规**：私有音频属于用户数据，自托管时备份、加密和终止后的导出都由 Owner 自己负责。

## 5. 需要 Owner 决策

1. 是否接受“0 元 = LAN 自托管 + 浏览器 / 静态演示”，公网大陆版改为 Low-cost 档？
2. 是否愿意承担 ICP 备案（需要域名、大陆包月服务器、实名主体），以及用个人还是企业主体？
3. 大陆版是否默认关闭 Whisper，改用按量 ASR API 或只用字幕？
4. 选哪家大陆 AI 提供商，以及每月 AI 预算上限是多少？
5. 是否在会话网络中放行第 0 节列出的官方域名，让本核查重跑并升级为 VERIFIED？

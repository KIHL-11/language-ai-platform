# Cloud 生产登录邮件发送（SMTP）

本文说明 Cloud 邮箱验证码登录怎样在生产环境中真实发送邮件，以及相关的安全边界。

- **状态**：适配器和测试已经完成；**还没有在任何生产环境启用**。
- 启用之前，需要 Owner 单独授权，并配置真实的发信服务和凭据。

## 1. 架构不变

- 验证码的生成、哈希存储、有效期、单次使用、错误次数锁定、按地址限流（60 秒一次，每小时 5 次），以及 session、cookie、CSRF，**全部沿用** `services/auth/email_login.py`。
- 新增的 `services/auth/email_delivery.py` 只实现发信接口 `send_login_code` 和 `send_security_notice`。
- 发送失败时，现有逻辑会**关闭这次的验证码**，并返回 503，不会留下一个可用但没有送达的验证码。

## 2. 模式

| `CLOUD_EMAIL_DELIVERY` | 用途 | 限制 |
|---|---|---|
| 不设置 | 不启用邮箱登录 | — |
| `sandbox-directory` | 本地或预发环境，把邮件写入本机目录 | 必须设置 `LANGUAGE_AI_STAGING=1`，并且 origin 只能是 localhost、`*.localhost` 或 `*.test`。**生产域名一律拒绝**，有没有 staging 标志都一样 |
| `smtp` | **生产** | origin 的主机名采用**白名单**规则：必须是纯 ASCII 的公网 DNS 主机名，末尾的根点会先去掉，最后一段必须以字母开头。**任何 IP 地址**、非标准的数字写法（如 `127.1`、`0x7f.0.0.1`）、百分号编码（如 `127.0.0.%31`）、全角或其他非 ASCII 字符一律拒绝，不做解码。国际化域名需要使用 punycode（`xn--`）。此外，还拒绝 localhost、`.test`、`.local`、`.internal`、`.invalid`、`.example` |

## 3. SMTP 配置

| 变量 | 说明 |
|---|---|
| `CLOUD_EMAIL_SMTP_HOST` | 发信服务的 SMTP 主机，例如 SES 的 `email-smtp.<region>.amazonaws.com`、Postmark、Resend |
| `CLOUD_EMAIL_SMTP_PORT` | `465`（隐式 TLS）或 `587`（STARTTLS），也接受 1024 以上的端口 |
| `CLOUD_EMAIL_SMTP_TLS` | 可选，`implicit` 或 `starttls`，默认按端口判断 |
| `CLOUD_EMAIL_SMTP_USERNAME` | SMTP 用户名 |
| `CLOUD_EMAIL_SMTP_PASSWORD` **或** `CLOUD_EMAIL_SMTP_PASSWORD_FILE` | **只能二选一**。文件必须是绝对路径、普通文件、属于服务用户，并且组和其他用户都不可读（例如 0600），内容只有一行 |
| `CLOUD_EMAIL_FROM` | 发件地址，必须是已在发信服务中验证过的域名，只写纯地址 |
| `CLOUD_EMAIL_SMTP_CA_FILE` | 可选，额外的信任根，只在私有中继时使用 |
| `CLOUD_EMAIL_SMTP_TIMEOUT` | 可选，1–30 秒，默认 10 |
| `CLOUD_EMAIL_MAX_PER_MINUTE` | 可选，进程级的发送上限，每分钟 1–600 封，默认 30 |

**凭据规则**：
- 只能通过托管平台的 secret 或环境变量注入，或者使用 0600 的 secret 文件；
- **不能**写进仓库、`.env` 文件或任何 `VITE_*` 变量；
- 不能出现在命令行参数中。

## 4. 安全性质（都有测试，`backend/tests/test_email_delivery.py`）

- **强制 TLS 并校验证书**：
  - 隐式 TLS，或者服务器必须提供的 STARTTLS，**没有明文回退**；
  - 证书和主机名都会校验，最低 TLS 1.2；
  - **只在 TLS 建立之后才发送 AUTH**。不提供 STARTTLS、证书不受信任、主机名不匹配，都会在 AUTH 之前拒绝。
- **超时**：每次连接都有上限，不会卡住请求。
- **限流**：
  - 进程级的每分钟上限；
  - 加上现有的按地址限流；
  - 超过上限时，这次验证码会被关闭，返回 503。
- **不泄露**：
  - 日志和异常中只出现异常类名；
  - 服务器回复中可能带有地址或凭据，所以不会转出；
  - `repr` 中不包含口令；
  - 配置错误的提示中不包含口令。
- **防头部注入**：收件人、发件人、主机名和通知类型中不允许出现 CR/LF 或非地址字符。
- **集成测试**：
  - 用进程内的 SMTP 中继（真实 TLS，测试时生成的自签名证书）走完整个流程：发出验证码、从邮件中读出验证码、登录、拿到 session；
  - 中继不可用时，返回 503，并且没有任何未关闭的验证码。

## 4a. 首次发布的约束

**单进程限流**
- 首次发布只用**一个应用进程**：uvicorn `--workers 1`，单实例。
- `CLOUD_EMAIL_MAX_PER_MINUTE` 的计数器只在**本进程内存**中。在单进程下，它就是全局上限；发信服务（例如 SES 账户）自己的发送速率是第二道上限。
- **已知限制**：如果改成 N 个 worker 或 N 个实例，实际上限会变成 N × `CLOUD_EMAIL_MAX_PER_MINUTE`，按地址限流仍然有效，因为它存在数据库里。在扩容之前，必须二选一，并在扩容评审中记录：
  - 改为共享计数（例如数据库计数）；
  - 把每个进程的上限设为"全局上限 / N"。

**公网 Staging 禁止使用生产发信凭据**
- staging 和 production 使用**不同的发信身份和不同的 SMTP 凭据**：
  - 发件域名不同（例如 `staging-mail.<domain>` 和 `mail.<domain>`）；
  - 每个环境的 SMTP 用户只允许以本环境的发件地址发信（例如 SES 的 IAM 条件 `ses:FromAddress`）。
- staging 的发信账户**保持沙箱**状态。例如 SES sandbox 只能发给已验证的地址，因此即使配置出错，也不会发给真实用户。
- 凭据按环境分开保存，并且只有本环境能解密（例如不同路径和不同 KMS key）。staging 实例**读不到**生产凭据。
- 本适配器只检查 origin 是否为公网 https 域名，所以公网 staging（例如 `staging.<domain>`）**可以**配置 `smtp`。隔离完全依赖上面的凭据和账户分离，这是部署时的强制要求。

## 5. 启用前的门禁（G-AUTH）

1. 选定发信服务，验证发件域名（SPF、DKIM，以及按服务要求配置的 DMARC），退出沙箱或试用模式；
2. 凭据保存在托管平台的 secret 中，按 §3 注入；
3. 在**预发环境**中，用 Owner 授权的真实测试地址发送一次，并留下记录；
4. 设置退信和投诉的处理方式，按发信服务的要求；
5. 由 Owner 单独授权在生产环境启用。

本 PR 不包含以上任何一步，也没有使用任何真实的密钥或真实的邮件地址。

## 6. 不包含的内容

- 微信或其他 OAuth 登录：不在首次发布范围内；
- HTML 邮件、多语言模板；
- 通过 HTTP API 发信（SMTP 已经覆盖主流服务）。

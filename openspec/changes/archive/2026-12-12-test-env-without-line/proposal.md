# Proposal：测试环境的 LINE 小程序不启动 LINE

## Why

用户于 2026-12-12 反馈：在测试环境（dev-saiflow-line.aibaba.asia）用普通浏览器打开 LINE 小程序时，LIFF 初始化失败，页面停在"Could not connect to LINE. Please try again."，无法进入。用户要求增加配置：测试环境不需要 LINE 验证，生产环境才需要。

负责人于 2026-12-12 确认的取舍：
- 测试环境不启动 LINE SDK，以游客进入，可用邮箱登录 / 注册；LINE 登录入口不显示。不新增免登录或固定测试身份，不放开 NFR-DEV-002 的本机限制。
- 开关为前端构建参数，由部署工作流按环境设置；生产构建始终启用 LINE。

## What Changes

- 变更分级：M；修改 FR-SYS-040，不新增实体或接口。
- 新增构建参数 `VITE_LINE_LOGIN`：值为 `off` 时小程序不初始化 LIFF，不向 LINE 发请求；其他值或未设置时保持现有 LINE 行为（缺省即启用）。
- 关闭时：启动直接进入主界面（游客或已有会话），不出现"连接 LINE 失败"；登录面板只有邮箱登录与找回密码，不显示"LINE 登录""绑定已有账号"；个人资料不显示"绑定 LINE"；OA `register` 入口打开登录面板。分享、下载等 LINE 专属能力按"不在 LINE 内"的既有降级路径处理。
- 部署工作流：`test` 构建传 `off`，`production` 构建固定传 `on`，不读取可被改写的变量。

## Capabilities

### New Capabilities

无。

### Modified Capabilities

- `line-mini`：修改 FR-SYS-040，增加构建开关的行为与 AC-FR-SYS-040-05、06。

## Impact

- `apps/line-mini`：`config.ts`、`services/liff.ts`、`services/liffTypes.ts`、新增无 LINE 适配器；`features/auth/session.ts`、`LoginSheet.tsx`、`features/profile/ProfilePage.tsx`、`pages/MyPage.tsx`、en/th/zh 资源；测试。
- `scripts/docker/frontend.Dockerfile`、`.github/workflows/deploy.yml`、`scripts/tests/workflow-config.test.sh`。
- 后端、数据库、API 契约不变；web-pc 与 web-admin 不受影响（构建参数只由 line-mini 读取）。

## Non-goals

- 不提供绕过身份校验的测试登录；后端 `POST /api/v1/auth/line` 照常只接受 LINE 校验通过的令牌。
- 不修改 web-pc 的 LINE 登录。
- 不修复测试环境 LIFF 本身的配置问题。

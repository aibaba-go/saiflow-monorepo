# Verification：测试环境关闭 LINE

日期：2026-12-12。范围：FR-SYS-040 / AC-FR-SYS-040-05、06。

## 验证结果

| 项目 | 结果 |
|---|---|
| `npx tsc --noEmit -p tsconfig.json`（apps/line-mini） | 通过 |
| `npx eslint src`（apps/line-mini） | 0 errors；未修改的 ReportDetailPage.tsx:64 有既有 useCallback 依赖 warning |
| `npx vitest run`（apps/line-mini） | 39 文件、477 测试通过；本次新增 7 测试 |
| `bash scripts/tests/workflow-config.test.sh` | 33 通过、0 失败；4 项验证 test/off 与 production/on 以及 Dockerfile 透传 |
| `VITE_LINE_LOGIN=off npx vite build` | 成功，产物在 temp/line-off-build；既有 chunk-size warning |
| `VITE_LINE_LOGIN=on npx vite build` | 成功，产物在 temp/line-on-build；既有 chunk-size warning |
| `openspec validate test-env-without-line --strict` | 通过 |
| `git diff --check` | 通过 |
| `openspec validate --specs`（同步后） | 16 通过、0 失败；FR-SYS-040 的完整描述超过 500 字符，按 MODIFIED 保留原需求全文，未为消除 warning 拆分或删减已有行为；其他规格亦有既有 warning |

## AC 与测试映射

- AC-05：`apps/line-mini/src/features/auth/lineOff.test.tsx`：off 才关闭；无 LINE SDK 初始化与令牌；游客启动、邮箱密码登录，LINE 登录/绑定按钮隐藏，邮箱文案；register 入口；残留 LINE 绑定意图转普通邮箱登录；个人资料无绑定入口。
- AC-06：`scripts/tests/workflow-config.test.sh`：部署构建参数固定为 production/on、test/off；Dockerfile 接收并透传。前端单测覆盖缺省值和未知值保持真实 SDK。
- 既有 `auth.test.tsx`、`loginSheet.test.tsx`、`devLogin.test.tsx` 均在全量回归中通过，未放宽 NFR-DEV-002。

## 浏览器验证

使用本机 Chromium 无头浏览器与 CDP 原生鼠标/输入事件：Vite 开发服务器 390×844、off 生产构建静态服务器 1366×900。

- 游客主界面进入成功，无连接 LINE 失败页。
- 登录面板无 LINE 登录或绑定入口，显示邮箱说明。
- 空字段提交显示必填提示；可打开找回密码、返回登录、切换邮箱验证码与密码登录。
- 两种构建均用邮箱密码登录成功，显示 Somchai 个人账户。
- 运行时异常为 0；向 LINE 的网络请求为 0；调用 `/auth/line` 或 `/auth/line-link` 为 0。
- 结果：`temp/line-off-browser-results.json`；截图：`temp/line-off-dev-mobile.png`、`temp/line-off-compiled-desktop.png`。

模拟 API 仅用于本地界面测试，不访问共享数据库，不发真实邮件，不证明真实邮箱投递或线上部署完成。内置浏览器因可视窗口未附着无法原生点击，已改用本地无头 Chromium 完成上述验证。临时服务器静态文件读取错误已在测试脚本中修正，最终两条路径均通过。

## 审查与未执行项

- 独立 code-review Agent 被会话的 disallowedTools 配置禁用；未换代理类型重试，已进行本会话的 diff 自查。
- 自查发现并修复残留绑定意图在关闭 LINE 后打开绑定面板的问题，回归测试先失败后通过。
- 后端身份验证、CSRF、租户权限与已有本机开发开关不变；没有无验证身份登录。
- 工作区原有的 remote-deploy.sh、部署说明、其他 change 的验证记录及用户手册草稿未修改。
- 负责人于 2026-12-12 确认同步正式规格并归档，接受标准 spec-driven 状态仍缺 design/tasks 的警告；遵循仓库 M 级流程，仅使用 plan.md 与 verification.md，不生成重复设计与任务文件。
- 实施与归档验证结束时尚未提交、推送或部署。负责人随后于 2026-12-12 授权仅提交本变更、推送 develop 并通过 GitHub Actions 部署 TEST；部署结果以该提交的 Actions 记录及发布后检查为准，不部署生产。
- 提交前再次执行类型检查、lint、小程序全量测试与部署配置检查：39 文件、477 测试及 33 项部署配置检查通过，lint 仍只有上述既有 warning，`git diff --check` 通过。
